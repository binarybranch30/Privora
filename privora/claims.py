"""Deterministic extraction of data-use claims from privacy-policy text.

Each policy sentence that talks about one of the data-use topics is turned into a
claim with the exact sentence as its evidence. A sentence that is clearly about a
topic but cannot be read with confidence becomes an AMBIGUOUS claim instead of being
guessed at. Nothing here grants access: the engine compares the claims with the
organisation's rules.
"""
import hashlib
import json
import math
import re
import unicodedata
from dataclasses import asdict, dataclass

# The four original topics. Their readings, labels and fingerprint never change with the extended ones.
DIMENSIONS = ("training", "retention", "sharing", "human_review")
# Extended topics (proposed, awaiting approval): always read and shown, but only enforced, and only part of a
# version's meaning (claims_digest), when the current rule version lists a requirement for them.
EXTENDED_DIMENSIONS = ("residency", "secondary_use", "deletion", "opt_out")
ALL_DIMENSIONS = DIMENSIONS + EXTENDED_DIMENSIONS

LABELS = {
    "training": "AI training",
    "retention": "Data retention",
    "sharing": "Third-party sharing",
    "human_review": "Human review",
    "residency": "Data residency",
    "secondary_use": "Other uses of content",
    "deletion": "Deletion on request",
    "opt_out": "Opt-out scope",
}

# Worst-case ordering. Higher means more permissive for the provider.
SEVERITY = {
    "training": {"PROHIBITED": 0, "OPT_IN": 1, "OPT_OUT": 2, "PERMITTED": 3},
    "sharing": {"NONE": 0, "SERVICE_PROVIDERS_ONLY": 1, "PARTNERS": 2, "SALE": 3},
    "human_review": {"NONE": 0, "ABUSE_ONLY": 1, "PERMITTED": 2},
    "secondary_use": {"NONE": 0, "WITH_CONSENT": 1, "AGGREGATED": 2, "PERMITTED": 3, "ADVERTISING": 4},
    "deletion": {"VERIFIED": 0, "UNVERIFIED": 1, "NOT_COMMITTED": 2},
    "opt_out": {"ACCOUNT": 0, "PER_USER": 1, "NONE": 2},
}
# Commitments add up rather than compete: a policy that lets admins delete from a console and also confirms
# deletion in writing offers confirmed deletion. An explicit refusal still wins over any commitment.
PRECEDENCE = {"deletion": ("NOT_COMMITTED", "VERIFIED", "UNVERIFIED"), "opt_out": ("NONE", "ACCOUNT", "PER_USER")}
# Residency values are sets of these, joined with commas ("EU,US"). GLOBAL means no stated limit.
REGIONS = {
    "EU": "the EU/EEA", "UK": "the United Kingdom", "CH": "Switzerland", "EUROPE": "Europe", "US": "the United States",
    "CA": "Canada", "AU": "Australia", "IN": "India", "JP": "Japan", "SG": "Singapore", "BR": "Brazil", "KR": "South Korea",
    "CUSTOMER_SELECTED": "the region the customer selects", "GLOBAL": "any country",
}


@dataclass(frozen=True)
class Claim:
    dimension: str
    value: str | None
    quote: str
    status: str  # RESOLVED or AMBIGUOUS


@dataclass(frozen=True)
class DimensionState:
    dimension: str
    status: str  # RESOLVED, AMBIGUOUS or MISSING
    value: str | None
    quotes: tuple[str, ...]
    ambiguous: tuple[str, ...]


I = re.IGNORECASE
# "without" is not a negation on its own ("without remuneration"); consent forms are read by OPT_IN.
NEGATION = re.compile(r"\b(not|never|no|neither|nor|prohibit\w*|exclud\w*|refrain\w*)\b|n't\b"
                      r"|\b(?:restrict\w*|prevent\w*|bar|bars|barred)\b[^.;]{0,60}\bfrom\b", I)
CLAUSE_SPLIT = re.compile(r";|\s+but\s+|,?\s+however,?\s+|,\s+(?:and|while|whereas)\s+(?=(?:we|our|your|customer|it|they|this|these|such|any|all)\b)"
                          # "We do not sell customer content and we use it to train": a negation stays on its own verb.
                          r"|\s+and\s+(?=(?:we|it|they|our)\b)"
                          r"|,\s+which\s+(?=(?:we|it|they|our)\b)", I)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(\[0-9§])")
SECTION_NUMBER = re.compile(r"^(?:§\s*)?\d+(?:\.\d+)*[.)]?\s+")

# --- Topic relevance -------------------------------------------------------
ML_WORD = r"(?:models?|ai|artificial intelligence|algorithms?|machine[- ]learning|llms?|neural networks?|foundation models?)"
TRAINING_TOPIC = re.compile(
    # "Training" alone often means staff training; require a machine-learning context.
    rf"\btrain(?:s|ed|ing)?\b[^.;]{{0,60}}\b{ML_WORD}\b|\b{ML_WORD}\b[^.;]{{0,60}}\btrain(?:s|ed|ing)?\b"
    r"|\btrain(?:s|ed|ing)? (?:on|with|using) (?:your|customer|user|personal|submitted|our users)"
    rf"|\b(?:improv\w*|develop\w*|build\w*|enhanc\w*|refin\w*|fine[- ]tun\w*)\b[^.;]{{0,50}}\b{ML_WORD}\b"
    rf"|\b{ML_WORD}\b[^.;]{{0,20}}\b(?:development|improvement|research|enhancement)\b",
    I,
)
# "our use of your Content for training": training on content, though no model word is nearby.
CONTENT_FOR_TRAINING = re.compile(
    r"\bus(?:e|es|ed|ing)\b[^.;]{0,30}\b(?:content|data|inputs?|prompts?|conversations?|recordings?|audio)\b[^.;]{0,20}"
    r"\bfor (?:model |ai )?training\b(?!\s+(?:of\s+)?(?:our\s+|your\s+)?(?:staff|employees|personnel|support|agents|team|people))",
    I,
)
# A training setting needs no data noun: "Model improvement is turned on by default".
TRAINING_SETTING = re.compile(
    rf"\b{ML_WORD} (?:improvement|training)\b[^.;]{{0,40}}\b(?:by default|turned on|switched on|enabled|opt[- ]?out|opt[- ]?in|turn it off)\b", I)
RETENTION_VERB = re.compile(r"\b(retain\w*|retention|stor(?:e|es|ed|ing)|keep|keeps|kept|delet\w*|purg\w*|eras\w*|destroy\w*|discard\w*)\b", I)
RETENTION_TIME = re.compile(
    r"\b(days?|weeks?|months?|years?|hours?|decades?|yrs?|mos?|indefinite\w*|as long as|period|forever|permanent\w*|immediately|"
    r"after (?:processing|the request|completion|use|we process)|once processed|zero[- ]retention|no longer than)\b",
    I,
)
SHARING_VERB = re.compile(r"\b(shar(?:e|es|ed|ing)|disclos\w*|sell|sells|sold|selling|rent\w*|transfer\w*|provid(?:e|es|ed)|licens(?:e|es|ed|ing)|moneti[sz]\w*|mak(?:e|es|ing)\b[^.;]{0,40}\bavailable)\b", I)
SHARING_PARTY = re.compile(
    r"\b(third[- ]part(?:y|ies)|partners?|affiliat\w*|advertis\w*|vendors?|sub-?processors?|service providers?|"
    r"other (?:companies|organi[sz]ations|businesses)|data brokers?|marketers?|sponsors?|corporate family|(?:group|parent|sister) compan(?:y|ies)|subsidiar(?:y|ies))\b",
    I,
)
HUMAN_ACTOR = re.compile(
    r"\b(humans?|employees?|staff|personnel|contractors?|reviewers?|moderators?|annotators?|our team|"
    r"team members|manual(?:ly)?|persons?|people|individuals?|no one|nobody)\b"
    # "Our trust and safety team", "the support team"; the customer's own team is excluded by CUSTOMER_SIDE.
    r"|(?<!\w)(?!(?:your|their|customer|customers|user|users|client|clients|the customer's)\b)[a-z]+(?: and [a-z]+)? team\b",
    I,
)
# A claim must be about the customer's content or data, not products, people or services.
DATA_NOUN = re.compile(
    r"\b(content|data|information|documents?|files?|texts?|inputs?|outputs?|prompts?|conversations?|messages?|"
    r"submissions?|materials?|records?|code|tickets?|invoices?|uploads?|backups?|recordings?|transcripts?|transcriptions?|audio)\b",
    I,
)
# Sharing needs someone actually handing data over: "we share ...", or "... is shared".
SHARING_ACT = re.compile(
    r"\b(we|us|our company)\b[^.;]{0,50}\b(shar(?:e|es|ed|ing)|disclos\w*|provid(?:e|es)|transfer\w*|sell|sells|rent|licens(?:e|es)|moneti[sz]\w*|mak(?:e|es)\b[^.;]{0,40}\bavailable|giv(?:e|es))\b"
    r"|\b(is|are|be|been|being|may be|will be)\s+(?:only\s+|never\s+|not\s+)?(shared|disclosed|provided|transferred|sold|rented|made available|given)\b",
    I,
)
# A party as the subject receiving the data: "Our partners may access your content", "Third parties may receive ...".
PARTY_ACT_NEAR = re.compile(
    r"\b(?:partners?|affiliates?|third[- ]part(?:y|ies)|advertisers?|vendors?|service providers?|sub-?processors?|data brokers?|marketers?)\b"
    r"([^.;]{0,30})\b(?:access(?:es)?|receiv(?:e|es)|obtain(?:s)?|view(?:s)?)\b",
    I,
)
# Someone else is the one receiving: "third party services that you access", "an account you have with a third party,
# we'll receive information". Only these are skipped; "Third parties, such as advertisers, may receive" still counts.
OWN_SUBJECT = re.compile(r"\b(?:we|you|i)(?:'ll|'d|'re|\s+(?:will|may|can|would|might|could|also|then|do))?\s*$", I)


