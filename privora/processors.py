"""Deterministic document processors run by the receiving services.

Each processor does real work on the delivered text and returns a JSON-safe result.
They are deliberately rule-based so results are reproducible and explainable.
"""
import hashlib
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

I = re.IGNORECASE


# ---------------------------------------------------------------- code review
CODE_RULES = [
    ("aws-access-key", "high", "AWS access key committed to source", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", "high", "Private key material in source", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("hardcoded-secret", "high", "Hardcoded credential",
     re.compile(r"(?i)(?:\b|_)(password|passwd|pwd|secret|api[_-]?key|token|client_secret)\b\s*[:=]\s*['\"][^'\"\s]{6,}['\"]")),
    ("sql-injection", "high", "SQL built from string formatting",
     re.compile(r"(?i)(execute|query|raw)\s*\(\s*(f['\"].*\b(select|insert|update|delete)\b|['\"].*\b(select|insert|update|delete)\b.*['\"]\s*(\+|%))"
                # Built first, run later: a SQL string joined with + or %, or an f-string with a placeholder.
                r"|(?P<q>['\"])\s*(?:select\b(?:(?!(?P=q))[^\n])*\bfrom|insert\s+into|update\s+\w+\s+set|delete\s+from)\b(?:(?!(?P=q))[^\n])*(?P=q)\s*(\+|%\s*[(\w])"
                r"|\bf(?P<f>['\"])\s*(?:select\b(?:(?!(?P=f))[^\n])*\bfrom|insert\s+into|update\s+\w+\s+set|delete\s+from)\b(?:(?!(?P=f))[^\n])*\{")),
    ("shell-injection", "high", "Shell command with shell=True or os.system",
     re.compile(r"shell\s*=\s*True|\bos\.system\s*\(|\bos\.popen\s*\(")),
    ("dynamic-eval", "high", "Dynamic code execution", re.compile(r"(?<![\w.])(eval|exec)\s*\(")),
    ("unsafe-deserialize", "medium", "Unsafe deserialization", re.compile(r"\bpickle\.loads?\s*\(|\byaml\.load\s*\((?![^)]*SafeLoader)")),
    ("tls-verify-off", "medium", "TLS certificate verification disabled", re.compile(r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false")),
    ("weak-hash", "medium", "Weak hash used for secrets", re.compile(r"(?i)\b(md5|sha1)\s*\(")),
    ("debug-enabled", "low", "Debug mode enabled", re.compile(r"(?i)\bdebug\s*=\s*True\b|app\.run\([^)]*debug\s*=\s*True")),
    ("todo", "low", "Unresolved TODO/FIXME", re.compile(r"\b(TODO|FIXME|XXX)\b")),
]


def code_findings(text):
    findings = []
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        for rule, severity, title, pattern in CODE_RULES:
            if pattern.search(line):
                findings.append({"line": number, "rule": rule, "severity": severity, "title": title,
                                 "snippet": _redact(line.strip())[:140]})
    counts = Counter(item["severity"] for item in findings)
    verdict = "changes requested" if counts["high"] else "approve with comments" if findings else "approve"
    return {"kind": "code_review", "lines": len(lines), "verdict": verdict,
            "summary": {"high": counts["high"], "medium": counts["medium"], "low": counts["low"]},
            "findings": findings[:50]}


def _redact(line):
    line = re.sub(r"AKIA[0-9A-Z]{12}", "AKIA************", line)
    return re.sub(r"(['\"])([^'\"\s]{3})[^'\"\s]{3,}(['\"])", r"\1\2•••\3", line)


# ------------------------------------------------------------ invoice parsing
MONEY = r"([A-Z]{3}|[$€£₹])?\s?(-?\d{1,3}(?:[,\s]\d{3})*(?:\.\d{2})|-?\d+(?:\.\d{2}))"
CURRENCY_SYMBOL = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}


def _amount(raw):
    try:
        return Decimal(raw.replace(",", "").replace(" ", ""))
    except (InvalidOperation, AttributeError):
        return None


def _field(text, labels):
    for label in labels:
        match = re.search(rf"^\s*{label}\s*[:#]?\s*(.+?)\s*$", text, I | re.M)
        if match:
            return match.group(1).strip()
    return None


def invoice_fields(text):
    currency = None
    totals = {}
    for key, labels in {"subtotal": ["subtotal", "sub-total"], "tax": [r"tax(?:\s*\([^)]*\))?", "vat", "gst"],
                        "total": ["total due", "amount due", "grand total", "total"]}.items():
        for label in labels:
            match = re.search(rf"^\s*{label}\s*[:]?\s*{MONEY}\s*$", text, I | re.M)
            if match:
                totals[key] = _amount(match.group(2))
                currency = currency or match.group(1)
                break
    items = []
    for line in text.splitlines():
        match = re.match(rf"^\s*(?:[-*]\s*)?(.+?)\s{{2,}}(\d+(?:\.\d+)?)\s*(?:x|×)?\s+{MONEY}\s+{MONEY}\s*$", line)
        if match:
            items.append({"description": match.group(1).strip(), "quantity": float(match.group(2)),
                          "unit_price": str(_amount(match.group(4))), "amount": str(_amount(match.group(6)))})
            currency = currency or match.group(3) or match.group(5)
    currency = CURRENCY_SYMBOL.get(currency, currency) or _field(text, ["currency"]) or "USD"
    checks = []
    line_sum = sum((Decimal(item["amount"]) for item in items), Decimal("0"))
    if items and "subtotal" in totals:
        checks.append({"check": "line items add up to subtotal", "ok": line_sum == totals["subtotal"],
                       "expected": str(totals["subtotal"]), "observed": str(line_sum)})
    if {"subtotal", "tax", "total"} <= totals.keys():
        computed = totals["subtotal"] + totals["tax"]
        checks.append({"check": "subtotal plus tax equals total", "ok": computed == totals["total"],
                       "expected": str(totals["total"]), "observed": str(computed)})
    fields = {
        "invoice_number": _field(text, ["invoice (?:no\\.?|number|#)", "invoice"]),
        "vendor": _field(text, ["from", "vendor", "supplier", "seller"]),
        "bill_to": _field(text, ["bill to", "billed to", "customer"]),
        "issue_date": _field(text, ["invoice date", "issue date", "date of issue", "date"]),
        "due_date": _field(text, ["due date", "payment due"]),
        "payment_terms": _field(text, ["terms", "payment terms"]),
        "po_number": _field(text, ["po (?:number|no\\.?)", "purchase order"]),
    }
    missing = [name for name in ("invoice_number", "vendor", "issue_date", "due_date") if not fields[name]] + \
              (["total"] if "total" not in totals else [])
    return {"kind": "invoice", "fields": fields, "currency": currency,
            "totals": {key: str(value) for key, value in totals.items()}, "line_items": items,
            "checks": checks, "missing": missing,
            "status": "needs attention" if missing or any(not item["ok"] for item in checks) else "ready to post"}


# ----------------------------------------------------------- ticket triage
TICKET_CATEGORIES = {
    "outage": ["down", "outage", "not loading", "unavailable", "502", "503", "500 error", "can't access", "cannot access", "timeout"],
    "billing": ["invoice", "charge", "charged", "refund", "billing", "payment", "subscription", "price", "credit card"],
    "account_access": ["password", "login", "log in", "sign in", "locked out", "2fa", "mfa", "reset", "sso"],
    "bug": ["error", "bug", "crash", "broken", "doesn't work", "does not work", "exception", "fails", "incorrect"],
    "security": ["phishing", "breach", "hacked", "suspicious", "vulnerability", "leak", "unauthorized"],
    "feature_request": ["feature", "would be great", "please add", "request", "wish", "could you add", "integration"],
}
TEAMS = {"outage": "SRE on-call", "billing": "Billing ops", "account_access": "Identity support", "bug": "Product engineering",
         "security": "Security response", "feature_request": "Product management", "general": "Customer support"}
URGENT = ["urgent", "asap", "immediately", "critical", "production", "all users", "every customer", "losing money", "blocker"]
UPSET = ["frustrated", "angry", "unacceptable", "terrible", "disappointed", "cancel", "furious", "worst", "again"]


def ticket_classify(text):
    lowered = text.lower()
    scores = {name: sum(lowered.count(word) for word in words) for name, words in TICKET_CATEGORIES.items()}
    category = max(scores, key=scores.get) if max(scores.values()) else "general"
    urgency = sum(lowered.count(word) for word in URGENT)
    upset = sum(lowered.count(word) for word in UPSET)
    priority = ("P1" if category in {"outage", "security"} or urgency >= 2 else
                "P2" if urgency or category in {"bug", "account_access"} else "P3")
    subject = _field(text, ["subject"]) or next((line.strip() for line in text.splitlines() if line.strip()), "")
    customer = _field(text, ["from", "customer", "account"])
    return {"kind": "ticket", "subject": subject[:160], "customer": customer, "category": category,
            "priority": priority, "sentiment": "negative" if upset >= 2 else "frustrated" if upset else "neutral",
            "route_to": TEAMS[category], "signals": {name: score for name, score in scores.items() if score},
            "summary": _top_sentences(text, 1)}


# ---------------------------------------------------------- contract review
CONTRACT_TERMS = {
    "term": r"\b(?:term of|initial term|for a period of)\b[^.]{0,80}?\b(\d+|one|two|three|five)\s*\(?\d*\)?\s*(year|month)s?",
    "auto_renewal": r"\b(automatically renew\w*|auto-renew\w*)\b",
    "termination_notice": r"\b(\d+|thirty|sixty|ninety)\s*\(?\d*\)?\s*days?\b[^.]{0,40}\b(notice|prior written notice)\b",
    "governing_law": r"\bgoverned by the laws of\s+([^.,;]+)",
    "liability_cap": r"\bliability\b[^.]{0,120}\b(shall not exceed|limited to|capped at)\b([^.;]+)",
    "payment_terms": r"\b(net\s*\d+|within \d+ days of (?:receipt|invoice))\b",
    "confidentiality": r"\bconfidential(?:ity)?\b",
    "indemnification": r"\bindemnif\w+\b",
}
RISKS = [
    ("unlimited liability", re.compile(r"\bunlimited liability\b|\bno limitation of liability\b", I)),
    ("auto-renewal without notice window", re.compile(r"automatically renew(?![^.]{0,120}notice)", I)),
    ("unilateral changes", re.compile(r"\bmay (?:amend|modify|change) (?:this agreement|these terms) at any time\b", I)),
    ("exclusivity", re.compile(r"\bexclusiv\w+\b", I)),
    ("broad data use", re.compile(r"\b(?:use|exploit)\b[^.]{0,60}\b(?:customer data|client data)\b[^.]{0,60}\bfor any purpose\b", I)),
]


def contract_review(text):
    found = {}
    for name, pattern in CONTRACT_TERMS.items():
        match = re.search(pattern, text, I)
        if match:
            found[name] = " ".join(match.group(0).split())[:160]
    parties = re.findall(r"\bbetween\s+(.+?)\s+(?:\(|,)[^)]*?\)?\s*and\s+(.+?)\s*(?:\(|,|\.)", text, I)
    risks = [label for label, pattern in RISKS if pattern.search(text)]
    missing = [name for name in ("term", "termination_notice", "governing_law", "liability_cap") if name not in found]
    return {"kind": "contract", "parties": [part.strip() for part in parties[0]] if parties else [],
            "clauses": found, "risks": risks, "missing_clauses": missing,
            "recommendation": "escalate to counsel" if risks or len(missing) > 1 else "standard review",
            "summary": _top_sentences(text, 2)}


# --------------------------------------------------------------- summarize
STOP = set("""a an and are as at be by for from has have in is it its of on or our that the their this to was were will with
we you your they them he she i not but if so than then there these those which who what when where how can may also into
about more most such only other any all each per via""".split())


def _top_sentences(text, count):
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if len(s.split()) >= 5]
    if not sentences:
        return ""
    words = Counter(w for w in re.findall(r"[a-z']+", text.lower()) if w not in STOP and len(w) > 2)
    scored = sorted(range(len(sentences)), key=lambda i: -sum(words[w] for w in re.findall(r"[a-z']+", sentences[i].lower())) / (len(sentences[i].split()) ** 0.5))
    return " ".join(sentences[i] for i in sorted(scored[:count]))


