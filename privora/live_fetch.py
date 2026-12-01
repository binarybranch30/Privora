import asyncio
import ipaddress
import os
import re
import socket
import ssl
from pathlib import Path
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup, NavigableString

from . import public_suffix
from .monitor import LIMIT, USER_AGENT, normalize


class FetchError(ValueError):
    pass


FIXTURE_PATH = re.compile(r"^/(?:privacy|p/[a-z0-9-]{1,40}/privacy)$")


def fixture_url(value):
    url = httpx.URL(value)
    if (url.scheme != "https" or url.host != "127.0.0.1" or url.port is None
            or not FIXTURE_PATH.fullmatch(url.path) or url.query or url.fragment or url.userinfo):
        raise FetchError("INVALID_FIXTURE_URL")
    return url


# Suffixes under which unrelated parties get their own subdomain: never treat one as a company's site.
SHARED_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "co.in", "net.in", "org.in", "com.au", "net.au", "org.au", "co.nz", "co.jp",
    "com.br", "com.mx", "com.sg", "com.hk", "co.za", "com.tr", "co.kr", "com.cn",
    "github.io", "vercel.app", "netlify.app", "pages.dev", "workers.dev", "herokuapp.com", "notion.site", "webflow.io",
    "framer.website", "azurewebsites.net", "cloudfront.net", "appspot.com", "web.app", "firebaseapp.com", "blogspot.com",
    # Stopgap (EDGE-21): more multi-tenant hosts, until the Public Suffix List is approved as a dependency.
    "gitbook.io", "readthedocs.io", "gitlab.io", "bitbucket.io", "codeberg.page", "onrender.com", "fly.dev", "surge.sh",
    "wordpress.com", "substack.com", "wixsite.com", "squarespace.com", "myshopify.com", "tumblr.com", "neocities.org",
    "carrd.co", "glitch.me", "replit.app", "repl.co", "deno.dev", "up.railway.app", "now.sh", "hf.space", "streamlit.app",
    "amplifyapp.com", "elasticbeanstalk.com", "amazonaws.com", "s3.amazonaws.com", "cloudfunctions.net", "run.app", "a.run.app",
    "azurestaticapps.net", "blob.core.windows.net", "web.core.windows.net", "cloudapp.net", "trafficmanager.net", "atlassian.net",
    "sharepoint.com", "statuspage.io", "ngrok.io", "ngrok-free.app", "pythonanywhere.com",
}


# Multi-tenant hosts the Public Suffix List doesn't list (as of the vendored copy); used with the list.
EXTRA_SHARED_SUFFIXES = {
    "amazonaws.com", "atlassian.net", "glitch.me", "neocities.org", "run.app", "sharepoint.com", "squarespace.com",
    "statuspage.io", "substack.com", "tumblr.com", "wordpress.com",
}


def use_suffix_list():
    """E1 (proposed, awaiting approval): PRIVORA_PUBLIC_SUFFIX_LIST=1 decides shared hosts from the vendored Public
    Suffix List plus EXTRA_SHARED_SUFFIXES instead of the hand-made SHARED_SUFFIXES. Off by default."""
    return os.environ.get("PRIVORA_PUBLIC_SUFFIX_LIST", "").strip() == "1"


def shared_suffix(name):
    """Whether a name is itself shared by unrelated owners (co.uk, github.io), so it is never one company's scope."""
    if not use_suffix_list():
        return name in SHARED_SUFFIXES
    return name in EXTRA_SHARED_SUFFIXES or public_suffix.vendored().is_suffix(name)


def registrable_domain(host):
    """The company-level domain of a host: docs.cloud.google.com -> google.com, www.bbc.co.uk -> bbc.co.uk."""
    if use_suffix_list():
        return _registrable_from_list(host)
    labels = host.lower().rstrip(".").split(".")
    if len(labels) < 2:
        raise FetchError("URL_NOT_ALLOWLISTED")
    # The hosting company's own site (squarespace.com, www.wordpress.com) is a site of its own; SiteScope then
    # limits it to that exact host, never its customers' subdomains.
    bare = ".".join(labels[1:]) if labels[0] == "www" else ".".join(labels)
    if bare in SHARED_SUFFIXES and "." in bare and bare.split(".")[-2] not in {"co", "com", "org", "net", "ac", "gov"}:
        return bare
    # The longest shared suffix decides (bucket.s3.amazonaws.com -> bucket.s3.amazonaws.com); otherwise two labels.
    shared = [size for size in range(len(labels), 1, -1) if ".".join(labels[-size:]) in SHARED_SUFFIXES]
    keep = shared[0] + 1 if shared else 2
    if len(labels) < keep:
        raise FetchError("URL_NOT_ALLOWLISTED")
    return ".".join(labels[-keep:])