class _PartyAct:
    """PARTY_ACT.search(clause): a party within a few words of receiving, unless we or you are the subject."""

    @staticmethod
    def search(clause):
        return next((match for match in PARTY_ACT_NEAR.finditer(clause) if not OWN_SUBJECT.search(match.group(1))), None)


PARTY_ACT = _PartyAct()
# "links to third-party products" names someone else's offering. A third party after "with", "to" or "by" is a
# recipient and always counts ("disclosed to third-party platforms", "shared with third-party services").
PARTY_AS_MODIFIER = re.compile(r"\bthird[- ]part(?:y|ies)\s+(?:products?|services?|apps?|applications?|sites?|websites?|content|platforms?|"
                               r"tools?|integrations?|links?|offerings?|activities|events)\b(?!\s+providers?\b)", I)
RECIPIENT_BEFORE = re.compile(r"\b(?:with|to|by|among|between|for)\s+(?:the\s+|certain\s+|other\s+|some\s+|selected\s+|trusted\s+)?$", I)
LINKS_BEFORE = re.compile(r"\blinks?\s+to\s+$", I)
# A third party publishing its own material: "allow third parties to make their content and information available".
THEIR_OWN_PUBLISHED = re.compile(
    r"\b(?:allow|allows|let|lets|permit|permits|enable|enables)\s+third[- ]part(?:y|ies)\s+to\s+(?:make|share|publish|post|provide|offer|display)"
    r"\s+(?:their|its)\s+(?:own\s+)?(?:content|information|data|materials?)(?:\s+and\s+(?:content|information|data|materials?))?"
    r"(?:\s+available)?", I)


def _without_non_recipients(clause):
    """The clause with only those mentions of third parties removed that can't be a recipient of the customer's data."""
    clause = THEIR_OWN_PUBLISHED.sub(" ", clause)
    kept, last = [], 0
    for match in PARTY_AS_MODIFIER.finditer(clause):
        before = clause[:match.start()]
        if RECIPIENT_BEFORE.search(before) and not LINKS_BEFORE.search(before):
            continue
        kept.append(clause[last:match.start()])
        last = match.end()
    return "".join(kept) + clause[last:]
# Negations that don't actually rule anything out: "it is not true that we do not", "we never fail to",
# "we cannot guarantee that ... will not", "nothing ... prevents us", "we make no commitment not to".
HEDGED_NEGATION = re.compile(
    r"\bnot true that\b|\bnever fail\w*\b|\b(?:can ?not|can't|do not|don't|cannot)\s+(?:guarantee|promise|ensure|warrant)\b"
    r"|\bno (?:commitment|guarantee|promise|obligation|assurance)\b|\bnothing\b[^.;]{0,80}\bprevents?\b"
    r"|\bnot (?:prevent|restrict|prohibit|stop)\w*\b",
    I,
)
# Conditions that undo a training prohibition: "without first notifying you", "unless you are on a free plan",
# "except to train", "we do not currently ...", "after 2026". Consent conditions are read as OPT_IN before this.
UNDOING_CONDITION = re.compile(
    r"\bunless\b|\bexcept\b|\bother than\b|\bcurrently\b|\bat (?:this|the moment|present)\b|\bfor now\b"
    r"|\b(?:after|from|starting|beginning|until)\s+(?:\w+\s+)?(?:19|20)\d{2}\b"
    r"|\bwithout\b(?!\s+(?:your\s+|the customer's\s+|customer's\s+|their\s+)?(?:prior\s+|express\s+|explicit\s+|written\s+)?"
    r"(?:consent|permission|authori[sz]ation|instruction|agreement))",
    I,
)
LATER_ALLOWANCE = re.compile(r"\bbut\b[^.;]{0,60}\b(?:may|might|could|reserve)\b", I)
# A retention period with an open-ended extension: "30 days, or longer where required", "unless a longer period is needed",
# "unless required for our legitimate business interests". A choice by the customer ("unless you ask us") doesn't extend it.
OPEN_EXTENSION = re.compile(
    r"\bor longer\b|\blonger (?:period|retention|time)\b|\bextended\b"
    r"|\bunless\b(?![^.;]{0,30}\byou\b)[^.;]{0,80}\b(?:required|needed|necessary|neccessary|appropriate|legitimate)\b",
    I,
)
# A period counted from when the account closes keeps content for as long as the account exists.
ACCOUNT_ANCHOR = re.compile(
    r"\baccount (?:closure|is closed|has been closed|deletion|is deleted|cancell?ation)\b|\bclos(?:e|es|ing|ure of) (?:your |the )?account\b"
    r"|\blife(?:time)? of (?:your |the )?account\b|\bstop using\b|\b(?:delete|deletes|cancel|cancels) (?:your |the |their )?(?:account|subscription)\b",
    I,
)
NOT_OPTED_OUT = re.compile(r"\bnot opted?[- ]?out\b|\bunless you (?:have )?opt(?:ed)?[- ]?out\b", I)
# A refusal to use content for product development covers training too ("will not use Customer
# Content to develop or improve the Services"). The positive form is too vague to read as training.
SERVICE_IMPROVEMENT = re.compile(r"\bus(?:e|ed|es|ing)\b[^.;]{0,60}\bto (?:develop|improve|enhance|train)\b[^.;]{0,40}\b(?:services?|products?)\b", I)
# The customer fine-tuning its own model with its own data is not the provider training on it.
CUSTOMER_TUNING = re.compile(r"\b(?:you|customers?) (?:can|may|could)\b|\byour own\b|\ballows? (?:you|customers?)\b|\(?custom\)? models?\b", I)
# Changelog entries ("4 September 2024 Added information about ...") describe edits, not terms.
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
CHANGELOG = re.compile(rf"^(?:\d{{1,2}} )?{MONTH}(?: \d{{1,2}},)? \d{{4}}\b|^\d{{4}}-\d{{2}}-\d{{2}}\b")
# What the customer must or may not do is an obligation on the customer, not a claim about the provider.
CUSTOMER_OBLIGATION = re.compile(
    r"^\W*(?:\(?[a-z0-9]{1,3}\)\s*)?(?:the\s+)?(?:customer|customers|you|licensee|end users?)\s+"
    r"(?:will|shall|must|agrees?|acknowledges?|represents?|warrants?|is responsible|are responsible|may not|cannot|can not)\b",
    I,
)
# Access controls say who could reach data, not that people read it.
ACCESS_CONTROL = re.compile(
    r"\b(?:authori[sz]ed to access|access (?:controls?|rights|privileges|provisioning|reviews?|is (?:limited|restricted|removed|revoked))"
    r"|job (?:functions?|duties|responsibilit\w*)|need[- ]to[- ]know|least[- ]privilege|background checks?|non-?disclosure"
    r"|confidentiality (?:agreements?|obligations?)|security (?:training|awareness)|role changes?|gaining access)\b",
    I,
)
# What happens after the agreement ends is an exit obligation, not how long content is kept in use.
TERMINATION = re.compile(r"\b(?:terminat\w*|expir\w*|end of the (?:agreement|term|subscription|contract))\b", I)
# Data supplied by the customer flows to the provider; that is not the provider sharing it.
INBOUND = re.compile(r"\b(?:provided|submitted|uploaded|supplied)\b[^.;]{0,40}\bby (?:or at the direction of )?(?:the )?(?:customer|you|users?)\b", I)
NON_CONTENT = re.compile(r"\b(?:usage|telemetry|diagnostic|analytics|aggregated?|de-?identified|anonymi[sz]ed|account|billing)\s+(?:data|information)\b", I)
CONTENT = re.compile(r"\b(?:content|prompts?|inputs?|outputs?|documents?|files?|conversations?|messages?|code|customer data|your data)\b", I)
SUBJECT_START = re.compile(r"^(?:we|our|your|you|customer|customers)\b", I)
SALE_OPT_OUT = re.compile(r"\bright to opt[- ]?out of (?:the )?sale\b|\bdo not sell or share\b", I)
TITLE_LIKE = re.compile(r"^[^a-z]*(?:[A-Z][\w’'&-]*\s*[(),:/-]*\s*)+[.]?$")
HUMAN_ACTION = re.compile(r"\b(review\w*|access\w*|read|reads|view\w*|look at|inspect\w*|label\w*|annotat\w*|examin\w*|see|monitor\w*|"
                          r"listen\w*|transcrib\w*)\b", I)