def summarize(text):
    words = Counter(w for w in re.findall(r"[a-z']+", text.lower()) if w not in STOP and len(w) > 3)
    actions = [line.strip(" -*•") for line in text.splitlines()
               if re.search(r"\b(action item|todo|follow up|next step|owner:|will send|to do)\b", line, I)][:8]
    decisions = [line.strip(" -*•") for line in text.splitlines() if re.search(r"\b(decided|agreed|decision)\b", line, I)][:6]
    return {"kind": "summary", "summary": _top_sentences(text, 3), "key_terms": [w for w, _ in words.most_common(8)],
            "action_items": actions, "decisions": decisions, "words": len(text.split())}


def word_count(text):
    return {"kind": "word_count", "words": len(text.split())}


# ------------------------------------------------------------- translation
# A glossary translation: every word the glossary knows is translated, everything else (names, numbers,
# code, product terms) is left as written and counted, so the receipt says exactly how much was covered.
GLOSSARY = {
    "german": {
        "the": "die", "a": "ein", "an": "ein", "and": "und", "or": "oder", "of": "von", "to": "zu", "for": "für", "in": "in",
        "on": "auf", "with": "mit", "without": "ohne", "by": "von", "from": "von", "is": "ist", "are": "sind", "be": "sein",
        "will": "wird", "we": "wir", "you": "Sie", "your": "Ihr", "our": "unser", "this": "dieses", "that": "dass", "it": "es",
        "not": "nicht", "all": "alle", "each": "jede", "new": "neu", "customer": "Kunde", "customers": "Kunden",
        "service": "Dienst", "services": "Dienste", "data": "Daten", "contract": "Vertrag", "agreement": "Vereinbarung",
        "price": "Preis", "prices": "Preise", "pricing": "Preisgestaltung", "invoice": "Rechnung", "payment": "Zahlung",
        "days": "Tage", "day": "Tag", "month": "Monat", "months": "Monate", "year": "Jahr", "years": "Jahre",
        "team": "Team", "support": "Support", "delivery": "Lieferung", "shipment": "Sendung", "shipments": "Sendungen",
        "warehouse": "Lager", "route": "Route", "routes": "Routen", "release": "Veröffentlichung", "product": "Produkt",
        "products": "Produkte", "platform": "Plattform", "security": "Sicherheit", "proposal": "Angebot",
        "discount": "Rabatt", "annual": "jährlich", "monthly": "monatlich", "total": "gesamt", "per": "pro", "seat": "Platz",
        "seats": "Plätze", "launch": "Einführung", "faster": "schneller", "today": "heute", "now": "jetzt",
        "available": "verfügbar", "includes": "enthält", "include": "enthalten", "including": "einschließlich",
        "terms": "Bedingungen", "start": "Beginn", "end": "Ende", "date": "Datum", "notice": "Kündigungsfrist",
        "renewal": "Verlängerung", "implementation": "Implementierung", "training": "Schulung", "users": "Benutzer",
        "fleet": "Flotte", "tracking": "Verfolgung", "real-time": "Echtzeit", "dashboard": "Dashboard", "report": "Bericht",
        "reports": "Berichte", "team's": "des Teams", "every": "jede", "more": "mehr", "less": "weniger", "than": "als",
        "can": "kann", "help": "Hilfe", "helps": "hilft", "use": "verwenden", "uses": "verwendet", "up": "bis",
        "first": "erste", "one": "ein", "see": "sehen", "region": "Region", "regions": "Regionen", "confidential": "vertraulich",
        "prepared": "vorbereitet", "when": "wenn", "goes": "geht", "wrong": "schief", "minutes": "Minuten", "hours": "Stunden",
        "click": "Klick", "back": "zurück", "teams": "Teams", "found": "fanden", "based": "basierend", "survey": "Umfrage",
        "connects": "verbindet", "tools": "Werkzeuge", "already": "bereits", "setup": "Einrichtung", "takes": "dauert",
        "afternoon": "Nachmittag", "stays": "bleibt", "choose": "wählen", "book": "buchen", "demo": "Demo", "own": "eigenen",
        "deploy": "Deployment", "deploys": "Deployments", "timeline": "Zeitleiste", "alerts": "warnt", "before": "bevor",
        "bad": "fehlerhafte", "delays": "verzögert", "summary": "Zusammenfassung", "next": "nächste", "steps": "Schritte",
        "send": "senden", "pilot": "Pilotprojekt", "questionnaire": "Fragebogen", "processing": "Verarbeitung", "until": "bis",
        "beta": "Beta", "page": "Seite", "website": "Website", "engineering": "Entwicklung", "leads": "Leiter",
    },
    "spanish": {
        "the": "el", "a": "un", "an": "un", "and": "y", "or": "o", "of": "de", "to": "a", "for": "para", "in": "en",
        "on": "en", "with": "con", "without": "sin", "by": "por", "from": "de", "is": "es", "are": "son", "be": "ser",
        "will": "va a", "we": "nosotros", "you": "usted", "your": "su", "our": "nuestro", "this": "este", "that": "que",
        "it": "lo", "not": "no", "all": "todos", "each": "cada", "new": "nuevo", "customer": "cliente", "customers": "clientes",
        "service": "servicio", "services": "servicios", "data": "datos", "contract": "contrato", "agreement": "acuerdo",
        "price": "precio", "prices": "precios", "invoice": "factura", "payment": "pago", "days": "días", "day": "día",
        "month": "mes", "months": "meses", "year": "año", "years": "años", "team": "equipo", "support": "soporte",
        "product": "producto", "products": "productos", "platform": "plataforma", "security": "seguridad",
        "proposal": "propuesta", "discount": "descuento", "launch": "lanzamiento", "faster": "más rápido", "today": "hoy",
        "available": "disponible", "users": "usuarios", "report": "informe", "reports": "informes", "every": "cada",
        "more": "más", "help": "ayuda", "use": "usar",
    },
}
LANGUAGE_NAMES = {"german": "de", "deutsch": "de", "de": "de", "spanish": "es", "español": "es", "espanol": "es", "es": "es"}
PROTECTED = re.compile(r"^(?:[A-Z][a-z]+[A-Z]\w*|[A-Z]{2,}\w*|\w*\d[\w.,/%-]*|https?://\S+|\S+@\S+)$")


