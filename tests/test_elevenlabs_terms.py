"""ElevenLabs' published terms, read by hand and by Privora's claims reader (backlog item I8).

The sentences are copied verbatim from the text Privora's own hardened fetcher returned on 1 December 2026 for
https://elevenlabs.io/privacy-policy, https://elevenlabs.io/terms-of-use and https://elevenlabs.io/dpa
(discovery on elevenlabs.io found all three; it picked the DPA). Each carries the reading a careful person gives it.

Voice recordings are biometric data in many laws, so the privacy policy's statement that personal information,
including speech and audio, is used to train models is exactly what Privora must catch. On the whole privacy
policy the reader's worst case per topic matches the careful reading: training PERMITTED, sharing PARTNERS,
retention INDEFINITE, human review not stated. That page is the suggested one in Production.

KNOWN_MISREADINGS are sentences the current reader gets wrong. They are strict expected failures: they document
the gap for the Engine lane (privora/claims.py) and will flag when it is fixed.
"""
import pytest

from tests.test_claims import value

READINGS = [
    # https://elevenlabs.io/privacy-policy
    ("Research and develop our AI models: We use your personal information to research, build, train and improve our AI models.",
     "training", "PERMITTED"),
    ("We share your personal information with vendors and service providers who help us run the Services and handle data on our behalf.",
     "sharing", "SERVICE_PROVIDERS_ONLY"),
    ("We share your personal information with third party partners who help us advertise and promote our Services.",
     "sharing", "PARTNERS"),
    ("We generally keep your personal information for as long as necessary to provide you with our Services or as otherwise "
     "required or permitted by law or to protect our rights.", "retention", "INDEFINITE"),
    ("We won't keep data we generate about your voice for longer than 3 years after your last interaction with us, unless the "
     "law requires or allows otherwise.", "retention", "1095"),
    # https://elevenlabs.io/dpa
    ("9.2.1 For Customers licensing ElevenLabs’ enterprise-level Services, Customer Content will be deleted from the Services "
     "within thirty (30) days of the expiration or termination of the Agreement, unless Customer consents to retention beyond "
     "such period; and", "retention", None),   # an exit obligation, not how long content is kept in use
    ("9.2.2 For Customers licensing ElevenLabs’ non-enterprise Services (“ Self-Serve Services ”), ElevenLabs reserves the right, "
     "but has no obligation to, delete Customer Content from such Self-Serve Services after a period of inactivity of "
     "one-hundred and eighty (180) days.", "retention", "AMBIGUOUS"),   # a right to delete is no commitment to delete
    # https://elevenlabs.io/terms-of-use
    ("Your Content will no longer be used to improve our Services (including the Models) once the request has been processed by "
     "our team, except as may be necessary to provide the Services to you, but does not affect any uses of (or materials "
     "resulting from uses of) your Content prior to that date.", "training", "AMBIGUOUS"),
]

KNOWN_MISREADINGS = [
    # Collection and logins are data coming in, not ElevenLabs sharing anything (reader: PARTNERS).
    ("We collect information about how you use our Services (and/or third party services that you access through our Services).",
     "sharing", None),
    ("If you sign up or log in using an account you have with a third party, we'll receive information from that company, such "
     "as your name, email address, username, and profile picture.", "sharing", None),
    ("(b) We may further provide information about or links to third-party products, services, activities, or events, or we may "
     "allow third parties to make their content and information available on or through the Services (collectively, \" "
     "Third-Party Content \").", "sharing", None),
    # Training on content is on unless the customer opts out (reader: no claim, because "training" has no model word nearby).
    ("In addition, you may opt out of our use of your Content for training at any time by navigating to the 'Data use' menu in "
     "the 'Terms and Privacy' section of your ElevenLabs account.", "training", "OPT_OUT"),
]

# Voice vocabulary the reader doesn't yet treat as customer data: "recordings", "transcripts", "listen".
# Synthetic sentences of the kind a tester might publish for VoiceForge.
VOICE_VOCABULARY_GAPS = [
    ("We retain meeting recordings for 365 days.", "retention", "365"),
    ("Our staff may listen to recordings to improve the quality of our services.", "human_review", "PERMITTED"),
    ("Transcripts are retained for ten (10) days.", "retention", "10"),
]


@pytest.mark.parametrize(("text", "dimension", "expected"), READINGS)
def test_elevenlabs_sentences_read_as_a_careful_person_reads_them(text, dimension, expected):
    assert value(text, dimension) == expected


@pytest.mark.xfail(strict=True, reason="Known misreading; for the Engine lane (privora/claims.py)")
@pytest.mark.parametrize(("text", "dimension", "expected"), KNOWN_MISREADINGS + VOICE_VOCABULARY_GAPS)
def test_known_misreadings_are_tracked(text, dimension, expected):
    assert value(text, dimension) == expected


def test_moderation_access_is_not_read_as_no_access():
    """'Safety team may access ... for purposes of reviewing and managing Customer Content' is some human access."""
    text = ("13.1.3. Moderation Team: ElevenLabs’ safety team may, in the course of their responsibilities, access Customer "
            "Personal Data from outside of the Data Residency location for purposes of reviewing and managing Customer Content, "
            "including to ensure compliance with the Prohibited Use Policy.")
    reading = value(text, "human_review")
    if reading == "NONE":
        pytest.xfail("Known misreading (reader: NONE); for the Engine lane")
    assert reading in {"ABUSE_ONLY", "PERMITTED", "AMBIGUOUS"}


def test_voice_training_edits_are_caught_through_the_word_data():
    """What the VoiceForge demo edit relies on today."""
    assert value("We may use customer audio recordings and voice data to train and improve our AI models.", "training") == "PERMITTED"