# --- Value cues ------------------------------------------------------------
OPT_OUT = re.compile(r"opt[- ]?out|unless you (?:disable|turn off|object|withdraw|change)|you (?:may|can) (?:disable|turn off|object)|by default", I)
OPT_IN = re.compile(
    r"\bopt[- ]?in\b|\b(?:only|solely)\b[^.;]{0,40}\b(?:if|when|with|after|where)\b[^.;]{0,40}\b(?:consent|permission|agree|opt|enable|choose|authori[sz])"
    r"|with your (?:prior |express |explicit |written )?(?:consent|permission|authori[sz]ation)|explicit(?:ly)? (?:consent|agree|opt)"
    r"|without (?:your |the customer's |customer's |their )?(?:prior |express |explicit |written )?(?:consent|permission|authori[sz]ation|instruction|agreement)",
    I,
)
EXCEPTION = re.compile(r"\b(unless|except|other than|only|solely|limited to|exclusively|strictly)\b", I)
ABUSE_PURPOSE = re.compile(r"\b(abuse|safety|security|fraud|legal|law|lawful|investigat\w*|violat\w*|misuse|harm\w*|at your request|support request|troubleshoot\w*|you ask|you request|comply)\b", I)
IMPROVE_PURPOSE = re.compile(r"\b(improv\w*|quality|train\w*|research|develop\w*|evaluat\w*|label\w*|annotat\w*|product\w*|benchmark\w*)\b", I)
SALE = re.compile(r"\b(sell|sells|sold|selling|rent|rents|rented|renting|moneti[sz]\w*)\b", I)
# Whoever receives it for their own purposes is not acting for the provider: "... for their own purposes".
OWN_PURPOSES = re.compile(r"\bfor (?:their|its) own (?:purposes|use|business(?: purposes)?|benefit)\b", I)
BROAD_PARTY = re.compile(
    r"\b(partners?|affiliat\w*|advertis\w*|data brokers?|marketers?|sponsors?|other (?:companies|organi[sz]ations|businesses)|corporate family|(?:group|parent|sister) compan(?:y|ies)|subsidiar(?:y|ies))\b"
    r"|\bthird[- ]part(?:y|ies)\b(?!\s+(?:service providers?|sub-?processors?|vendors?|processors?))",
    I,
)
NARROW_PARTY = re.compile(r"\b(service providers?|sub-?processors?|vendors?|processors?|(?:llm|ai|model|hosting|cloud|infrastructure) providers?)\b", I)
# Disclosure the law compels ("to comply with applicable laws", "in response to a subpoena") is not a sharing choice.
LEGAL_DISCLOSURE = re.compile(
    r"\b(?:comply with (?:applicable )?(?:laws?|legal|regulations?)|required by (?:applicable )?law|legal process\w*|law enforcement|"
    r"government(?:al)? (?:authorities|agencies)|court orders?|subpoenas?|lawful requests?)\b",
    I,
)
INDEFINITE = re.compile(r"\b(indefinite\w*|as long as|permanent\w*(?! (?:delet|eras|remov|destr)\w*)|forever|no fixed (?:period|term)|until you delete)\b", I)
BOUNDED = re.compile(r"\b(no longer than|not longer than|no more than|at most|maximum of|up to)\b", I)
ZERO_RETENTION = re.compile(
    r"\b(?:do|does|will|shall)? ?not (?:retain|store|keep|persist)|\bzero[- ]retention\b|\bimmediately (?:delet|discard|purg|eras)\w*"
    r"|\b(?:delet|discard|purg|eras)\w* (?:immediately|after processing|once processed|as soon as)",
    I,
)
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15, "twenty": 20, "thirty": 30, "forty-five": 45,
    "forty five": 45, "sixty": 60, "ninety": 90, "a hundred": 100, "a": 1, "an": 1,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
DURATION = re.compile(
    r"\b(\d{1,3}(?:,\d{3})+|\d{1,6}(?:\.\d+)?|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?"
    r"|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fourteen|fifteen|a hundred|a|an)"
    r"\s*(?:\((\d{1,6})\)\s*)?[- ]?(hour|day|week|month|mo|year|yr|decade)s?\b",
    I,
)
SMALL_NUMBER = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
                "eighteen": 18, "nineteen": 19, "a": 1, "an": 1}
NUMBER_WORD = r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)"
# "one hundred and twenty", "two thousand": rewritten to digits before durations are read.
COMPOUND = re.compile(
    rf"\b(a|an|one|two|three|four|five|six|seven|eight|nine|ten)\s+(hundred|thousand)"
    rf"(?:\s+(?:and\s+)?({NUMBER_WORD}(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?))?\b",
    I,
)
LARGE_WORD = re.compile(r"\b(?:hundred|thousand|million)s?\b", I)


def number_value(word):
    word = word.lower().replace("-", " ")
    if word.isdigit():
        return int(word)
    parts = word.split()
    if parts and parts[0] in TENS:
        return TENS[parts[0]] + (UNITS.get(parts[1], 0) if len(parts) > 1 else 0)
    return NUMBER_WORDS.get(word)
UNIT_DAYS = {"hour": 1 / 24, "day": 1, "week": 7, "month": 30, "mo": 30, "year": 365, "yr": 365, "decade": 3650}


def _small(word):
    word = word.lower().replace("-", " ")
    if word in SMALL_NUMBER:
        return SMALL_NUMBER[word]
    parts = word.split()
    if parts and parts[0] in TENS:
        return TENS[parts[0]] + (UNITS.get(parts[1], 0) if len(parts) > 1 else 0)
    return None


def _digits_for_compounds(text):
    """'one hundred and twenty days' -> '120 days'. Returns (text, unreadable) where unreadable means a
    hundred/thousand word was left that couldn't be turned into a number."""
    def replace(match):
        head, scale, tail = match.group(1), match.group(2).lower(), match.group(3)
        value = _small(head) * (100 if scale == "hundred" else 1000) + (_small(tail) or 0 if tail else 0)
        return str(value)
    rewritten = COMPOUND.sub(replace, text)
    return rewritten, bool(LARGE_WORD.search(rewritten))


PLAIN = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
# Sentences that describe or point elsewhere rather than commit to anything.
DEFINITION = re.compile(r"""^\W*["']?\s*[A-Z][\w\s/-]{1,50}["']?\s*(?:\([^)]{0,40}\)\s*)?(?:means|refers to|shall mean|includes)\b""")
POINTER = re.compile(
    r"^(?:please\s+)?(?:see|refer to|visit|click|read|review)\b|^(?:for (?:more )?(?:information|details)|to learn more|learn more|"
    r"you can learn|customers can learn|more information)\b",
    re.IGNORECASE,
)


def _joined_lines(text):
    """Rejoin sentences that HTML wrapping split across lines ("... without your prior" / "permission or instruction.")."""
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if pending:
                yield pending
                pending = ""
            continue
        if pending and not re.search(r"[.!?:;]$", pending) and line[:1].islower():
            pending = f"{pending} {line}"
            continue
        if pending:
            yield pending
        pending = line
    if pending:
        yield pending


# An unpunctuated line is a statement when it has a verb of its own; link titles start with "How", "What" ...
VERB = re.compile(r"\b(?:is|are|will|won't|do|does|don't|doesn't|aren't|isn't|may|can|cannot|shall|must|never)\b", I)
QUESTION_START = re.compile(r"^(?:how|what|why|when|where|which|who|can|does|do|is|are)\b", I)


FOOTNOTE_DEFINITION = re.compile(r"^(\*(?!\*)|†|‡|\[\d{1,2}\]|[¹²³⁴⁵⁶⁷⁸⁹])\s*(?=\S)")
FOOTNOTE_REFERENCE = r"(?<=[\w.)\]])(?:\.)?{marker}(?=[\s.,;]|$)"
LIST_ITEM = re.compile(r"^(?:[-*•●▪]\s+|\(?[a-z0-9]{1,2}[.)]\s+)?(.+)$", I)