def translate_text(text):
    requested = (_field(text, ["target language", "translate to", "target"]) or "german").strip().lower()
    code = LANGUAGE_NAMES.get(requested, "de")
    glossary = GLOSSARY["german" if code == "de" else "spanish"]
    body = [line for line in text.splitlines() if not re.match(r"^\s*(target language|translate to|target)\s*:", line, I)]
    segments = [segment for segment in re.split(r"(?<=[.!?])\s+|\n+", "\n".join(body)) if segment.strip()]
    translated, known, protected, unknown = [], 0, 0, Counter()
    total = 0
    for segment in segments:
        out = []
        for token in segment.split():
            core = token.strip(".,;:!?()\"'*#[]")
            if not core:
                out.append(token)
                continue
            total += 1
            target = glossary.get(core.lower())
            if target and not PROTECTED.match(core):
                known += 1
                out.append(token.replace(core, target.capitalize() if core[:1].isupper() else target))
            else:
                if PROTECTED.match(core):
                    protected += 1
                elif re.search(r"[a-z]", core, I):
                    unknown[core.lower()] += 1
                out.append(token)
        translated.append(" ".join(out))
    coverage = round(100 * (known + protected) / total, 1) if total else 0.0
    return {"kind": "translation", "source_language": "en", "target_language": code, "segments": len(segments), "words": total,
            "translated_words": known, "kept_as_written": protected, "coverage_percent": coverage,
            "needs_human_translator": coverage < 60,
            "untranslated_terms": [word for word, _ in unknown.most_common(8)],
            "preview": [line[:200] for line in translated[:3]]}