def _registrable_from_list(host):
    labels = host.lower().rstrip(".").split(".")
    if len(labels) < 2 or not all(labels):
        raise FetchError("URL_NOT_ALLOWLISTED")
    suffixes = public_suffix.vendored()
    # A hosting company's own site (github.io, www.wordpress.com) is a site of its own; SiteScope then limits it to
    # that exact host. A registry suffix (co.uk) belongs to nobody.
    bare = ".".join(labels[1:]) if labels[0] == "www" else ".".join(labels)
    if bare in EXTRA_SHARED_SUFFIXES or ("." in bare and suffixes.section(bare) == "PRIVATE"):
        return bare
    suffix, _ = suffixes.suffix(".".join(labels))
    size = suffix.count(".") + 1
    for extra in EXTRA_SHARED_SUFFIXES:     # bucket.substack.com: the supplement can only lengthen the suffix
        if ".".join(labels).endswith("." + extra):
            size = max(size, extra.count(".") + 1)
    if len(labels) < size + 1:
        raise FetchError("URL_NOT_ALLOWLISTED")
    return ".".join(labels[-(size + 1):])


class SiteScope:
    """Allow a registrable domain and its subdomains, e.g. openai.com and developers.openai.com."""

    def __init__(self, domain, *others):
        self.domain = domain
        self.domains = {domain, *others}

    def __contains__(self, host):
        host = str(host).lower()
        # A shared hosting domain covers only itself: its subdomains belong to other customers.
        return any(host in (domain, "www." + domain) if shared_suffix(domain)
                   else host == domain or host.endswith("." + domain) for domain in self.domains)

    def __repr__(self):
        return f"SiteScope({self.domain!r})"


class _AnyHost:
    def __contains__(self, host):
        return True


_ANY_HOST = _AnyHost()


def permitted_url(value, allowed):
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise FetchError("URL_NOT_ALLOWLISTED") from None
    if (url.scheme != "https" or url.port not in {None, 443} or url.userinfo
            or url.fragment or url.host not in allowed):
        raise FetchError("URL_NOT_ALLOWLISTED")
    return url


async def public_ip(host):
    addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = sorted({ipaddress.ip_address(item[4][0]) for item in addresses}, key=str)
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
        raise FetchError("NONPUBLIC_ADDRESS")
    return str(ips[0])


async def fetch_live_policy(value, allowed, *, transport=None, resolve=public_ip, fixture_ca=""):
    """Fetch a policy page and return (final URL, normalized text)."""
    url, media, body = await fetch_page(value, allowed, transport=transport, resolve=resolve, fixture_ca=fixture_ca)
    return url, page_text(media, body)


def page_text(media, body):
    """Readable text of a fetched page: the main content of HTML, or plain text as is."""
    if media == "text/html":
        soup = BeautifulSoup(body, "html.parser")
        for element in soup.select("script,style,nav,footer,header,noscript,aside"):
            element.decompose()
        root = soup.find("main") or soup.find("article") or soup.body or soup
        body = block_lines(root)
    elif media not in {"text/plain", "text/markdown"}:
        raise FetchError("UNSUPPORTED_POLICY_TYPE")
    text = normalize(body)
    if len(text) < 30 or "\x00" in text:
        raise FetchError("MALFORMED_POLICY")
    return text


# Elements that start a new line of text. Table cells stay on their row's line, so a row reads as one statement.
BLOCK_TAGS = frozenset({
    "html", "body", "main", "article", "section", "div", "p", "li", "ul", "ol", "dl", "dt", "dd", "blockquote", "pre",
    "h1", "h2", "h3", "h4", "h5", "h6", "table", "caption", "tr", "figure", "figcaption", "address", "details", "summary",
    "form", "fieldset",
})