def _footnoted(lines):
    # Attach each footnote ("*Except content from free accounts ...") to the sentence that refers to it.
    notes = {}
    for line in lines:
        match = FOOTNOTE_DEFINITION.match(line)
        if match and line.count("*") <= 1:
            notes[match.group(1)] = line[match.end():].strip().rstrip(".")
    if not notes:
        return lines
    joined = []
    for line in lines:
        if not FOOTNOTE_DEFINITION.match(line):
            for marker, note in notes.items():
                line = re.sub(FOOTNOTE_REFERENCE.format(marker=re.escape(marker)), lambda _, note=note: f" ({note}).", line)
        joined.append(line)
    return joined


def _table_rows(lines):
    # A Markdown table row is read with its column headers: "| Model training | Yes |" under
    # "| Purpose | Uses Customer Content |" becomes "Model training: Uses Customer Content."
    header = None
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if line.startswith("|") and line.endswith("|") else None
        if cells is None:
            header = None
            yield line
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells if cell):
            continue
        if header is None:
            header = cells
            yield line
            continue
        label = cells[0]
        for title, value in zip(header[1:], cells[1:]):
            answer = value.strip().lower().rstrip(".")
            if answer in {"yes", "y", "true", "allowed", "permitted", "✓", "✔", "x"}:
                yield f"{label}: {title}."
            elif answer in {"no", "n", "false", "never", "none", "not allowed", "✗", "✘", "-", ""}:
                yield f"{label}: not {title}."
            else:
                yield f"{label}: {title}: {value}."


def _with_list_items(lines):
    # A lead-in ("We may use Customer Content to:") is read again with each item that follows it.
    for index, line in enumerate(lines):
        yield line
        if not line.endswith(":") or len(line.split()) < 3:
            continue
        lead = line[:-1].rstrip()
        for item in lines[index + 1:index + 13]:
            if item.endswith(":") or len(item.split()) > 20:
                break
            body = LIST_ITEM.match(item).group(1).rstrip(".;,")
            yield f"{lead} {body[:1].lower()}{body[1:]}."


def sentences(text):
    """Split normalized policy text into sentences, keeping the exact source wording."""
    for line in _with_list_items(_footnoted(list(_table_rows(_joined_lines(text))))):
        for sentence in SENTENCE_SPLIT.split(line):
            sentence = sentence.strip()
            # Bullet markers ("- we use ...", "* ...", "• ...") are layout, not words.
            body = re.sub(r"^[-*\u2022\u25cf\u25aa]\s+", "", SECTION_NUMBER.sub("", sentence))
            # Questions ("Does X train on my data?") ask; they don't commit.
            if body.rstrip().endswith("?"):
                continue
            # A short line with its own subject is a statement, even without a full stop
            # ("We do not train our models on your data by default").
            plain_body = body.translate(PLAIN)
            statement = len(body.split()) >= 5 and (bool(SUBJECT_START.match(plain_body))
                                                    or (bool(VERB.search(plain_body)) and not QUESTION_START.match(plain_body)))
            # Headings ("Human review", "4.2 Use of customer content") make no claim.
            if len(body.split()) < 6 and not re.search(r"[.!?]$", body) and not statement:
                continue
            words = body.rstrip(".").split()
            # Title Case or ALL CAPS only marks a heading when there's no verb ("WE MAY USE YOUR CONTENT ..." is a claim).
            has_verb = bool(VERB.search(plain_body.lower()) or SUBJECT_START.match(plain_body.lower())
                            or re.search(r"\b(?:use|uses|used|share|shares|shared|sell|sells|retain|retains|keep|keeps|store|stores|train|trains)\b",
                                         plain_body.lower()))
            if len(words) < 10 and sum(word[:1].isupper() for word in words) >= 0.6 * len(words) and not has_verb:
                continue
            plain = body.translate(PLAIN)
            unprefixed = re.sub(r"^note:\s*", "", plain, flags=re.IGNORECASE)
            if DEFINITION.match(plain) or POINTER.match(unprefixed) or CUSTOMER_OBLIGATION.match(plain) or CHANGELOG.match(plain):
                continue
            # A lead-in ("... is as follows:") introduces text; the claim is in what follows.
            if re.search(r"\b(?:as follows|the following|below|include|includes):$", body.rstrip()):
                continue
            # A run of Title Case topics ("Policies and Procedures, Asset Management, ...") is a list, not a claim.
            if len(words) >= 8 and sum(word[:1].isupper() for word in words) >= 0.5 * len(words) and not has_verb:
                continue
            # Link titles and list labels ("How your data is used to improve model performance").
            if len(words) < 12 and not re.search(r"[.!?:;)]$", body) and not statement and not (has_verb and SUBJECT_START.match(plain_body)):
                continue
            yield sentence


def _clauses(sentence):
    return [part.strip() for part in CLAUSE_SPLIT.split(sentence) if part and part.strip()]


def _training(clause, sentence):
    if not DATA_NOUN.search(sentence) and not TRAINING_SETTING.search(sentence):
        return None
    negated = bool(NEGATION.search(clause))
    # "Google trained models", "globally trained ML models": "trained" describes a model, not training on this data.
    topic = re.sub(r"\b(?:pre-?|globally |google |already )?trained (?:\w+ )?(?:ml |ai )?models?\b", "", clause, flags=I)
    if not TRAINING_TOPIC.search(topic) and not CONTENT_FOR_TRAINING.search(clause) \
            and not (negated and SERVICE_IMPROVEMENT.search(clause)):
        return None
    if not negated and re.search(r"fine[- ]?tun", clause, I) and CUSTOMER_TUNING.search(clause):
        return None
    # Usage data, telemetry or de-identified data is not the customer's content.
    if NON_CONTENT.search(clause) and not CONTENT.search(clause.replace(NON_CONTENT.search(clause).group(0), "")):
        return None
    # "only if you have not opted out" is an opt-out, whatever else it says about permission.
    if NOT_OPTED_OUT.search(sentence):
        return "OPT_OUT"
    # Consent conditions often sit in a neighbouring clause ("..., but you can opt out").
    if OPT_IN.search(sentence):
        return "OPT_IN"
    # Negations that rule nothing out, or prohibitions with a condition that undoes them, can't be read with confidence.
    if HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    if negated and (UNDOING_CONDITION.search(clause) or LATER_ALLOWANCE.search(sentence)):
        return "AMBIGUOUS"
    # "When enabled, we will not train on your data": depends on a setting whose default isn't stated.
    if negated and re.search(r"^\W*(?:when|if|once) (?:it is |this is )?(?:enabled|turned on|toggled on|switched on)\b", clause, I):
        return "AMBIGUOUS"
    # "We do not train on your data by default": off unless the customer turns it on.
    if negated and re.search(r"\bby default\b", clause, I) and not re.search(r"opt[- ]?out", sentence, I):
        return "OPT_IN"
    if OPT_OUT.search(sentence):
        return "OPT_OUT"
    if negated:
        return "PROHIBITED"
    # "When Content Training is toggled on, we may use ...": depends on a setting whose default isn't stated.
    if re.search(r"\b(?:when|if|where|once)\b[^.;]{0,60}\b(?:toggled|turned|switched) on\b|\b(?:when|if|where|once)\b[^.;]{0,40}\bis enabled\b", sentence, I):
        return "AMBIGUOUS"
    if re.search(r"\b(use[sd]?|using|utili[sz]\w*|process\w*|leverag\w*|incorporat\w*|includ\w*|train\w*|analy[sz]\w*|appl\w*)\b", clause, I):
        return "PERMITTED"
    return "AMBIGUOUS"


# The customer may shorten retention ("Administrators can choose to delete recordings immediately after transcription"):
# an option to delete sooner, not how long the provider keeps content.
SHORTER_BY_CHOICE = re.compile(
    r"\b(?:you|customers?|users?|admins?|administrators?|owners?)\b[^.;]{0,20}\b(?:can|may|are able to)\s+(?:choose|elect|opt|enable|"
    r"configure|request|ask)\b[^.;]{0,40}\b(?:delet\w*|eras\w*|discard\w*|purg\w*|zero[- ]retention|immediately|earlier|sooner|shorter)\b",
    I,
)