# ------------------------------------------------------------ meeting minutes
SPEAKER = re.compile(r"^\s*(?:\[(?P<at>\d{1,2}:\d{2}(?::\d{2})?)\]\s*)?(?P<name>[A-Z][\w.'-]*(?: [A-Z][\w.'-]*)?)\s*:\s+(?P<said>\S.*)$")
ACTION_VERBS = r"(?:send|share|draft|prepare|review|schedule|update|fix|book|confirm|write|check|finish|circulate|chase|publish|follow up)"
ACTION = re.compile(r"(?i:\b(?:action(?: item)?|todo|to do|follow[- ]up|next step|owner)\b\s*[:\-])"
                    rf"|(?i:\bwill\s+{ACTION_VERBS})\b|\b[A-Z][a-z]+\s+to\s+(?i:{ACTION_VERBS})\b|\bI'll\b|\bI will\b|(?i:\bwe'll\b)(?! go with)")
OWNER = re.compile(r"(?i:\bowner\s*:\s*)([A-Z][a-z]+)|^(?i:action(?: item)?\s*[:\-]\s*)?([A-Z][a-z]+)\s+(?:will|to)\b")
DUE = re.compile(r"\b(?:by|before|due|on)\s+((?:next\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|"
                 r"end of (?:day|week|month)|eod|eow)|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|"
                 r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+\d{1,2})\b", I)
