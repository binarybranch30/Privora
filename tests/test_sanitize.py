"""Privacy Autopilot engine (privora/sanitize.py): detection, rules, decisions and transformations."""
import pytest

from privora.sanitize import DEFAULT_RULES, assess, detect, effective_rules

SUPPORT = ("Customer John Smith contacted support regarding account 482917. His email is john.smith@gmail.com and phone "
           "number is +91 9876543210. He reported that his payment failed.")
INTERNAL = ("Project Aurora is scheduled for launch on 18 December. The internal API key is sk_test_PRIVORA123456789. "
            "The project is owned by Sarah Johnson and has a confidential development budget.")
DEVELOPER = ("Please analyse this repository. The administrator password is Admin@12345 and the production API token is "
             "ghp_PRIVORAEXAMPLE123456789.")


def kinds(text, **options):
    return [(f["subcategory"], text[f["start"]:f["end"]]) for f in assess(text, **options).findings]


def span(result, subcategory):
    finding = next(f for f in result.findings if f["subcategory"] == subcategory)
    return f"{finding['start']}:{finding['end']}"


def test_customer_support_sample_keeps_its_meaning():
    result = assess(SUPPORT)
    assert kinds(SUPPORT) == [("person_name", "John Smith"), ("account_number", "482917"),
                              ("email", "john.smith@gmail.com"), ("phone", "+91 9876543210")]
    # The name is a guess from context, so a person reviews it before anything is sent.
    assert result.decision == "REVIEW"
    confirmed = assess(SUPPORT, reviewed={span(result, "person_name"): "confirm"})
    assert confirmed.decision == "SANITISE"
    assert confirmed.sanitised == ("Customer [PERSON_01] contacted support regarding account [ACCOUNT_ID_01]. His email is "
                                   "[EMAIL_01] and phone number is [PHONE_01]. He reported that his payment failed.")
    dismissed = assess(SUPPORT, reviewed={span(result, "person_name"): "dismiss"})
    assert dismissed.decision == "SANITISE" and "John Smith" in dismissed.sanitised and "[EMAIL_01]" in dismissed.sanitised


def test_credentials_are_blocked_and_never_shown():
    result = assess(DEVELOPER)
    assert result.decision == "BLOCK"
    assert {f["subcategory"] for f in result.findings} == {"password", "access_token"}
    assert "Admin@12345" not in result.sanitised and "ghp_" not in result.sanitised
    # Previews of credentials never reveal characters, not even the first one.
    assert all(set(f["preview"]) == {"•"} for f in result.findings)


def test_internal_document_sample():
    result = assess(INTERNAL)
    found = {f["subcategory"] for f in result.findings}
    assert {"internal_project", "api_key", "person_name", "confidential_label"} <= found
    assert result.decision == "BLOCK"          # the key is a credential
    key = next(f for f in result.findings if f["subcategory"] == "api_key")
    assert INTERNAL[key["start"]:key["end"]] == "sk_test_PRIVORA123456789"   # no trailing full stop


def test_same_value_gets_the_same_token_and_different_values_differ():
    text = "Mail a@x.io, then b@x.io, then A@X.IO again."
    result = assess(text)
    assert result.sanitised == "Mail [EMAIL_01], then [EMAIL_02], then [EMAIL_01] again."


def test_masking_is_never_used_for_secrets_or_infrastructure():
    text = "password: Hunter2pass and host db.prod.internal, mail jo@example.com"
    result = assess(text, rules={"credential": "mask", "infrastructure": "mask", "personal": "mask"})
    by_kind = {f["subcategory"]: f for f in result.findings}
    assert by_kind["password"]["action"] == "redact" and by_kind["internal_host"]["action"] == "redact"
    assert "j***@example.com" in result.sanitised and "Hunter2pass" not in result.sanitised


