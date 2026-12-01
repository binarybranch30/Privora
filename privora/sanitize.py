"""Privacy Autopilot: deterministic detection and sanitisation of sensitive data in an outgoing payload.

Four separate steps, all pure functions over the text:

    detect()     patterns and context find candidate spans (no language model)
    classify     each span gets a category, subcategory, severity and an honest confidence
    decide()     the organisation's per-category rule, adjusted by destination or agent, picks an action
    transform()  redact, tokenise ([EMAIL_01], consistent within one session) or partially mask

Confidence means what it says. A pattern match ("this is shaped like an e-mail address") is high
confidence about the shape, not proof that the value is sensitive. Names and addresses are guessed
from context and are always low confidence, so the decision asks a person to review them.

Nothing here logs, stores or transmits the text. Callers keep the raw payload in memory only.
Detection is not exhaustive: a payload with no findings is not proven safe.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import asdict, dataclass, field

CATEGORIES = ("credential", "financial", "personal", "confidential", "infrastructure")
ACTIONS = ("allow", "redact", "tokenise", "mask", "review", "block")
SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "info": 1}
CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}

# Sensible defaults for a demonstration; every organisation sets its own.
DEFAULT_RULES = {
    "credential": "block",
    "financial": "tokenise",
    "personal": "tokenise",
    "confidential": "review",
    "infrastructure": "redact",
}

# Example destinations and how they adjust the defaults. A CRM is where customer records belong;
# an external AI service is the least trusted place for internal material.
DESTINATIONS = {
    "github-mcp": {"name": "GitHub MCP", "overrides": {}},
    "slack-mcp": {"name": "Slack MCP", "overrides": {"confidential": "review"}},
    "gdrive-mcp": {"name": "Google Drive MCP", "overrides": {}},
    "crm": {"name": "CRM integration", "overrides": {"personal": "allow"}},
    "external-ai": {"name": "External AI service", "overrides": {"confidential": "block"}},
}

# Placeholder names used by tokenisation.
LABEL = {
    "email": "EMAIL", "phone": "PHONE", "person_name": "PERSON", "postal_address": "ADDRESS", "national_id": "ID_NUMBER",
    "card_number": "CARD", "iban": "IBAN", "account_number": "ACCOUNT_ID", "ifsc": "BANK_CODE",
    "private_key": "PRIVATE_KEY", "api_key": "API_KEY", "access_token": "TOKEN", "password": "PASSWORD", "secret": "SECRET",
    "confidential_label": "LABEL", "internal_project": "PROJECT", "custom_keyword": "KEYWORD",
    "private_ip": "IP_ADDRESS", "internal_host": "HOSTNAME", "connection_string": "CONNECTION_STRING",
}
# Partial masking would leave part of a secret readable; these fall back to redaction.
NEVER_MASK = {"credential", "infrastructure"}


@dataclass(frozen=True)
class Finding:
    start: int
    end: int
    category: str
    subcategory: str
    severity: str
    confidence: str
    why: str


@dataclass
class Assessment:
    findings: list[dict]
    sanitised: str
    transformations: list[dict]
    decision: str
    reasons: list[str]
    rules: dict
    summary: dict = field(default_factory=dict)


# ----------------------------------------------------------------------- detection
def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for char in reversed(digits):
        value = int(char)
        if flip:
            value = value * 2 - 9 if value > 4 else value * 2
        total, flip = total + value, not flip
    return total % 10 == 0


def _iban_ok(value: str) -> bool:
    text = (value[4:] + value[:4]).upper()
    number = "".join(str(int(char, 36)) for char in text)
    return int(number) % 97 == 1


I = re.IGNORECASE
# (subcategory, category, severity, confidence, why, pattern, group holding the value, optional validator)
PATTERNS = [
    # Credentials and secrets
    ("private_key", "credential", "critical", "high", "private key block", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z]+ )*PRIVATE KEY-----|$)"), 0, None),
    ("access_token", "credential", "critical", "high", "GitHub token format", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"), 0, None),
    ("api_key", "credential", "critical", "high", "Stripe-style secret key format", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{8,}\b"), 0, None),
    ("api_key", "credential", "critical", "high", "OpenAI/Anthropic-style key format", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}\b"), 0, None),
    ("api_key", "credential", "critical", "high", "AWS access key format", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0, None),
    ("access_token", "credential", "critical", "high", "Slack token format", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"), 0, None),
    ("access_token", "credential", "critical", "high", "JSON Web Token format", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), 0, None),
    ("password", "credential", "critical", "high", "value assigned to a password",
     re.compile(r"\b(?:password|passwd|pwd|passcode|pass phrase|passphrase)\b\s*(?:is|=|:|was)\s*[\"']?([^\s\"',;]{3,})", I), 1, None),
    ("secret", "credential", "critical", "medium", "value assigned to a key, token or secret",
     re.compile(r"\b(?:api[ _-]?key|access[ _-]?key|secret(?:[ _-]?key)?|auth(?:entication)?[ _-]?token|bearer|token|client[ _-]?secret)\b"
                r"\s*(?:is|=|:)\s*[\"']?([A-Za-z0-9_\-./+=]{12,})", I), 1, None),
    # Infrastructure
    ("connection_string", "infrastructure", "critical", "high", "database connection string",
     re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|amqp|mssql|sqlserver)://[^\s\"'<>]+", I), 0, None),
    ("private_ip", "infrastructure", "medium", "high", "private network address",
     re.compile(r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"), 0, None),
    ("internal_host", "infrastructure", "medium", "high", "internal host name",
     re.compile(r"\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:internal|corp|local|lan|intranet)\b", I), 0, None),
    # Financial
    ("card_number", "financial", "high", "high", "card-number pattern that passes the Luhn check",
     re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), 0, lambda value: _luhn(re.sub(r"\D", "", value)) and 13 <= len(re.sub(r"\D", "", value)) <= 19),
    ("iban", "financial", "high", "high", "IBAN with a valid check digit",
     re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"), 0, _iban_ok),
    ("account_number", "financial", "high", "medium", "number described as an account",
     re.compile(r"\b(?:account|acct|a/c)(?:\s+(?:number|no\.?|#))?\s*(?:is|:)?\s*#?\s*(\d{5,18})\b", I), 1, None),
    ("ifsc", "financial", "medium", "medium", "Indian bank branch code (IFSC) pattern", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"), 0, None),
    # Personal
    ("email", "personal", "high", "high", "e-mail address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), 0, None),
    ("phone", "personal", "high", "high", "international phone number",
     re.compile(r"(?<![\w+])\+\d{1,3}[\s.-]?(?:\(?\d{1,4}\)?[\s.-]?){2,4}\d{2,4}\b"), 0, lambda value: 9 <= len(re.sub(r"\D", "", value)) <= 15),
    ("phone", "personal", "high", "medium", "10-digit mobile number pattern", re.compile(r"(?<![\d+])[6-9]\d{9}\b"), 0, None),
    ("national_id", "personal", "high", "high", "Indian PAN format", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), 0, None),
    ("national_id", "personal", "high", "medium", "US Social Security number pattern", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), 0, None),
    ("national_id", "personal", "high", "medium", "number described as Aadhaar",
     re.compile(r"\baadhaar\b[^\d\n]{0,20}(\d{4}\s?\d{4}\s?\d{4})\b", I), 1, None),
    ("person_name", "personal", "medium", "low", "capitalised name after a word that usually introduces a person",
     re.compile(r"\b(?i:customer|client|patient|employee|user|contact|owner|manager|mr\.?|mrs\.?|ms\.?|dr\.?|owned by|managed by|assigned to|signed by|name is|named)\s+"
                r"((?:[A-Z][a-z]+)(?:\s+[A-Z][a-z]+){0,2})\b"), 1, None),
    ("postal_address", "personal", "medium", "low", "street-address shape",
     re.compile(r"\b\d{1,5},?\s+(?:[A-Z][a-z]+\s){1,4}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Boulevard|Blvd|Nagar|Marg|Layout|Cross|Main)\b\.?"), 0, None),
    # Business-confidential
    ("confidential_label", "confidential", "medium", "high", "confidentiality label",
     re.compile(r"\b(?:strictly confidential|confidential|internal only|internal use only|do not (?:distribute|share)|proprietary|under nda|top secret)\b", I), 0, None),
    ("internal_project", "confidential", "medium", "medium", "named internal project", re.compile(r"\bProject\s+[A-Z][a-zA-Z0-9]+\b"), 0, None),
]
# Words that read like names after "customer" etc. but aren't.
NOT_NAMES = {"Support", "Service", "Success", "Care", "Account", "Team", "Portal", "Data", "Experience", "Id", "Number"}


def detect(text: str, keywords: list[str] | tuple = ()) -> list[Finding]:
    """Every candidate span, overlaps resolved: the more severe (then longer, then more confident) wins."""
    candidates = []
    for subcategory, category, severity, confidence, why, pattern, group, check in PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span(group)
            value = text[start:end]
            trimmed = value.rstrip(".,;:!?)]}'\"")      # sentence punctuation is never part of a value
            end -= len(value) - len(trimmed)
            value = trimmed
            if not value.strip() or (check and not check(value)):
                continue
            if subcategory == "person_name":
                words = value.split()
                while words and words[-1] in NOT_NAMES:
                    words.pop()
                if not words:
                    continue
                end = start + len(" ".join(words))
            candidates.append(Finding(start, end, category, subcategory, severity, confidence, why))
    for word in keywords:
        word = word.strip()
        if 2 <= len(word) <= 60:
            for match in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", text, I):
                candidates.append(Finding(match.start(), match.end(), "confidential", "custom_keyword", "medium", "high", "custom sensitive keyword"))
    candidates.sort(key=lambda f: (-SEVERITY_RANK[f.severity], -(f.end - f.start), -CONFIDENCE_RANK[f.confidence], f.start))
    # Kept spans never overlap, so ordered by start they are also ordered by end: checking the
    # neighbours either side of where a candidate would go is enough (O(n log n), not O(n²)).
    starts: list[int] = []
    kept: list[Finding] = []
    for item in candidates:
        at = bisect.bisect_left(starts, item.start)
        if at > 0 and kept[at - 1].end > item.start:
            continue
        if at < len(kept) and kept[at].start < item.end:
            continue
        starts.insert(at, item.start)
        kept.insert(at, item)
    return kept


# ----------------------------------------------------------------------- rules and decision
def effective_rules(rules: dict | None, destination: str | None, agent: str | None, overrides: list[dict] | tuple = ()) -> dict:
    """Organisation rules, then the destination's adjustments, then explicit overrides for this destination or agent."""
    result = dict(DEFAULT_RULES)
    result.update({k: v for k, v in (rules or {}).items() if k in CATEGORIES and v in ACTIONS})
    result.update(DESTINATIONS.get(destination or "", {}).get("overrides", {}))
    for item in overrides or ():
        if item.get("category") in CATEGORIES and item.get("action") in ACTIONS:
            if (not item.get("destination") or item["destination"] == destination) and (not item.get("agent") or item["agent"] == agent):
                result[item["category"]] = item["action"]
    return result