HEADER = re.compile(r"^(?:subject|date|attendees|participants|agenda|recording|duration|speakers|format|captured)\s*:", I)
NOT_A_SPEAKER = {"Subject", "Date", "Attendees", "Agenda", "Owner", "Action", "Decision", "Recording", "Duration", "Note", "Notes",
                 "Meeting", "Title", "Location", "Speakers", "Format", "Language", "Sample Rate", "Channels", "Captured"}


def _seconds(stamp):
    parts = [int(part) for part in stamp.split(":")]
    return sum(value * 60 ** index for index, value in enumerate(reversed(parts)))


def meeting_actions(text):
    attendees = [name.strip() for name in re.split(r",|;| and ", _field(text, ["attendees", "participants", "speakers"]) or "") if name.strip()]
    words_by_speaker, actions, decisions, questions, body = Counter(), [], [], [], []
    for raw in text.splitlines():
        line = raw.strip(" -*•\t")
        if not line:
            continue
        match = SPEAKER.match(line)
        speaker, said = (match.group("name"), match.group("said")) if match and match.group("name") not in NOT_A_SPEAKER else (None, line)
        if speaker:
            words_by_speaker[speaker] += len(said.split())
        if HEADER.match(line):
            continue
        if speaker or not HEADER.match(line):
            body.append(said)
        if ACTION.search(said):
            named = OWNER.search(said)
            owner = (named.group(1) or named.group(2)) if named else speaker
            due = DUE.search(said)
            actions.append({"owner": owner, "action": said[:200], "due": due.group(1) if due else None})
        if re.search(r"\b(decided|agreed|decision|we'll go with|signed off)\b", said, I):
            decisions.append(said[:200])
        if said.rstrip().endswith("?"):
            questions.append(said[:200])
    for speaker in words_by_speaker:
        if speaker not in attendees:
            attendees.append(speaker)
    total = sum(words_by_speaker.values())
    return {"kind": "meeting", "attendees": attendees, "action_items": actions[:15],
            "actions_without_owner": sum(1 for item in actions if not item["owner"]),
            "actions_without_due_date": sum(1 for item in actions if not item["due"]),
            "decisions": decisions[:8], "open_questions": questions[:8],
            "talk_share": {name: round(100 * count / total) for name, count in words_by_speaker.most_common()} if total else {},
            "summary": _top_sentences("\n".join(body), 2)}