def _retention(clause, sentence):
    if not (RETENTION_VERB.search(clause) and RETENTION_TIME.search(clause) and DATA_NOUN.search(sentence)):
        return None
    if TERMINATION.search(sentence):
        return None
    # Remove only the customer's option; whatever else the clause says about how long content is kept still counts
    # ("Backups are retained indefinitely, although you can request deletion sooner" is INDEFINITE).
    clause = SHORTER_BY_CHOICE.sub(" ", clause)
    if not (RETENTION_VERB.search(clause) and RETENTION_TIME.search(clause)):
        return None
    # "aren't stored in the 30-day logs": the period describes the logs, and the content isn't in them.
    if NEGATION.search(clause) and re.search(r"\b\d{1,4}-day\b", clause) and not re.search(r"\bfor\b[^.;]{0,20}\b\d{1,4}", clause):
        return None
    if HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    clause, unreadable = _digits_for_compounds(clause)
    days = []
    for amount, digits, unit in DURATION.findall(clause):
        # "thirty (30) days": trust the digits when both are written.
        if digits:
            value = float(digits)
        elif re.fullmatch(r"[\d,.]+", amount):
            value = float(amount.replace(",", ""))
        else:
            value = number_value(amount)
        if value is not None:
            days.append(math.ceil(value * UNIT_DAYS[unit.lower()]))
    if unreadable and not days:
        return "AMBIGUOUS"
    # Counted from account closure, the period lasts as long as the account does.
    if ACCOUNT_ANCHOR.search(clause):
        return "INDEFINITE"
    if INDEFINITE.search(clause) and not (days and BOUNDED.search(clause)):
        return "INDEFINITE"
    # "30 days, or longer where required": no real upper bound.
    if days and OPEN_EXTENSION.search(clause):
        return "AMBIGUOUS"
    # A number followed by a unit the reader doesn't know ("3 fortnights", "30 business days") can't be read.
    if not days and re.search(r"\b\d[\d,.]*\s+(?:[a-z]+\s+)?[a-z]+\b", clause, I) and re.search(r"\bfor\b|\bwithin\b|\bafter\b", clause, I):
        return "AMBIGUOUS"
    # "At least 30 days" is a minimum with no upper bound.
    if days and re.search(r"\b(?:at least|a minimum of|minimum of|not less than|no less than)\b", clause, I):
        return "AMBIGUOUS"
    if days:
        return str(max(days))
    if ZERO_RETENTION.search(clause):
        return "0"
    return "AMBIGUOUS"


def _sharing(clause, sentence):
    # Only spans that can't name a recipient are removed; everything else in the clause is read as before.
    clause = _without_non_recipients(clause)
    acts = (SHARING_VERB.search(clause) and SHARING_ACT.search(clause)) or PARTY_ACT.search(clause)
    if not (acts and SHARING_PARTY.search(clause) and DATA_NOUN.search(sentence)) or INBOUND.search(clause):
        return None
    exception = EXCEPTION.search(clause)
    if LEGAL_DISCLOSURE.search(clause) or (SALE_OPT_OUT.search(clause) and not exception):
        return "NEUTRAL"
    negated = bool(NEGATION.search(clause))
    if negated and HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    if SALE.search(clause):
        if not negated:
            return "SALE"
        # "We do not sell your data" rules out a sale but says nothing else about sharing, unless it goes on to share.
        if not exception and not re.search(r"\b(?:shar\w*|disclos\w*|provid\w*|transfer\w*)\b", clause, I):
            return "NEUTRAL"
    if negated:
        if exception:
            # Whoever is named after "except" is who it is shared with; a broad party there wins.
            tail = clause[exception.end():]
            if BROAD_PARTY.search(tail):
                return "PARTNERS"
            if NARROW_PARTY.search(tail) or NARROW_PARTY.search(clause):
                return "SERVICE_PROVIDERS_ONLY"
        return "NONE"
    if OWN_PURPOSES.search(clause):
        return "PARTNERS"
    broad = [match.group(0) for match in BROAD_PARTY.finditer(clause)]
    # "A sub-processor is a third party engaged by us": the third party is the service provider.
    if broad and NARROW_PARTY.search(clause) and all(re.fullmatch(r"third[- ]part(?:y|ies)", item, I) for item in broad):
        return "SERVICE_PROVIDERS_ONLY"
    if broad:
        return "PARTNERS"
    if NARROW_PARTY.search(clause):
        return "SERVICE_PROVIDERS_ONLY"
    return "AMBIGUOUS"


CUSTOMER_SIDE = re.compile(r"\b(customer|customers|your|you|user|users|client|administrators?|owners?|their)\b[\w\s,'-]{0,30}$", I)


def _provider_human(clause):
    """A provider-side human (our staff), not the customer's own people."""
    for match in HUMAN_ACTOR.finditer(clause):
        if not CUSTOMER_SIDE.search(clause[:match.start()][-40:]):
            return True
    return False


POLICY_NAME = re.compile(r"\b(?:prohibited|acceptable|restricted)\s+(?:use|content|uses)(?:\s+polic(?:y|ies))?\b", I)


# "Every such access is approved by a second employee": how access already described is controlled. Not when it
# adds a purpose of its own ("every such access may include reviewing content to improve our models").
SUCH_ACCESS = re.compile(r"\b(?:every|each|any|all) such (?:access|instance|review|request)\b", I)


def _human_review(clause, _sentence):
    clause = POLICY_NAME.sub("the use policy", clause)
    if SUCH_ACCESS.search(clause) and not IMPROVE_PURPOSE.search(clause):
        return None
    if not (_provider_human(clause) and HUMAN_ACTION.search(clause)) or ACCESS_CONTROL.search(clause):
        return None
    if re.search(r"\bwhere human review is appropriate\b|\bhuman oversight\b", clause, I):
        return None
    # The object must be what customers send: "your content", "customer data", prompts, files.
    # Generic "information" or "data" alone also covers policies and security standards.
    if not re.search(r"\b(content|documents?|files?|inputs?|outputs?|prompts?|conversations?|submissions?|materials?|messages?|tickets?|code"
                     r"|recordings?|audio|transcripts?)\b"
                     r"|\b(?:customer|your|user|users'?|submitted|personal)\s+(?:\w+\s+)?(?:data|information)\b", clause, I):
        return None
    negated = bool(NEGATION.search(clause))
    exception = EXCEPTION.search(clause)
    if negated and HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    if negated:
        if exception:
            # The purposes after "except" are the ones people read content for; improvement among them means PERMITTED.
            tail = clause[exception.end():]
            if IMPROVE_PURPOSE.search(tail) or re.search(r"\bQA\b|quality assurance", tail):
                return "PERMITTED"
            if ABUSE_PURPOSE.search(tail):
                return "ABUSE_ONLY"
            if IMPROVE_PURPOSE.search(clause):
                return "PERMITTED"
            if ABUSE_PURPOSE.search(clause):
                return "ABUSE_ONLY"
        return "NONE"
    if IMPROVE_PURPOSE.search(clause):
        return "PERMITTED"
    if ABUSE_PURPOSE.search(clause):
        return "ABUSE_ONLY"
    return "PERMITTED"


# --- Extended topics -------------------------------------------------------
# Each reader below follows the same contract as the four above: a value only when the sentence says it,
# "AMBIGUOUS" when it is clearly about the topic but can't be read with confidence, None when it isn't about it.

# Residency. Acronyms are matched case-sensitively ("US" is a country, "us" is a pronoun).
REGION_PATTERNS = (
    ("EU", r"(?i:european union|european economic area)|\bEU\b|\bEEA\b|\bE\.U\.|\bEU/EEA\b"
           r"|(?i:\b(?:germany|france|ireland|the netherlands|netherlands|belgium|spain|italy|sweden|finland|denmark|austria|"
           r"poland|portugal|luxembourg)\b)"),
    ("UK", r"(?i:united kingdom|great britain)|\bUK\b|\bU\.K\.|(?i:\bengland\b)"),
    ("CH", r"(?i:\bswitzerland\b)"),
    ("EUROPE", r"(?i:\beurope\b)(?!\s*(?:an\b))"),
    ("US", r"(?i:united states(?: of america)?)|\bU\.S\.(?:A\.)?|\bUSA\b|\bUS\b"),
    ("CA", r"(?i:\bcanada\b)"),
    ("AU", r"(?i:\baustralia\b)"),
    ("IN", r"(?i:\bindia\b)"),
    ("JP", r"(?i:\bjapan\b)"),
    ("SG", r"(?i:\bsingapore\b)"),
    ("BR", r"(?i:\bbrazil\b)"),
    ("KR", r"(?i:\b(?:south )?korea\b)"),
)
REGION_RES = tuple((code, re.compile(pattern)) for code, pattern in REGION_PATTERNS)
# Data being somewhere: a passive ("is stored in"), an actor storing it ("we host"), or data staying or leaving.
RESIDENCY_ACT = re.compile(
    r"\b(?:is|are|be|been|being|was|were)\s+(?:\w+\s+){0,3}?(?:stored|hosted|processed|located|kept|held|housed|transferred|"
    r"maintained|replicated|backed up|moved|sent|transmitted)\b"
    r"|\b(?:we|they|it)\s+(?:\w+\s+){0,3}?(?:store|host|process|keep|house|transfer|maintain|replicate|move|transmit)\b"
    r"|\b(?:stores|hosts|processes|keeps|houses|transfers|maintains|replicates)\b(?=[^.;]{0,40}\b(?:in|within|to|outside)\b)"
    r"|\b(?:resides?|remains?|stays?|leaves?|leave)\b(?=[^.;]{0,60}\b(?:in|within|inside|outside|the|your|that|this)\b)",
    I,
)
# A company's seat, address or governing law is not where data is kept.
RESIDENCY_EXCLUDED = re.compile(r"\b(?:registered|incorporated|headquartered|governed by|courts? of|laws? of|by post|write to|"
                                r"office|offices|mailing address)\b", I)
