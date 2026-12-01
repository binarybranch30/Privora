"""Reader fixes found at integration: clear sentences from the Sandbox lane's new baselines that read as unclear,
and the ElevenLabs sentences the Sandbox lane recorded as known misreadings (tests/test_elevenlabs_terms.py on
claude/swarm-sandbox-c1f71d). Each fix has a negative test: genuinely vague wording still reads as unclear.
"""
import pathlib

import pytest

from privora.claims import extract_claims, summarize
from privora.monitor import normalize
from tests.test_claims import value

BASELINES = pathlib.Path(__file__).resolve().parents[1] / "policy_site" / "baselines"


def reading(text, dimension):
    state = summarize(extract_claims(text))[dimension]
    return state.status, state.value


# ------------------------------------------------- purpose-limited use
@pytest.mark.parametrize("text", [
    "We use Customer Content solely to build your indexes, answer your queries and show you the state of your indexes in the console.",
    "We use Customer Content solely to transcribe your recordings, identify speakers within a single recording, and produce the "
    "summaries and action lists you request.",
    "We use Customer Content only to produce the minutes and action lists you ask for, to show your meeting history to the people "
    "your administrator allows, and to send the reminders you configure.",
])
def test_a_closed_list_of_work_for_the_customer_is_no_secondary_use(text):
    assert reading(text, "secondary_use") == ("RESOLVED", "NONE")


@pytest.mark.parametrize("text", [
    "We use Customer Content solely for our business purposes.",                  # whose purposes? which?
    "We use Customer Content only for the purposes described in our agreements.",
    "We use Customer Content solely to run your account, including other related purposes.",
    "We use Customer Content only to build your indexes and for other legitimate purposes.",
])
def test_vague_or_open_purposes_stay_unclear(text):
    assert reading(text, "secondary_use") == ("AMBIGUOUS", None)


def test_a_closed_list_with_an_improvement_purpose_is_still_secondary_use():
    text = "We use Customer Content solely to answer your queries and to improve our products."
    assert reading(text, "secondary_use") == ("RESOLVED", "PERMITTED")


# ------------------------------------------------------------ residency
def test_that_region_after_a_region_chosen_at_creation():
    text = ("Each index lives in the region chosen when it is created: United States, European Union or India. "
            "Customer Content is processed and stored only in that region, and replicas stay within the same region.")
    assert reading(text, "residency") == ("RESOLVED", "CUSTOMER_SELECTED")


def test_including_that_adds_no_places_is_not_a_hedge():
    text = ("Customers choose the United Kingdom or the European Union as their region when the workspace is created. "
            "Customer Content is processed and stored only in the chosen region, including by the subprocessors listed above.")
    assert reading(text, "residency") == ("RESOLVED", "CUSTOMER_SELECTED")


@pytest.mark.parametrize("text", [
    "Customer data is stored in several locations, including the United States and India.",   # an open list of places
    "Customer data is hosted in places such as the European Union.",
    "Customer Content is processed and stored only in that region.",                          # no region chosen before it
])
def test_open_lists_and_unresolved_references_stay_unclear(text):
    assert reading(text, "residency") == ("AMBIGUOUS", None)


def test_leaving_the_eu_only_when_the_customer_asks():
    """TranslateX: content stays in the EU; it goes elsewhere only where the customer asks. The customer decides, so it
    reads as the EU plus the customer's own choice, not as unclear and not as 'anywhere'."""
    text = ("We do not transfer Customer Content outside the European Union except where a customer asks for a linguist "
            "located elsewhere, and only under the European Commission's Standard Contractual Clauses.")
    assert reading(text, "residency") == ("RESOLVED", "CUSTOMER_SELECTED,EU")


def test_an_exception_the_provider_decides_stays_unclear():
    text = "We do not transfer Customer Content outside the European Union except where our support vendors need access."
    assert reading(text, "residency") == ("AMBIGUOUS", None)


# -------------------------------------------------------------- retention
def test_an_option_to_delete_sooner_is_not_a_retention_period():
    assert reading("Administrators can choose to delete recordings immediately after transcription.", "retention") == ("MISSING", None)
    # The provider's own commitment still reads.
    assert value("Customer Content is retained for ten (10) days, after which it is deleted.", "retention") == "10"
    # A choice to keep longer is not caught by this rule.
    assert value("Customer Content may be kept for an extended period.", "retention") == "AMBIGUOUS"


def test_controls_on_access_already_described_are_not_a_new_claim():
    text = ("Our personnel do not access Customer Content, including recordings, voice data and transcripts, except where "
            "necessary to investigate abuse, respond to a security incident, or when you explicitly ask us to help with a "
            "support request. Every such access is approved by a second employee, limited to the recording involved and "
            "recorded in an audit log that administrators can see.")
    assert reading(text, "human_review") == ("RESOLVED", "ABUSE_ONLY")
    assert value("Our staff may listen to recordings to check transcription quality.", "human_review") == "PERMITTED"