# ------------------------------------------------------------- vector index
def chunk_index(text, *, target_words=80, overlap=15):
    """Split into overlapping chunks on paragraph boundaries, as a search index would, and report what was indexed."""
    if not 0 <= overlap < target_words:
        raise ValueError("overlap must be at least 0 and smaller than the chunk size")
    blocks = [" ".join(block.split()) for block in re.split(r"\n\s*\n", text) if block.strip()]
    chunks, current, heading, started_in = [], [], None, None
    for block in blocks:
        if re.match(r"^#{1,6}\s", block):
            heading = block.lstrip("# ").strip()[:80]
        words = block.split()
        while words:
            if len(current) <= overlap:
                started_in = heading
            room = target_words - len(current)
            current.extend(words[:room])
            words = words[room:]
            if len(current) >= target_words:
                chunks.append((started_in, current))
                current = current[len(current) - overlap:]   # not current[-overlap:], which keeps everything at 0
    if current and (not chunks or len(current) > overlap):
        chunks.append((started_in, current))
    seen, records, duplicates = set(), [], 0
    for number, (section, words) in enumerate(chunks):
        body = " ".join(words)
        digest = hashlib.sha256(body.lower().encode()).hexdigest()[:16]
        if digest in seen:
            duplicates += 1
        seen.add(digest)
        terms = Counter(w for w in re.findall(r"[a-z][a-z'-]+", body.lower()) if w not in STOP and len(w) > 3)
        records.append({"chunk": number, "section": section, "words": len(words), "id": digest,
                        "terms": [w for w, _ in terms.most_common(4)]})
    vocabulary = {w for w in re.findall(r"[a-z][a-z'-]+", text.lower()) if w not in STOP}
    sizes = [record["words"] for record in records]
    return {"kind": "index", "chunks": len(records), "duplicate_chunks": duplicates,
            "words": len(text.split()), "vocabulary": len(vocabulary),
            "average_chunk_words": round(sum(sizes) / len(sizes), 1) if sizes else 0,
            "chunk_words": {"target": target_words, "overlap": overlap},
            "sections": sorted({record["section"] for record in records if record["section"]}),
            "records": records[:20]}