def _action_for(finding: Finding, rules: dict) -> str:
    action = rules[finding.category]
    if action == "mask" and finding.category in NEVER_MASK:
        return "redact"
    return action


# ----------------------------------------------------------------------- transformation
def _mask(finding: Finding, value: str) -> str:
    if finding.subcategory == "email" and "@" in value:
        local, domain = value.split("@", 1)
        return f"{local[:1]}***@{domain}"
    digits = re.sub(r"\D", "", value)
    if finding.subcategory in {"phone", "card_number", "account_number", "iban", "national_id"} and len(digits) >= 4:
        return "•" * max(4, len(digits) - 4) + digits[-4:]
    if finding.subcategory == "person_name":
        return " ".join(part[:1] + "." for part in value.split())
    return value[:1] + "***"


def assess(text: str, *, rules: dict | None = None, destination: str | None = None, agent: str | None = None,
           overrides: list[dict] | tuple = (), keywords: list[str] | tuple = (), reviewed: dict | None = None) -> Assessment:
    """Detect, decide and transform. Returns findings with positions, the sanitised text and the decision.

    `reviewed` maps a finding's span ("start:end") to "confirm" (it is sensitive: apply the rule) or
    "dismiss" (not sensitive: leave it). Only low-confidence findings can be reviewed this way; a policy
    that blocks a category, or requires review for it, still applies."""
    reviewed = reviewed or {}
    applied = effective_rules(rules, destination, agent, overrides)
    findings = detect(text, keywords)
    tokens: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}
    pieces, cursor, written = [], 0, 0    # `written`: length of the sanitised text so far
    out_findings, transformations, reasons = [], [], []
    blocked, review = [], []
    for index, finding in enumerate(findings):
        value = text[finding.start:finding.end]
        action = _action_for(finding, applied)
        verdict = reviewed.get(f"{finding.start}:{finding.end}") if finding.confidence == "low" else None
        if verdict == "dismiss":
            action = "allow"
        # A guess (low confidence) is never silently transformed or let through: a person reviews it.
        needs_review = finding.confidence == "low" and action not in ("allow", "block") and verdict != "confirm"
        if action == "block":
            blocked.append(finding)
        elif action == "review" or needs_review:
            review.append(finding)
        # What each action does to the text:
        #   redact   → [REDACTED_EMAIL]          tokenise → [EMAIL_01] (same value, same token)
        #   mask     → j***@gmail.com            allow    → unchanged
        #   review / block → unchanged, except credentials, which are never shown even in a preview
        replacement = None
        if action == "redact" or (action in ("review", "block") and finding.category == "credential"):
            replacement = f"[REDACTED_{LABEL[finding.subcategory]}]"
        elif action == "tokenise":
            key = (LABEL[finding.subcategory], value.strip().lower())
            if key not in tokens:
                counters[key[0]] = counters.get(key[0], 0) + 1
                tokens[key] = f"[{key[0]}_{counters[key[0]]:02d}]"
            replacement = tokens[key]
        elif action == "mask":
            replacement = _mask(finding, value)
        gap = text[cursor:finding.start]
        out = replacement if replacement is not None else value
        pieces.append(gap)
        new_start = written + len(gap)
        pieces.append(out)
        written = new_start + len(out)
        cursor = finding.end
        record = asdict(finding) | {"id": f"F{index + 1:02d}", "action": action, "needs_review": needs_review, "reviewed": verdict,
                                    "label": LABEL[finding.subcategory], "replacement": replacement,
                                    "preview": _mask(finding, value) if finding.category not in NEVER_MASK else "•" * min(12, len(value))}
        out_findings.append(record)
        if replacement is not None:
            transformations.append({"finding": record["id"], "start": finding.start, "end": finding.end,
                                    "new_start": new_start, "new_end": new_start + len(replacement), "replacement": replacement})
    pieces.append(text[cursor:])
    sanitised = "".join(pieces)

    if blocked:
        decision = "BLOCK"
        kinds = sorted({f.subcategory.replace("_", " ") for f in blocked})
        reasons.append(f"Policy blocks {', '.join(kinds)} for this destination; the request must not leave.")
    elif review:
        decision = "REVIEW"
        if any(f.confidence == "low" for f in review):
            reasons.append("Some findings are guesses from context (names, addresses); a person should confirm them.")
        if any(applied[f.category] == "review" for f in review):
            cats = sorted({f.category for f in review if applied[f.category] == "review"})
            reasons.append(f"Policy requires human approval for {', '.join(cats)} information.")
    elif transformations:
        decision = "SANITISE"
        reasons.append("Sensitive values were replaced; the rest of the request keeps its meaning and can be sent.")
    else:
        decision = "ALLOW"
        reasons.append("No restricted information was found by the supported patterns. That is not proof the text is safe.")

    by_severity = {level: sum(f.severity == level for f in findings) for level in SEVERITY_RANK}
    by_category = {category: sum(f.category == category for f in findings) for category in CATEGORIES}
    summary = {"findings": len(findings), "transformations": len(transformations), "by_severity": by_severity,
               "by_category": by_category, "high_risk": by_severity["critical"] + by_severity["high"]}
    return Assessment(out_findings, sanitised, transformations, decision, reasons, applied, summary)