def test_destination_and_agent_change_the_rule():
    assert effective_rules(None, "crm", None)["personal"] == "allow"
    assert effective_rules(None, "external-ai", None)["confidential"] == "block"
    assert effective_rules(None, "github-mcp", None) == DEFAULT_RULES
    overrides = [{"agent": "riya", "category": "personal", "action": "redact"}, {"destination": "slack-mcp", "category": "financial", "action": "block"}]
    assert effective_rules(None, "github-mcp", "riya", overrides)["personal"] == "redact"
    assert effective_rules(None, "github-mcp", "ben", overrides)["personal"] == "tokenise"
    assert effective_rules(None, "slack-mcp", "ben", overrides)["financial"] == "block"
    # Bad input is ignored rather than trusted.
    assert effective_rules({"personal": "launch", "nope": "allow"}, None, None)["personal"] == "tokenise"


def test_crm_destination_lets_customer_details_through():
    result = assess(SUPPORT, destination="crm")
    assert "john.smith@gmail.com" in result.sanitised and "[ACCOUNT_ID_01]" in result.sanitised


def test_allow_says_it_is_not_proof():
    result = assess("Summarise the public release notes for version 2.1.")
    assert result.decision == "ALLOW" and "not proof" in result.reasons[0]


@pytest.mark.parametrize("text, expected", [
    ("card 4242 4242 4242 4242 on file", "card_number"),
    ("IBAN GB82WEST12345698765432 for payroll", "iban"),
    ("export AWS key AKIAABCDEFGHIJKLMNOP now", "api_key"),
    ("token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl ok", "access_token"),
    ("use xoxb-1234567890-abcdefghij for the bot", "access_token"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----", "private_key"),
    ("mongodb+srv://user:pw@cluster0.example.net/db", "connection_string"),
    ("ping 192.168.1.20 and 172.20.0.5", "private_ip"),
    ("PAN ABCDE1234F belongs to the account holder", "national_id"),
    ("call 9876543210 tomorrow", "phone"),
    ("this memo is strictly confidential", "confidential_label"),
])
def test_supported_patterns(text, expected):
    assert expected in {f["subcategory"] for f in assess(text).findings}


@pytest.mark.parametrize("text", [
    "Order 1234567890123 shipped.",            # 13 digits that fail the Luhn check are not a card
    "Version 10.0.4 released; build 172.15.3.2 is public.",   # not private ranges
    "The customer service team replied.",      # "service" is not a name
    "Our password policy requires 12 characters.",   # no value assigned
])
def test_things_that_are_not_sensitive(text):
    assert assess(text).findings == []


def test_overlapping_matches_keep_the_more_severe_one():
    # A connection string contains a host and a password; it is reported once, as the critical whole.
    text = "postgresql://admin:secretpw@db.prod.internal:5432/app"
    found = detect(text)
    assert [(f.subcategory, f.severity) for f in found] == [("connection_string", "critical")]


def test_custom_keywords_are_confidential():
    result = assess("Status of Bluebird and the Bluebirdy prototype", keywords=["Bluebird"])
    keyword = [f for f in result.findings if f["subcategory"] == "custom_keyword"]
    assert len(keyword) == 1 and result.decision == "REVIEW"   # whole word only; confidential defaults to review


def test_positions_line_up_with_the_sanitised_text():
    result = assess(SUPPORT, reviewed={span(assess(SUPPORT), "person_name"): "confirm"})
    for move in result.transformations:
        assert result.sanitised[move["new_start"]:move["new_end"]] == move["replacement"]


def test_review_cannot_unblock_a_policy():
    result = assess(DEVELOPER)
    password = span(result, "password")
    # Only low-confidence guesses can be reviewed; a blocked credential stays blocked.
    assert assess(DEVELOPER, reviewed={password: "dismiss"}).decision == "BLOCK"


def test_a_large_file_full_of_findings_stays_fast():
    # 200,000 characters with 10,000 findings: overlap resolution and positions must not be quadratic.
    import time
    line = "Customer Priya Rao, priya.rao@example.com, +91 9876543210, account 482917, password: Hunter2pass, host db.prod.internal\n"
    text = (line * 2000)[:200000]
    started = time.perf_counter()
    result = assess(text)
    assert time.perf_counter() - started < 3
    assert result.summary["findings"] > 9000
    for move in result.transformations[-50:]:
        assert result.sanitised[move["new_start"]:move["new_end"]] == move["replacement"]