# ------------------------------------------------------------ marketing copy
UNSUPPORTED_CLAIMS = re.compile(r"\b(best|#1|number one|world[- ]class|guaranteed?|100%|unbeatable|revolutionary|leading|"
                                r"fastest|cheapest|never fails?|zero risk|risk[- ]free|instantly)\b", I)
REGULATED = re.compile(r"\b(cures?|clinically proven|fda[- ]approved|hipaa[- ]compliant|gdpr[- ]certified|bank[- ]grade|military[- ]grade|"
                       r"unhackable|free forever)\b", I)
CALL_TO_ACTION = re.compile(r"\b(sign up|start (?:your )?(?:free )?trial|book a demo|get started|contact (?:us|sales)|learn more|try it|"
                            r"register|download|request (?:a )?(?:demo|quote))\b", I)
NUMBER_CLAIM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:%|x|times)\s+(?:faster|cheaper|more|less|fewer|better)\b", I)


def _syllables(word):
    word = word.lower()
    groups = re.findall(r"[aeiouy]+", word)
    count = len(groups) - (1 if word.endswith("e") and len(groups) > 1 else 0)
    return max(1, count)


def marketing_check(text):
    prose = "\n".join(line for line in text.splitlines() if not re.match(r"^\s*(?:#|brand|audience|channel|campaign)\b", line, I))
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", " ".join(prose.split())) if len(s.split()) >= 3]
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", prose)
    reading_ease = (206.835 - 1.015 * (len(words) / len(sentences)) - 84.6 * (sum(map(_syllables, words)) / len(words))
                    if sentences and words else 0.0)
    issues = []
    for label, pattern, severity in (("unsupported claim", UNSUPPORTED_CLAIMS, "medium"), ("regulated or risky term", REGULATED, "high")):
        for match in pattern.finditer(prose):
            issues.append({"type": label, "severity": severity, "text": match.group(0)})
    numbers = NUMBER_CLAIM.findall(prose)
    if numbers and not re.search(r"\b(based on|according to|source|study|survey|benchmark|measured|footnote|\*)", text, I):
        issues.append({"type": "number claim without a source", "severity": "medium", "text": NUMBER_CLAIM.search(prose).group(0)})
    brand = _field(text, ["brand"])
    if brand:
        wrong = sorted({m for m in re.findall(rf"\b{re.escape(brand)}\b", text, I) if m != brand})
        if wrong:
            issues.append({"type": "brand name written inconsistently", "severity": "low", "text": ", ".join(wrong)})
    long_sentences = [s[:120] for s in sentences if len(s.split()) > 30]
    exclamations = prose.count("!")
    if exclamations > 2:
        issues.append({"type": "too many exclamation marks", "severity": "low", "text": str(exclamations)})
    has_cta = bool(CALL_TO_ACTION.search(prose))
    if not has_cta:
        issues.append({"type": "no call to action", "severity": "low", "text": ""})
    high = sum(1 for issue in issues if issue["severity"] == "high")
    medium = sum(1 for issue in issues if issue["severity"] == "medium")
    return {"kind": "marketing_copy", "words": len(words), "sentences": len(sentences),
            "reading_ease": round(reading_ease, 1),
            "reading_level": "easy" if reading_ease >= 60 else "standard" if reading_ease >= 40 else "difficult",
            "call_to_action": has_cta, "long_sentences": long_sentences[:5], "issues": issues[:25],
            "verdict": "needs legal review" if high else "needs edits" if medium or len(issues) > 3 else "ready to publish"}


