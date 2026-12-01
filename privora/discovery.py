"""Find the document that governs what a provider does with customer data, starting from its website.

Given a homepage or bare domain, discovery collects candidate pages from the site's own links (the
homepage, then its legal and trust hubs), its sitemap and a few conventional paths. Every fetch stays
within the company's registrable domain and goes through the same hardened fetcher as monitoring.
Each candidate is scored on what its text actually says (the claims reader) and what kind of
document it is: business, API, enterprise and AI-data terms rank above consumer privacy policies,
which describe personal data rather than the content an organization sends.

The choice is deterministic and explained: every candidate, its score and the reasons are returned,
so a person can see why a page was chosen and switch to another.
"""
import asyncio
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import urldefrag, urljoin

import httpx
from bs4 import BeautifulSoup

from .claims import DIMENSIONS, extract_claims, summarize
from .live_fetch import FetchError, SiteScope, fetch_page, page_text, public_ip, registrable_domain

I = re.IGNORECASE

# What kind of document a link or page is, from its address, link text and title.
KIND_SIGNALS = [
    (re.compile(r"data[- _]?processing|\bdpa\b|processor terms", I), 9, "data processing terms"),
    (re.compile(r"enterprise[- _]privacy|business[- _]terms|commercial[- _]terms|customer[- _]terms|enterprise[- _]terms|services agreement", I), 9, "business terms"),
    (re.compile(r"\bapi\b[^/]{0,20}\b(data|privacy|usage)|your[- _]data|data[- _](usage|controls|governance|use\b|privacy|retention)", I), 8, "API data terms"),
    (re.compile(r"\bai\b[- _]?(terms|principles|policy|trust|security|privacy|data)|model[- _]training|privacy[- _]principles|generative[- _]ai|responsible[- _]ai|\bai[- _]addendum|\bai[- _]services", I), 7, "AI data terms"),
    (re.compile(r"trust[- _]?(center|centre|portal)?\b|security[- _]practices", I), 4, "trust page"),
    (re.compile(r"privacy", I), 3, "privacy policy"),
    (re.compile(r"\bterms\b|\blegal\b|policies|agreement", I), 2, "terms"),
]
# Pages about something else that happens to sit next to the terms.
UNRELATED = re.compile(
    r"cookie|career|jobs|press|blog|news|status|accessibility|slavery|brand|investor|candidate|applicant|supplier|"
    r"california|children|kids|ccpa|do[- _]not[- _]sell|copyright|dmca|trademark|bug[- _]bounty|transparency[- _]report|"
    r"law[- _]enforcement|sitemap|sub-?processors?|event|webinar|pricing|login|sign[- _]?(in|up)|download|changelog|"
    r"acceptable[- _]use|usage[- _]polic|community|guidelines|sanctions|export|vulnerability|disclosure|refund|affiliate",
    I,
)
# Policies for other audiences (job applicants, staff, suppliers): never the terms for a customer's content.
OTHER_AUDIENCE = re.compile(r"candidate|applicant|recruit|employee|staff[- _]privacy|job|supplier|vendor[- _]privacy|investor|"
                            r"health[- _]data|children|kids|student|patient|research[- _]participant", I)
EDITORIAL = re.compile(r"/(?:blog|news|press|stories|articles?|resources|events?|webinars?|customers|case-studies|podcasts?|research|papers|llmu|courses?|learn/[^/]+/[^/]+|guides?/[^/]+/[^/]+/)", I)
# Consumer-facing documents describe personal data, not an organization's content.
CONSUMER = re.compile(r"\bconsumer|personal[- _]use|individuals?\b|\bfree (plan|tier)|\bapp privacy", I)
HUB = re.compile(r"\blegal\b|policies|\bterms\b|\btrust\b|privacy|security|\bcompliance\b", I)
LOCALE = re.compile(r"^/(?:intl/)?(?P<lang>[a-z]{2})(?:[-_][a-z]{2,4})?(?=/|$)", I)
SKIP_FILE = re.compile(r"\.(?:pdf|png|jpe?g|gif|svg|zip|mp4|webp|ico|css|js|json|xml)$", I)
CONVENTIONAL = ("/legal", "/policies", "/privacy", "/terms", "/trust", "/security", "/legal/privacy", "/enterprise-privacy",
                "/legal/dpa", "/dpa")

MAX_HUBS = 4
MAX_CANDIDATES = 10
CONCURRENCY = 4


class DiscoveryError(ValueError):
    pass


class _AnyHost:
    def __contains__(self, host):
        return True


ANY_HOST = _AnyHost()