def block_lines(root):
    """Every piece of text under `root`, one line per block element and each string exactly once.

    A string belongs to its nearest block ancestor, so text in a <div>, <dd> or <blockquote> is read
    even when the page also has paragraphs, and a block's text is never repeated by its parent."""
    lines, owner = [], None
    for string in root.find_all(string=True):
        if type(string) is not NavigableString:   # comments, doctype, CDATA
            continue
        text = " ".join(string.split())
        if not text:
            continue
        block = root
        for parent in string.parents:
            if parent is root:
                break
            if parent.name in BLOCK_TAGS:
                block = parent
                break
        if block is owner:
            lines[-1].append(text)
        else:
            lines.append([text])
            owner = block
    return "\n".join(" ".join(line) for line in lines)


TEXT_TYPES = frozenset({"text/html", "text/plain", "text/markdown"})


async def fetch_page(value, allowed, *, transport=None, resolve=public_ip, fixture_ca="", media_types=TEXT_TYPES, robots_cache=None):
    """Fetch one page under every safety check and return (final URL, media type, body).

    HTTPS only, hosts limited to `allowed` (redirects included), public addresses only, robots.txt
    respected, 4 MB cap. `robots_cache` lets one discovery run read each host's robots.txt once."""
    url = fixture_url(value) if fixture_ca else permitted_url(value, allowed)
    trust = ssl.create_default_context(cafile=str(Path(fixture_ca))) if fixture_ca else True
    async with asyncio.timeout(20), httpx.AsyncClient(
        transport=transport, trust_env=False, timeout=8, verify=trust,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
    ) as client:
        async def read(target):
            ip = "127.0.0.1" if fixture_ca else await resolve(target.host)
            async with client.stream(
                "GET", target.copy_with(host=ip), headers={"Host": target.netloc.decode(), "Connection": "close"},
                extensions={"sni_hostname": target.host},
            ) as response:
                if response.is_redirect:
                    return response.status_code, response.headers.get("location"), None
                if response.status_code in {404, 410}:
                    return response.status_code, None, None
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise FetchError("UNSUPPORTED_CONTENT_ENCODING")
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    data.extend(chunk)
                    if len(data) > LIMIT:
                        raise FetchError("RESPONSE_TOO_LARGE")
                return response.status_code, response.headers.get("content-type", ""), data.decode(response.encoding or "utf-8", errors="strict")

        async def robots_for(target):
            key = target.netloc.decode()
            if robots_cache is not None and key in robots_cache:
                return robots_cache[key]
            location = target.copy_with(path="/robots.txt", query=None)
            for _ in range(3):
                status, detail, robots_text = await read(location)
                if not (300 <= status < 400 and detail) or fixture_ca:
                    break
                # robots.txt may redirect, even to another domain (zoom.com -> zoom.us); crawlers follow it.
                # Only the robots file is read there, still over HTTPS to a public address.
                location = permitted_url(str(location.join(detail)), _ANY_HOST)
            if status in {404, 410}:
                robots = None
            elif status != 200 or robots_text is None:
                raise FetchError("ROBOTS_UNAVAILABLE")
            else:
                robots = RobotFileParser()
                robots.parse(robots_text.splitlines())
            if robots_cache is not None:
                robots_cache[key] = robots
            return robots

        for _ in range(4):
            robots = await robots_for(url)
            if robots is not None and not robots.can_fetch(USER_AGENT, str(url)):
                raise FetchError("ROBOTS_DENIED")
            status, detail, body = await read(url)
            if 300 <= status < 400 and detail:
                if fixture_ca:
                    raise FetchError("FIXTURE_REDIRECT_DENIED")
                url = permitted_url(str(url.join(detail)), allowed)
                continue
            if status != 200 or body is None:
                raise FetchError("POLICY_UNAVAILABLE")
            media = detail.split(";", 1)[0].strip().lower()
            if media not in media_types:
                raise FetchError("UNSUPPORTED_POLICY_TYPE")
            return str(url), media, body
        raise FetchError("TOO_MANY_REDIRECTS")