UNBOUNDED_REGION = re.compile(
    r"\b(?:other|any|various|multiple|several|different)\s+(?:countries|country|jurisdictions?|locations?|regions?)\b"
    r"|\b(?:countries|jurisdictions|locations|regions) other than\b"
    r"|\b(?:outside|beyond) (?:of )?(?:your|the|its|their) (?:own )?(?:country|jurisdiction|region|home country)\b"
    r"|\baround the world\b|\bworldwide\b|\bglobally\b|\banywhere\b|\binternational(?:ly)?\b|\bacross borders\b|\bcross-border\b"
    r"|\bwherever\b",
    I,
)
SELECTED_REGION = re.compile(
    r"\b(?:selected|chosen|nominated|designated|preferred)\s+(?:hosting |data |processing |storage )?(?:region|location|country|data cent(?:re|er))\b"
    r"|\b(?:region|location|country|data cent(?:re|er))s?\s+(?:that\s+|which\s+)?(?:you|the customer|customers|your (?:organi[sz]ation|administrator|admin))\s+"
    r"(?:\w+\s+)?(?:select|selects|selected|choose|chooses|chose|chosen|pick|picks|specif\w+|nominat\w+|configur\w+)\b"
    r"|\b(?:you|customers?|the customer|administrators?|admins?)\s+(?:\w+\s+){0,2}?(?:choose|select|pick|decide)\s+(?:a |the |your |which |where\b)"
    r"|\b(?:region|location|country)\s+(?:that\s+)?(?:is\s+|was\s+|you\s+)?(?:chosen|selected|picked)\b",
    I,
)
ANAPHORIC_REGION = re.compile(r"\b(?:that|this|the same|its|their)\s+(?:hosting |data |processing )?(?:region|location|country)\b|\bthere\b", I)
REGION_QUALIFIER = re.compile(
    r"\b(?:primarily|mainly|mostly|generally|typically|usually|predominantly|principally|normally|for the most part|"
    r"among others|may also|might also|could also|where possible|whenever possible)\b",
    I,
)
# "in locations such as the US" leaves the list open; "including by the subprocessors listed above" doesn't add places.
OPEN_LIST = re.compile(r"\b(?:such as|for example|e\.g\.|including|among them)\b", I)
# An exception the customer controls: "except where a customer asks for a linguist located elsewhere".
CUSTOMER_REQUESTED = re.compile(r"\b(?:a |the )?(?:customer|you|your (?:administrator|admin|organi[sz]ation))\s+(?:\w+\s+)?"
                                r"(?:asks?|requests?|instructs?|chooses?|selects?|directs?|authori[sz]es?)\b|\bat (?:your|the customer's) "
                                r"(?:request|direction|instruction)\b", I)
CONFINED = re.compile(r"\b(?:outside|out of|leave|leaves|beyond|away from)\b", I)


def _regions(text):
    return {code for code, pattern in REGION_RES if pattern.search(text)}


def _selected_context(recent):
    return any(SELECTED_REGION.search(previous) for previous in recent[-2:])


def _residency(clause, sentence, recent=()):
    if not (RESIDENCY_ACT.search(clause) and DATA_NOUN.search(sentence)) or RESIDENCY_EXCLUDED.search(clause):
        return None
    if NON_CONTENT.search(clause) and not CONTENT.search(clause.replace(NON_CONTENT.search(clause).group(0), "")) \
            and not re.search(r"\bdata cent(?:re|er)s?\b", clause, I):
        return None
    # "countries other than yours" names places; "other than" after anything else is an exception.
    exception = re.search(r"\b(?:except|unless|save for)\b|(?<!countries )(?<!country )(?<!jurisdictions )(?<!locations )(?<!regions )"
                          r"\bother than\b", clause, I)
    body, tail = (clause[:exception.start()], clause[exception.end():]) if exception else (clause, "")
    regions = _regions(body)
    selected = bool(SELECTED_REGION.search(body)) or bool(ANAPHORIC_REGION.search(body) and _selected_context(recent))
    unbounded = bool(UNBOUNDED_REGION.search(body))
    if not (regions or selected or unbounded or ANAPHORIC_REGION.search(body)):
        return None   # Storage without a place ("stored securely") says nothing about residency.
    if HEDGED_NEGATION.search(clause) or REGION_QUALIFIER.search(clause):
        return "AMBIGUOUS"
    listed = OPEN_LIST.search(clause)
    if listed and (_regions(clause[listed.end():]) or UNBOUNDED_REGION.search(clause[listed.end():])):
        return "AMBIGUOUS"
    negated = bool(NEGATION.search(body))
    if negated:
        # "never leaves the EU", "not transferred outside the selected region": confined to what is named.
        if not CONFINED.search(body):
            return None   # "We do not store data in the US" rules a place out but doesn't say where it is.
        if unbounded and not (regions or selected):
            return "AMBIGUOUS"   # "never leaves your country": which country isn't named.
        found = set(regions) | ({"CUSTOMER_SELECTED"} if selected else set())
    else:
        if selected:
            found = {"CUSTOMER_SELECTED"}   # The regions listed alongside are the options, not where data goes.
        elif unbounded:
            found = {"GLOBAL"}
        elif regions:
            found = set(regions)
        else:
            return "AMBIGUOUS"   # "in that region" with nothing before it saying which.
    if exception:
        # "... except to subprocessors that operate within that region" keeps the limit; anything else undoes it.
        if re.search(r"\bwithin (?:that|the same|the selected|the chosen|this|your) (?:region|location|country)\b", tail, I):
            pass
        elif CUSTOMER_REQUESTED.search(tail):
            found.add("CUSTOMER_SELECTED")   # leaves the named places only where the customer asks it to
        elif UNBOUNDED_REGION.search(tail):
            found = {"GLOBAL"}
        elif _regions(tail):
            found |= _regions(tail)
        else:
            return "AMBIGUOUS"
    return "GLOBAL" if "GLOBAL" in found else ",".join(sorted(found))


# Secondary use: what the provider does with customer content beyond providing the service. Training is its own topic.
USE_VERB = re.compile(r"(?<!own )(?<!the )(?<!fair )(?<!acceptable )\b(?:use[sd]?|using|process(?:es|ed)?|analy[sz](?:e|es|ed|ing)|"
                      r"min(?:e|es|ed|ing)|exploit\w*|leverag\w*|moneti[sz]\w*|repurpos\w*)\b", I)
OTHER_SUBJECT = re.compile(r"\b(?:them|they|subprocessors?|sub-processors?|service providers?|vendors?|partners?|affiliates?|"
                           r"advertisers?|third[- ]part(?:y|ies))\b", I)
ADVERTISING_PURPOSE = re.compile(r"\b(?:advertis\w*|ads|marketing|market (?:products|our|to)|profil\w*|targeted|personali[sz]ed (?:ads|offers)|"
                                 r"promot\w*|sell\w* to)\b", I)
IMPROVEMENT_PURPOSE = re.compile(r"\b(?:improv\w*|develop\w*|research\w*|analytics|statistic\w*|benchmark\w*|new (?:products|features|services)|"
                                 r"insights?|enhanc\w*|evaluat\w*|innovat\w*)\b", I)
SERVICE_PURPOSE = re.compile(r"\b(?:provid\w*|deliver\w*|perform\w*|operat\w*|run(?:ning)? (?:the|our|your)|maintain\w*|support\w*|"
                             r"the work|your instructions|on your behalf|as instructed|services? (?:you|ordered|requested)|"
                             r"functions? (?:a user|you|users?) requests?|respond\w* to (?:you|your))\b", I)
AGGREGATE = re.compile(r"\b(?:aggregat\w*|de-?identified|anonymi[sz]\w*|pseudonymi[sz]\w*|statistical)\b", I)
CONSENT = re.compile(r"\b(?:with|without) (?:your |the customer's |customer's |their )?(?:prior |express |explicit |written )?"
                     r"(?:consent|permission|authori[sz]ation|agreement)\b|\bopt[- ]?in\b"
                     r"|\b(?:explicit(?:ly)?|expressly|first) (?:consents?|agrees?|opts? in)\b|\bagrees? (?:in writing )?to (?:such|this|that) use\b", I)