PROBLEMS = {
    "ROBOTS_DENIED": "its robots.txt doesn't allow automated reading",
    "ROBOTS_UNAVAILABLE": "its robots.txt couldn't be read, so Privora won't crawl it",
    "NONPUBLIC_ADDRESS": "it doesn't resolve to a public server",
    "URL_NOT_ALLOWLISTED": "it redirects somewhere Privora won't follow",
    "POLICY_UNAVAILABLE": "the page wasn't found",
    "TOO_MANY_REDIRECTS": "it redirects too many times",
    "RESPONSE_TOO_LARGE": "the page is larger than 4 MB",
}


def describe_problem(problem):
    if isinstance(problem, FetchError) and problem.args:
        return PROBLEMS.get(problem.args[0], problem.args[0].replace("_", " ").lower())
    if isinstance(problem, httpx.HTTPStatusError):
        code = problem.response.status_code
        return "it's limiting requests right now; try again in a minute" if code == 429 else \
            "it refused automated requests" if code in {401, 403} else f"it answered with an error ({code})"
    if isinstance(problem, (TimeoutError, httpx.TimeoutException)):
        return "it didn't answer in time"
    return "it couldn't be reached"


@dataclass
class Candidate:
    url: str
    text: str = ""            # link text it was found under, then the page title
    kind: str = "page"
    link_score: int = 0
    content_score: int = 0
    score: int = 0
    dimensions: dict = field(default_factory=dict)   # dimension -> RESOLVED / AMBIGUOUS
    reasons: list = field(default_factory=list)
    status: str = "NOT_READ"   # OK, or the fetch error

    def public(self):
        data = asdict(self)
        data.pop("link_score")
        return data


@dataclass
class Discovery:
    entered: str
    site: str
    name: str
    chosen: Candidate | None
    candidates: list
    pages_read: int
    confident: bool = False

    def public(self):
        return {"entered": self.entered, "site": self.site, "name": self.name, "pages_read": self.pages_read,
                "confident": self.confident,
                "chosen": self.chosen.public() if self.chosen else None,
                "candidates": [candidate.public() for candidate in self.candidates]}


def start_url(entered):
    """Accept 'openai.com', 'www.openai.com', 'https://openai.com/' or a full page address."""
    value = entered.strip()
    if not re.match(r"^[a-z][a-z0-9+.-]*://", value, I):
        value = "https://" + value
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise DiscoveryError("That isn't a web address.") from None
    host = url.host or ""
    if (url.scheme != "https" or url.userinfo or url.port not in {None, 443} or "." not in host
            or re.fullmatch(r"[\d.]+|\[.*\]", host) or host == "localhost"):
        raise DiscoveryError("Enter a public website, for example openai.com or https://www.notion.com.")
    return url.copy_with(fragment=None)


# Which kinds of document govern what happens to an organization's content, best first.
TIER = {"data processing terms": 3, "business terms": 3, "API data terms": 3, "AI data terms": 3,
        "trust page": 2, "privacy policy": 1, "terms": 1, "consumer document": 0, "page": 0}


def classify(url, text):
    """Kind and score of a document from its address and the words used to link to it (or its title)."""
    haystack = f"{httpx.URL(url).path} {text}"
    if EDITORIAL.search(httpx.URL(url).path) or OTHER_AUDIENCE.search(haystack):
        return "unrelated", -10   # articles about the terms, or terms for someone other than a customer
    if UNRELATED.search(haystack) and not re.search(r"data[- _]?processing|\bdpa\b|privacy|\bai\b|your[- _]data", haystack, I):
        return "unrelated", -10
    if CONSUMER.search(haystack):
        return "consumer document", 1
    for pattern, weight, kind in KIND_SIGNALS:
        if pattern.search(haystack):
            return kind, weight
    return "page", 0


DATED = re.compile(r"/(?:19|20)\d{2}(?:[-/]\d{1,2})?|(?:january|february|march|april|may|june|july|august|september|october|november|december)-\d{1,2}-\d{4}", I)


MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")


def url_date(url):
    """(year, month) of the date in an address, or None when it has none. A year alone counts as month 0."""
    match = DATED.search(url)
    if not match:
        return None
    text = match.group(0).lower()
    if text.startswith("/"):
        numbers = re.findall(r"\d+", text)
        return int(numbers[0]), int(numbers[1]) if len(numbers) > 1 else 0
    month, _, year = text.split("-")
    return int(year), MONTHS.index(month) + 1


def rank_key(candidate):
    """Best kind of document first; then what it commits to; then an undated, shorter address.
    Between dated copies, the newest date wins: an older one is usually an archived version."""
    dated = url_date(candidate.url)
    newest = (-dated[0], -dated[1]) if dated else (0, 0)
    return (-TIER.get(candidate.kind, 0), -candidate.content_score, dated is not None, newest, -candidate.link_score, len(candidate.url))


