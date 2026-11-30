"""Deterministic document processors run by the receiving services.

Each processor does real work on the delivered text and returns a JSON-safe result.
They are deliberately rule-based so results are reproducible and explainable.
"""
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


PROCESSORS = {
    "code_findings": code_findings, "invoice_fields": invoice_fields, "ticket_classify": ticket_classify,
    "contract_review": contract_review, "summarize": summarize, "word_count": word_count,
}


def run(processor, text):
    if processor not in PROCESSORS:
        raise ValueError(f"Unknown processor {processor}")
    return PROCESSORS[processor](text)