# "only to provide", "solely for", "for the sole purpose of"; not "only in the region you select" or "only through a bastion".
EXCLUSIVE = re.compile(r"\b(?:only|solely|exclusively|strictly)\s+(?:to|for|in order to|as needed to|as necessary to)\b|\bsole purpose\b", I)
ANY_OTHER_PURPOSE = re.compile(r"\b(?:any|no|other|unrelated|additional|secondary)\s+(?:other\s+)?(?:purposes?|reasons?|uses?)\b"
                               r"|\bpurposes? (?:unrelated|other than)\b", I)


# "solely to build your indexes, answer your queries ...", "only to produce the minutes you ask for": every purpose
# named is work done for the customer. Vague or open purposes ("our business purposes", "as described",
# "including") are not.
VAGUE_PURPOSE = re.compile(r"\b(?:business|commercial|legitimate|internal|other|related|lawful)\s+(?:purposes?|interests?|uses?)\b"
                           r"|\bas (?:described|set out|permitted|explained)\b|\bincluding\b|\bsuch as\b|\bamong\b|\betc\b", I)
FOR_THE_CUSTOMER = re.compile(r"\byour\b|\byou (?:\w+ )?(?:request|ask|configure|choose|select|enable|send|upload|submit)\w*\b"
                              r"|\bfor you\b|\bthe (?:customer|user)s?\b", I)


def _for_the_customer(purpose):
    return bool(FOR_THE_CUSTOMER.search(purpose)) and not VAGUE_PURPOSE.search(purpose)


def _secondary_use(clause, sentence, _recent=()):
    use = USE_VERB.search(clause)
    if not use or not CONTENT.search(clause):
        return None
    if OTHER_SUBJECT.search(clause[:use.start()]):
        return None   # What subprocessors or partners may do is read as sharing, not as the provider's own use.
    if TRAINING_TOPIC.search(clause) or TRAINING_SETTING.search(clause):
        return None   # Training is read by its own topic.
    if NON_CONTENT.search(clause) and not CONTENT.search(clause.replace(NON_CONTENT.search(clause).group(0), "")):
        return None
    purpose = clause[use.end():]
    negated = bool(NEGATION.search(clause))
    if negated and HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    if negated:
        exception = re.search(r"\b(?:except|unless|other than|apart from|beyond)\b", clause, I)
        if exception:
            tail = clause[exception.end():]
            if CONSENT.search(tail):
                return "WITH_CONSENT"
            if ADVERTISING_PURPOSE.search(tail):
                return "ADVERTISING"
            if IMPROVEMENT_PURPOSE.search(tail):
                return "AGGREGATED" if AGGREGATE.search(tail) else "PERMITTED"
            if SERVICE_PURPOSE.search(tail):
                return "NONE"
            return "AMBIGUOUS"
        if CONSENT.search(clause):
            return "WITH_CONSENT"   # "We won't use it for anything else without your consent."
        if ANY_OTHER_PURPOSE.search(purpose):
            return "NONE"
        return None   # "We do not use your content for advertising" rules one use out and says nothing about the rest.
    if CONSENT.search(clause):
        return "WITH_CONSENT"
    if EXCLUSIVE.search(purpose) or (EXCLUSIVE.search(clause) and re.search(r"\b(?:only|solely|exclusively)\b", clause[:use.start()], I)):
        if ADVERTISING_PURPOSE.search(purpose):
            return "ADVERTISING"
        if IMPROVEMENT_PURPOSE.search(purpose):
            return "AGGREGATED" if AGGREGATE.search(purpose) else "PERMITTED"
        if VAGUE_PURPOSE.search(purpose):
            return "AMBIGUOUS"   # "solely to run your account, including other related purposes": the list is open
        if SERVICE_PURPOSE.search(purpose) or _for_the_customer(purpose):
            return "NONE"
        return "AMBIGUOUS"
    if ADVERTISING_PURPOSE.search(purpose):
        return "ADVERTISING"
    if IMPROVEMENT_PURPOSE.search(purpose):
        return "AGGREGATED" if AGGREGATE.search(clause) else "PERMITTED"
    return None   # Using content to provide the service, without "only", is not a commitment either way.


# Deletion on request: whether the customer can have content deleted, and whether the provider confirms it.
DELETE_VERB = re.compile(r"\b(?:delet\w*|eras(?:e|es|ed|ing|ure)|remov(?:e|es|ed|ing|al)|purg\w*|destroy\w*|destruction|wip(?:e|es|ed|ing))\b", I)
DELETE_TRIGGER = re.compile(
    r"\b(?:on|upon|at) (?:your |the customer's |customer's |our |written |a |any )?(?:written )?(?:request|instruction)s?\b"
    r"|\brequests? (?:to|for|that)\b|\b(?:deletion|erasure|removal) requests?\b|\bask(?:s|ed)? (?:us|you) to\b|\binstruct\w*\b"
    r"|\bterminat\w*\b|\bclos(?:e|es|ing|ure)\b|\bcancel\w*\b|\bat any time\b|\bwhen you (?:delete|remove|close)\b"
    r"|\b(?:you|customers?|users?|admins?|administrators?|owners?)(?: \w+)? (?:can|may|are able to|is able to)\b",
    I,
)
DELETION_CONFIRMED = re.compile(r"\bcertif\w*|\bconfirm\w* (?:\w+ ){0,3}?(?:completion|deletion|erasure|removal|destruction|in writing|"
                                r"when|once|that|it)\b|\bwritten confirmation\b|\bproof of (?:deletion|erasure|destruction)\b"
                                r"|\battest\w* (?:to )?(?:the )?(?:deletion|erasure|destruction)\b", I)
DELETION_REFUSED = re.compile(r"\b(?:not|never|cannot|can't|unable to|no way to|no obligation to)\b(?:\s+\w+){0,3}?\s+"
                              r"(?:delet|eras|remov|purg|destroy)\w*", I)
LEGAL_HOLD = re.compile(r"\b(?:law|legal|legally|regulat\w*|comply|compliance|court|statutory|tax)\b", I)


def _deletion(clause, sentence, recent=()):
    deletes = DELETE_VERB.search(clause)
    # "... and we will confirm when it is done" right after a sentence about deleting content.
    context = (deletes and DATA_NOUN.search(sentence)) or any(
        DELETE_VERB.search(previous) and DATA_NOUN.search(previous) for previous in recent[-3:])
    if DELETION_CONFIRMED.search(clause) and context and not NEGATION.search(clause):
        return "VERIFIED"
    if not deletes or not DATA_NOUN.search(sentence):
        return None
    if NON_CONTENT.search(clause) and not CONTENT.search(clause.replace(NON_CONTENT.search(clause).group(0), "")):
        return None
    if HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    if DELETION_REFUSED.search(clause):
        return "NOT_COMMITTED"
    if not DELETE_TRIGGER.search(clause):
        return None   # Deletion at the end of a retention period is read as retention.
    exception = re.search(r"\b(?:except|unless|other than|save)\b", clause, I)
    if exception and not LEGAL_HOLD.search(clause[exception.end():]):
        return "AMBIGUOUS"
    return "UNVERIFIED"


# Opt-out scope: whether turning off a use of content applies to the whole account or one person, chat or device.
OPT_OUT_CUE = re.compile(r"\bopt(?:s|ed|ing)?[- ]?out\b|\bturn(?:s|ed|ing)? (?:it |this |that )?off\b|\bswitch(?:es|ed|ing)? (?:it |this )?off\b"
                         r"|\bdisabl\w*|\bobject(?:s|ed|ing)? to\b|\bwithdraw\w* (?:your )?consent\b", I)
OPT_OUT_SUBJECT = re.compile(r"\bmodel (?:improvement|training)\b|\bimprov\w* (?:our |the )?(?:ai |models?|algorithms?)"
                             r"|\buse of (?:your |customer )?(?:content|data|conversations|prompts|inputs)\b"
                             r"|\b(?:content|data|conversations|prompts|inputs) (?:being |to be )?(?:used|use)\b|\bdata (?:sharing|use)\b"
                             r"|\bhuman review\b|\bsecondary use\b", I)
OPT_OUT_ACCOUNT = re.compile(
    r"\b(?:for|across|throughout|on behalf of)\s+(?:your |the |an |their |all )?(?:entire |whole |all of (?:your |the )?)?"
    r"(?:organi[sz]ation|workspace|tenant|company|account|team|enterprise|domain)\b"
    r"|\b(?:organi[sz]ation|workspace|account|tenant|org|company)[- ](?:wide|level)\b|\ball (?:users|members|seats|employees)\b"
    r"|\b(?:admins?|administrators?|owners?)\b[^.;]{0,30}\b(?:can|may|are able to)\b",
    I,
)
OPT_OUT_PER_USER = re.compile(
    r"\beach (?:user|member|individual|person|conversation|chat|device|browser|session)\b|\bindividual(?:ly| users?| basis| conversations?)\b"
    r"|\bper[- ](?:user|conversation|chat|device|browser|session)\b|\bon a per\b|\bfor (?:that|this|a single|one) (?:conversation|chat|user|device)\b",
    I,
)
NO_OPT_OUT = re.compile(r"\b(?:cannot|can't|can not|unable to|not (?:possible|able) to|no (?:way|option|ability|means) to)\s+(?:\w+\s+)?opt[- ]?out\b"
                        r"|\bopt[- ]?out (?:is |option is )?not (?:available|possible|offered|supported)\b|\bno opt[- ]?out\b", I)