def links(base, body, scope):
    found = []
    soup = BeautifulSoup(body, "html.parser")
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url = urldefrag(urljoin(base, href))[0]
        try:
            parsed = httpx.URL(url)
        except httpx.InvalidURL:
            continue
        if parsed.scheme != "https" or parsed.host not in scope or SKIP_FILE.search(parsed.path) or parsed.userinfo:
            continue
        label = " ".join((anchor.get_text(" ", strip=True) or anchor.get("aria-label") or anchor.get("title") or "").split())[:120]
        found.append((str(parsed.copy_with(query=None)), label))
    return found


def site_name(body, host):
    soup = BeautifulSoup(body, "html.parser")
    for attrs in ({"property": "og:site_name"}, {"name": "application-name"}, {"name": "apple-mobile-web-app-title"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content", "").strip() and len(tag["content"].strip()) <= 40:
            return tag["content"].strip()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    parts = [part.strip() for part in re.split(r"\s+[|\\/\-–—:·]\s+", title) if part.strip()] if title else []
    parts = [part for part in parts if part.lower() not in {"home", "homepage", "welcome"}]
    if parts and len(parts[-1 if len(parts) > 1 and len(parts[-1]) < len(parts[0]) else 0]) <= 30:
        return parts[-1] if len(parts) > 1 and len(parts[-1]) < len(parts[0]) else parts[0]
    label = registrable_domain(host).split(".")[0]
    return label[:1].upper() + label[1:]


def title_of(body):
    soup = BeautifulSoup(body, "html.parser")
    heading = soup.find("h1")
    for text in ((heading.get_text(" ", strip=True) if heading else ""), (soup.title.get_text(" ", strip=True) if soup.title else "")):
        if text:
            return " ".join(text.split())[:140]
    return ""


def content_score(text):
    """How much the page commits to on the four topics the rule checks."""
    states = summarize(extract_claims(text))
    found = {name: states[name].status for name in DIMENSIONS if states[name].status != "MISSING"}
    score = sum(4 if status == "RESOLVED" else 1 for status in found.values())
    if found.get("training") == "RESOLVED":
        score += 4   # whether content trains models is the question organizations ask first
    return score, found


async def discover(entered, *, transport=None, resolve=public_ip, deadline=60):
    """Find and rank the provider's data terms. Raises DiscoveryError when nothing usable is found."""
    start = start_url(entered)
    entered_domain = registrable_domain(start.host)
    try:
        # Every hop is still HTTPS to a public address; only the destination decides the scope.
        landed, _, _ = await fetch_page(str(start), ANY_HOST, transport=transport, resolve=resolve)
        start = httpx.URL(landed) if start.path in {"", "/"} else start
    except (FetchError, httpx.HTTPError, OSError, TimeoutError, UnicodeDecodeError) as problem:
        raise DiscoveryError(f"Couldn't open {start.host}: {describe_problem(problem)}.") from None
    # The company's site is where its homepage lands, plus the domain entered (zoom.us lands on zoom.com).
    scope = SiteScope(registrable_domain(start.host), entered_domain)
    robots_cache = {}
    limit = asyncio.Semaphore(CONCURRENCY)
    pages_read = 0

    async def get(url, media_types=None):
        nonlocal pages_read
        async with limit:
            kwargs = {"transport": transport, "resolve": resolve, "robots_cache": robots_cache}
            if media_types:
                kwargs["media_types"] = media_types
            result = await fetch_page(url, scope, **kwargs)
            pages_read += 1
            return result

    async def attempt(url, media_types=None):
        try:
            return await get(url, media_types)
        except (FetchError, httpx.HTTPError, OSError, TimeoutError, UnicodeDecodeError) as problem:
            return problem

    async def run():
        candidates = {}
        lowered = {}   # addresses that differ only in letter case are one page
        translations = {}   # language-neutral address -> the copy kept

        def add(url, text, bonus=0):
            kind, weight = classify(url, text)
            if kind == "unrelated":
                return
            url = url if url.lower() not in lowered else lowered[url.lower()]
            lowered.setdefault(url.lower(), url)
            # Language copies of one page (/en/trust, /de/trust, /intl/en-in/...) are one candidate; prefer English.
            parsed = httpx.URL(url)
            locale = LOCALE.match(parsed.path)
            key = parsed.host + (parsed.path[locale.end():] if locale else parsed.path).rstrip("/").lower()
            english = not locale or locale.group("lang").lower() == "en"
            other = translations.get(key)
            if other and other != url:
                if not english or LOCALE.match(httpx.URL(other).path) is None or other in candidates and not english:
                    return
                candidates.pop(other, None)
            translations[key] = url
            current = candidates.get(url)
            if current is None or weight + bonus > current.link_score:
                candidates[url] = Candidate(url=url, text=text or (current.text if current else ""), kind=kind, link_score=weight + bonus)

        home = await attempt(str(start))
        if isinstance(home, Exception):
            raise DiscoveryError(f"Couldn't open {start.host}: {describe_problem(home)}.")
        home_url, home_media, home_body = home
        name = site_name(home_body, start.host) if home_media == "text/html" else start.host
        if start.path not in {"", "/"}:
            add(home_url, "the page you entered", bonus=6)   # a specific page was given: prefer it unless it says nothing
        found = links(home_url, home_body, scope) if home_media == "text/html" else []
        for url, text in found:
            add(url, text)

        # Legal and trust hubs list the real documents; read a few and collect their links too.
        hubs = sorted({url for url, text in found if HUB.search(f"{httpx.URL(url).path} {text}")},
                      key=lambda url: -candidates[url].link_score if url in candidates else 0)[:MAX_HUBS]
        conventional = [str(start.copy_with(path=path, query=None)) for path in CONVENTIONAL]
        pages = await asyncio.gather(*(attempt(url) for url in hubs + conventional))
        for url, page in zip(hubs + conventional, pages):
            if isinstance(page, Exception):
                continue
            final, media, body = page
            if media == "text/html":
                add(final, title_of(body))
                for link, text in links(final, body, scope):
                    add(link, text)

        robots = robots_cache.get(start.netloc.decode())
        for sitemap in (robots.site_maps() or [])[:2] if robots else []:
            page = await attempt(sitemap, frozenset({"application/xml", "text/xml"}))
            if not isinstance(page, Exception):
                for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", page[2])[:5000]:
                    if not SKIP_FILE.search(loc) and httpx.URL(loc).host in scope:
                        add(loc.strip(), "")

        ranked = sorted((c for c in candidates.values() if c.link_score > 0), key=lambda c: (-c.link_score, len(c.url)))[:MAX_CANDIDATES]

        async def read(candidate):
            page = await attempt(candidate.url)
            if isinstance(page, Exception):
                candidate.status = str(page.args[0]) if isinstance(page, FetchError) and page.args else "FETCH_FAILED"
                return
            final, media, body = page
            try:
                text = page_text(media, body)
            except FetchError as problem:
                candidate.status = str(problem)
                return
            candidate.status = "OK"
            candidate.url = str(httpx.URL(final).copy_with(query=None))
            if media == "text/html":
                candidate.text = title_of(body) or candidate.text
            kind, weight = classify(candidate.url, candidate.text)
            candidate.kind, candidate.link_score = (kind, weight) if kind != "unrelated" else ("page", 0)
            candidate.content_score, candidate.dimensions = content_score(text)

        await asyncio.gather(*(read(candidate) for candidate in ranked))
        unique = {}
        for candidate in ranked:   # redirects can land two links on one page
            if candidate.status != "OK" or candidate.url not in unique or candidate.content_score > unique[candidate.url].content_score:
                unique.setdefault(candidate.url, candidate)
        ranked = list(unique.values())
        for candidate in ranked:
            candidate.score = candidate.link_score + candidate.content_score if candidate.status == "OK" else 0
            candidate.reasons = explain(candidate)
        ranked.sort(key=lambda c: (c.status != "OK",) + rank_key(c))
        usable = [c for c in ranked if c.status == "OK" and "RESOLVED" in c.dimensions.values()]
        usable = usable or [c for c in ranked if c.status == "OK" and c.dimensions]
        chosen = usable[0] if usable else None
        return Discovery(entered=entered, site=scope.domain, name=name, chosen=chosen,
                         candidates=ranked, pages_read=pages_read, confident=is_confident(chosen))

    try:
        return await asyncio.wait_for(run(), deadline)
    except TimeoutError:
        raise DiscoveryError(f"Looking through {start.host} took too long. Try the address of its terms page.") from None


def is_confident(candidate):
    """Sure enough to track without asking: a document meant to govern customer content
    (data processing, business, API or AI-data terms) that clearly states at least one of the four topics."""
    return bool(candidate and candidate.status == "OK" and TIER.get(candidate.kind, 0) >= 3
                and "RESOLVED" in candidate.dimensions.values())


def explain(candidate):
    if candidate.status != "OK":
        return [f"couldn't read it ({candidate.status.replace('_', ' ').lower()})"]
    reasons = [f"looks like {candidate.kind}" if candidate.kind != "page" else "linked from the site"]
    if candidate.dimensions:
        said = [name.replace("_", " ") for name, status in candidate.dimensions.items() if status == "RESOLVED"]
        unclear = [name.replace("_", " ") for name, status in candidate.dimensions.items() if status == "AMBIGUOUS"]
        if said:
            reasons.append("states " + ", ".join(said))
        if unclear:
            reasons.append("unclear on " + ", ".join(unclear))
    else:
        reasons.append("says nothing about training, retention, sharing or human access")
    return reasons