# -------------------------------------------------------- meeting recordings
def _duration_seconds(value):
    if not value:
        return None
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", value.strip()):
        return _seconds(value.strip())
    minutes = re.search(r"(\d+)\s*(?:min|minutes?)", value, I)
    seconds = re.search(r"(\d+)\s*(?:s|sec|seconds?)\b", value, I)
    if minutes or seconds:
        return int(minutes.group(1)) * 60 * (1 if minutes else 0) + (int(seconds.group(1)) if seconds else 0)
    return None


def transcribe_meeting(text):
    """A meeting recording's transcript and metadata: who spoke for how long, what was agreed, and what it contains.

    The Sandbox sends a synthetic recording manifest with its timestamped transcript instead of audio. A recording
    of someone's voice is voice data, so the result flags it as such."""
    turns = [(SPEAKER.match(line.strip()), line) for line in text.splitlines()]
    turns = [match for match, _ in turns if match and match.group("at") and match.group("name") not in NOT_A_SPEAKER]
    duration = _duration_seconds(_field(text, ["duration", "length"]))
    talk = Counter()
    for index, match in enumerate(turns):
        start = _seconds(match.group("at"))
        end = _seconds(turns[index + 1].group("at")) if index + 1 < len(turns) else (duration or start)
        talk[match.group("name")] += max(0, end - start)
    spoken = sum(len(match.group("said").split()) for match in turns)
    meeting = meeting_actions(text)
    contains = sorted({label for label, pattern in (
        ("phone number", r"\+?\d[\d ()-]{8,}\d"), ("email address", r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
        ("pricing", r"(?:[$€£₹]\s?\d|\b(?:USD|EUR|INR)\s?\d|\b\d+\s?%\s+discount|\bper seat\b)"))
        if re.search(pattern, text, I | re.M)})
    return {"kind": "transcript", "recording": _field(text, ["recording", "title"]), "voice_data": True,
            "audio_format": _field(text, ["format"]), "duration_seconds": duration, "speakers": len(talk),
            "talk_time_seconds": dict(talk.most_common()), "turns": len(turns), "words": spoken,
            "action_items": meeting["action_items"], "decisions": meeting["decisions"], "contains": contains,
            "summary": _top_sentences(" ".join(match.group("said") for match in turns), 2)}


PROCESSORS = {
    "code_findings": code_findings, "invoice_fields": invoice_fields, "ticket_classify": ticket_classify,
    "contract_review": contract_review, "summarize": summarize, "word_count": word_count,
    "translate_text": translate_text, "meeting_actions": meeting_actions, "chunk_index": chunk_index,
    "marketing_check": marketing_check, "transcribe_meeting": transcribe_meeting,
}


def run(processor, text):
    if processor not in PROCESSORS:
        raise ValueError(f"Unknown processor {processor}")
    return PROCESSORS[processor](text)