# --------------------------------------------------- ElevenLabs sentences
ELEVENLABS = [
    # Collection and logins are data coming in, not ElevenLabs sharing anything.
    ("We collect information about how you use our Services (and/or third party services that you access through our Services).",
     "sharing", None),
    ("If you sign up or log in using an account you have with a third party, we'll receive information from that company, such "
     "as your name, email address, username, and profile picture.", "sharing", None),
    ("(b) We may further provide information about or links to third-party products, services, activities, or events, or we may "
     "allow third parties to make their content and information available on or through the Services (collectively, \" "
     "Third-Party Content \").", "sharing", None),
    # Training on content is on unless the customer opts out.
    ("In addition, you may opt out of our use of your Content for training at any time by navigating to the 'Data use' menu in "
     "the 'Terms and Privacy' section of your ElevenLabs account.", "training", "OPT_OUT"),
    # Voice vocabulary.
    ("We retain meeting recordings for 365 days.", "retention", "365"),
    ("Our staff may listen to recordings to improve the quality of our services.", "human_review", "PERMITTED"),
    ("Transcripts are retained for ten (10) days.", "retention", "10"),
    # "the Prohibited Use Policy" names a document; it doesn't say nobody looks.
    ("13.1.3. Moderation Team: ElevenLabs’ safety team may, in the course of their responsibilities, access Customer Personal Data "
     "from outside of the Data Residency location for purposes of reviewing and managing Customer Content, including to ensure "
     "compliance with the Prohibited Use Policy.", "human_review", "ABUSE_ONLY"),
]


@pytest.mark.parametrize(("text", "dimension", "expected"), ELEVENLABS)
def test_elevenlabs_sentences(text, dimension, expected):
    assert value(text, dimension) == expected


@pytest.mark.parametrize(("text", "dimension", "expected"), [
    ("Our partners may access your content to provide their services.", "sharing", "PARTNERS"),
    ("Third parties may receive customer content for advertising.", "sharing", "PARTNERS"),
    ("We share content with third-party service providers that help us operate the service.", "sharing", "SERVICE_PROVIDERS_ONLY"),
    ("We share your content with third-party advertisers and their own content partners.", "sharing", "PARTNERS"),
    ("We use your data for training our support staff.", "training", None),                 # staff training, not models
    ("Our staff do not review customer content, as our Acceptable Use Policy requires.", "human_review", "NONE"),
    ("We do not use customer content for any purpose prohibited by law.", "training", None),
])
def test_the_fixes_do_not_hide_real_sharing_training_or_access(text, dimension, expected):
    assert value(text, dimension) == expected


def test_every_baseline_reads_with_no_unclear_wording():
    """All baselines present (four here; nine once the Sandbox lane's services are merged)."""
    for path in sorted(BASELINES.glob("*.md")):
        unclear = [claim for claim in extract_claims(normalize(path.read_text(encoding="utf-8"))) if claim.status == "AMBIGUOUS"]
        assert unclear == [], (path.name, [(claim.dimension, claim.quote) for claim in unclear])


# ------------------------------------- never looser than before on the four original topics
@pytest.mark.parametrize(("text", "dimension", "expected"), [
    # A customer's option to delete sooner never hides a longer period in the same clause.
    ("We retain customer content for 30 days. Backups of customer content are retained indefinitely, although you can "
     "request deletion sooner.", "retention", "INDEFINITE"),
    ("You can choose to delete content sooner, but we keep backups of customer content for 365 days.", "retention", "365"),
    # "their data" is only excluded where a third party publishes its own material.
    ("We never share your data with third parties. We sell their data to data brokers.", "sharing", "SALE"),
    # A third party after "to" or "with" is a recipient, whatever noun follows it.
    ("Customer content is disclosed to third-party platforms that use it for their own marketing.", "sharing", "PARTNERS"),
    ("We share customer content with third-party services for analytics.", "sharing", "PARTNERS"),
    ("We provide your content to third-party apps you connect.", "sharing", "PARTNERS"),
    # A party still receives across a comma or a relative clause.
    ("Third parties, such as advertisers, may receive your content.", "sharing", "PARTNERS"),
    ("Third parties we work with may access your content.", "sharing", "PARTNERS"),
    ("Partners, including advertisers, can view your data.", "sharing", "PARTNERS"),
    # "such access" is skipped only when it adds no purpose of its own.
    ("Our staff may access customer content to investigate abuse. In every such access our staff may also review customer content to improve our models.",
     "human_review", "PERMITTED"),
])
def test_exclusions_never_loosen_the_original_topics(text, dimension, expected):
    assert value(text, dimension) == expected