def _opt_out(clause, sentence, _recent=()):
    def about_content(text):
        return bool(OPT_OUT_SUBJECT.search(text) or TRAINING_TOPIC.search(text) or TRAINING_SETTING.search(text))
    if not (OPT_OUT_CUE.search(clause) and about_content(sentence)):
        return None
    if re.search(r"\b(?:analytics|telemetry|marketing|newsletters?|cookies?|notifications?|promotional)\b", clause, I) \
            and not about_content(clause):
        return None
    if NO_OPT_OUT.search(clause):
        return "NONE"
    if HEDGED_NEGATION.search(clause):
        return "AMBIGUOUS"
    if OPT_OUT_ACCOUNT.search(clause):
        return "ACCOUNT"
    if OPT_OUT_PER_USER.search(clause):
        return "PER_USER"
    return "AMBIGUOUS"   # An opt-out whose reach isn't stated: per account, per person or per chat?


READERS = {"training": _training, "retention": _retention, "sharing": _sharing, "human_review": _human_review}
# Extended readers also see the sentences just before, for "that region" and "we will confirm when it is done".
EXTENDED_READERS = {"residency": _residency, "secondary_use": _secondary_use, "deletion": _deletion, "opt_out": _opt_out}


def _unreadable_script(line):
    """A line that is mostly letters outside the Latin script (Hindi, Chinese, Arabic ...)."""
    letters = [c for c in line if c.isalpha()]
    foreign = [c for c in letters if not ("LATIN" in unicodedata.name(c, "") or ord(c) < 0x250)]
    return len(foreign) >= 10 and len(foreign) >= 0.5 * len(letters)


def extract_claims(text):
    """Return every claim found in the policy, each quoting its source sentence."""
    claims = []
    # Wording in a script the reader can't read is never assumed harmless: it makes every topic unclear.
    for line in text.splitlines():
        line = line.strip()
        if line and _unreadable_script(line):
            claims.extend(Claim(dimension, None, line, "AMBIGUOUS") for dimension in ALL_DIMENSIONS)
    recent = []
    for sentence in sentences(text):
        found = {}
        plain_sentence = sentence.translate(PLAIN)
        for clause in _clauses(plain_sentence):
            readings = [(dimension, read(clause, plain_sentence)) for dimension, read in READERS.items()]
            readings += [(dimension, read(clause, plain_sentence, recent)) for dimension, read in EXTENDED_READERS.items()]
            for dimension, value in readings:
                if value is None or value == "NEUTRAL":
                    continue
                previous = found.get(dimension)
                if previous is None or previous == "AMBIGUOUS":
                    found[dimension] = value
                elif value != "AMBIGUOUS":
                    found[dimension] = combine(dimension, previous, value)
        for dimension, value in found.items():
            if value == "AMBIGUOUS":
                claims.append(Claim(dimension, None, sentence, "AMBIGUOUS"))
            else:
                claims.append(Claim(dimension, value, sentence, "RESOLVED"))
        recent = (recent + [plain_sentence])[-3:]
    return claims


def rank(dimension, value):
    if dimension == "retention":
        return float("inf") if value == "INDEFINITE" else float(value)
    return SEVERITY[dimension][value]


def worse(dimension, left, right):
    return rank(dimension, left) > rank(dimension, right)


def combine(dimension, left, right):
    """The reading of two statements on one topic taken together."""
    if left is None:
        return right
    if right is None:
        return left
    if dimension == "residency":
        # Every place named is a place the data may be; "anywhere" covers them all.
        places = set(left.split(",")) | set(right.split(","))
        return "GLOBAL" if "GLOBAL" in places else ",".join(sorted(places))
    if dimension in PRECEDENCE:
        order = PRECEDENCE[dimension]
        return left if order.index(left) <= order.index(right) else right
    return right if worse(dimension, right, left) else left


def _contributes(dimension, claim_value, value):
    if dimension == "residency":
        return value != "GLOBAL" or "GLOBAL" in claim_value.split(",")
    return claim_value == value


def summarize(claims):
    """Reduce claims to one state per dimension: the worst case, or for commitments, what they add up to."""
    states = {}
    for dimension in ALL_DIMENSIONS:
        resolved = [claim for claim in claims if claim.dimension == dimension and claim.status == "RESOLVED"]
        ambiguous = tuple(claim.quote for claim in claims if claim.dimension == dimension and claim.status == "AMBIGUOUS")
        value = None
        for claim in resolved:
            value = combine(dimension, value, claim.value)
        quotes = tuple(dict.fromkeys(claim.quote for claim in resolved if _contributes(dimension, claim.value, value)))
        ambiguous = tuple(dict.fromkeys(ambiguous))
        status = "AMBIGUOUS" if ambiguous else "RESOLVED" if resolved else "MISSING"
        states[dimension] = DimensionState(dimension, status, value, quotes, ambiguous)
    return states


def enforced(confidential):
    """Extended topics the rule's confidential requirements name. Only these are enforced or part of the meaning."""
    return tuple(name for name in EXTENDED_DIMENSIONS if (confidential or {}).get(name) is not None)


def claims_digest(states, include=()):
    """Fingerprint of what the policy means, independent of its wording.

    Covers the four original topics, plus the extended topics in `include` (those the current rule enforces).
    Without extended requirements the fingerprint is exactly what it was before they existed."""
    # Which sentences are unclear is part of the meaning: an approval of one unclear sentence must not cover another.
    # States without unclear wording keep exactly the fingerprint they had before.
    canonical = {name: [state.status, state.value] + ([sorted(state.ambiguous)] if state.ambiguous else [])
                 for name, state in sorted(states.items()) if name in DIMENSIONS or name in include}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


def digest_variants(states):
    """The fingerprint of these states under every choice of enforced extended topics (16 at most).

    A reviewer's withdrawal sticks to a meaning even when the rule's extended requirements changed since."""
    variants = set()
    for mask in range(1 << len(EXTENDED_DIMENSIONS)):
        include = tuple(name for index, name in enumerate(EXTENDED_DIMENSIONS) if mask >> index & 1)
        variants.add(claims_digest(states, include))
    return variants


def satisfies(dimension, value, requirement):
    """Whether one resolved reading meets the rule's requirement for its topic."""
    if dimension == "retention":
        return rank(dimension, value) <= float(requirement)
    if dimension == "residency":
        return set(value.split(",")) <= set(requirement)
    return value in requirement


EXTENDED_TEXT = {
    "secondary_use": {"NONE": "used only to provide the service", "WITH_CONSENT": "other uses only with consent",
                      "AGGREGATED": "only aggregated or de-identified data used for other purposes",
                      "PERMITTED": "may be used for other purposes, such as product improvement",
                      "ADVERTISING": "may be used for advertising or marketing"},
    "deletion": {"VERIFIED": "deleted on request, with confirmation", "UNVERIFIED": "deleted on request, without confirmation",
                 "NOT_COMMITTED": "no commitment to delete"},
    "opt_out": {"ACCOUNT": "opt-out covers the whole account", "PER_USER": "opt-out per user, chat or device",
                "NONE": "no opt-out offered"},
}


def describe(dimension, value):
    if value is None:
        return "not stated"
    if dimension == "retention":
        return "kept indefinitely" if value == "INDEFINITE" else "not retained" if value == "0" else f"up to {value} days"
    if dimension == "residency":
        if value == "GLOBAL":
            return "may be stored or processed in any country"
        places = [REGIONS.get(code, code) for code in value.split(",")]
        return "stored and processed only in " + (" or ".join(places) if len(places) <= 2 else ", ".join(places[:-1]) + " or " + places[-1])
    if dimension in EXTENDED_TEXT:
        return EXTENDED_TEXT[dimension].get(value, value)
    return {
        "PROHIBITED": "never used for training", "OPT_IN": "only with opt-in consent", "OPT_OUT": "used unless you opt out",
        "PERMITTED": "may be used for training", "NONE": "not shared" if dimension == "sharing" else "no human access",
        "SERVICE_PROVIDERS_ONLY": "service providers only", "PARTNERS": "shared with partners or third parties",
        "SALE": "may be sold", "ABUSE_ONLY": "only for abuse or safety review", "PERMITTED_REVIEW": "humans may review",
    }.get(value, "humans may review content" if dimension == "human_review" and value == "PERMITTED" else value)


def as_dict(state):
    return asdict(state)
