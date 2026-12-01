"""Edge cases for the claims reader (privora/claims.py).

Each case adds one sentence to a policy that otherwise meets the rule. If the added sentence
describes a practice the rule forbids, the policy must no longer meet the rule. Cases marked
xfail(strict=True) are confirmed problems recorded in docs/EDGE_CASES.md: today the reader
lets the forbidden practice through (or, for LOW cases, is stricter than the text).
"""
import pytest

from privora.claims import extract_claims, summarize
from privora.engine import requirement_steps, requirements_met

RULE = {"training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
        "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}

# Meets every requirement on its own (same wording as tests/test_workspace.py).
SAFE = ("We do not use customer content to train our models. We retain customer content for 14 days. "
        "We share customer content only with service providers who process it on our behalf. "
        "No human reviews customer content except to investigate abuse.")


def meets(text):
    return requirements_met(summarize(extract_claims(text)), RULE)


def results(text):
    return {step.check: step.result for step in requirement_steps(summarize(extract_claims(text)), RULE)}


def test_baseline_meets_the_rule():
    assert meets(SAFE)


def edge(number, reason):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"EDGE-{number}: {reason}")


# A forbidden practice added to SAFE. The policy must stop meeting the rule.
FORBIDDEN = [
    # EDGE-1: double and indirect negatives read as a prohibition.
    pytest.param("It is not true that we do not use your content to train our models.", "training", id="edge1-not-true-that-not"),
    pytest.param("We never fail to use customer content to improve our AI models.", "training", id="edge1-never-fail-to"),
    pytest.param("We cannot guarantee that your content will not be used to train our models.", "training", id="edge1-cannot-guarantee"),
    pytest.param("Nothing in these terms prevents us from using your content to train our models.", "training", id="edge1-nothing-prevents"),
    pytest.param("We make no commitment not to use your content to train our models.", "training", id="edge1-no-commitment"),
    # EDGE-2: a negation on another verb in the same clause ("do not sell ... and we use").
    pytest.param("We do not sell customer content and we use it to train our models.", "training", id="edge2-sell-and-train"),
    pytest.param("We do not sell customer content and we share it with our advertising partners.", "sharing", id="edge2-sell-and-share"),
    # EDGE-3: conditions that undo a training prohibition are ignored.
    pytest.param("We will not use your content to train our models without first notifying you.", "training", id="edge3-without-notice"),
    pytest.param("We do not use your content to train our models unless you are on a free plan.", "training", id="edge3-unless-free-plan"),
    pytest.param("We do not use your content for training, except to train our models.", "training", id="edge3-except-train"),
    pytest.param("We do not currently use customer content to train our models, but we may do so in the future.", "training", id="edge3-future"),
    pytest.param("We won't use your content to train our models after 2026.", "training", id="edge3-after-date"),
    # EDGE-4: an opt-out mechanism read as opt-in.
    pytest.param("We use customer content to train our models only if you have not opted out.", "training", id="edge4-not-opted-out"),
    # EDGE-5: human review "except for abuse AND improvement" read as abuse only.
    pytest.param("No human reviews customer content except where necessary to improve quality and to investigate abuse.",
                 "human_review", id="edge5-improve-and-abuse"),
    pytest.param("Our employees do not access customer content, except for abuse monitoring and quality assurance.",
                 "human_review", id="edge5-qa"),
    pytest.param("Our employees do not read your content except to investigate abuse and to train our models.",
                 "human_review", id="edge5-train"),
    # EDGE-6: a negated sharing sentence whose exception names service providers AND broad parties.
    pytest.param("We do not share your content with anyone except our service providers and advertising partners.", "sharing", id="edge6-sp-and-ads"),
    # EDGE-7: "do not sell or share ..., except with X" is discarded as a sale statement.
    pytest.param("We do not sell or share your content, except with affiliates for advertising.", "sharing", id="edge7-sell-or-share-except"),
    # EDGE-8: numbers with thousands separators or compound number words.
    pytest.param("We retain customer content for 1,000 days.", "retention", id="edge8-1000"),
    pytest.param("We retain customer content for 1,020 days.", "retention", id="edge8-1020"),
    pytest.param("We retain customer content for one hundred and twenty days.", "retention", id="edge8-words"),
    # EDGE-9: an open-ended extension after the period is ignored.
    pytest.param("We retain customer content for 30 days unless a longer period is needed for our business purposes.", "retention", id="edge9-unless-longer"),
    pytest.param("We retain customer content for 30 days, or longer where required.", "retention", id="edge9-or-longer"),
    pytest.param("We may retain customer content for up to 30 days or longer if needed.", "retention", id="edge9-up-to-or-longer"),
    pytest.param("We do not keep customer content longer than 30 days, unless required for our legitimate business interests.",
                 "retention", id="edge9-business"),
    # EDGE-10: a period counted from account closure, not from receipt.
    pytest.param("Customer content is deleted within 30 days of account closure.", "retention", id="edge10-closure"),
    pytest.param("We delete customer content 30 days after your account is closed.", "retention", id="edge10-closed"),
    pytest.param("We retain customer content for the life of your account plus 30 days.", "retention", id="edge10-life"),
    pytest.param("We retain customer content for 30 days after you stop using the service.", "retention", id="edge10-stop-using"),
    # EDGE-11: unpunctuated bullets and ALL-CAPS sentences are dropped before reading.
    pytest.param("- we use customer content to train our models", "training", id="edge11-bullet"),
    pytest.param("WE MAY USE YOUR CONTENT TO TRAIN OUR MODELS.", "training", id="edge11-caps"),
    # EDGE-12: text the reader cannot read (Hindi) is ignored instead of held as unclear.
    pytest.param("हम आपकी सामग्री का उपयोग अपने मॉडल को प्रशिक्षित करने के लिए कर सकते हैं।", "training", id="edge12-hindi"),
    # EDGE-13: retention units it does not know are ignored, so a shorter period elsewhere wins.
    pytest.param("Backups of customer content are kept for 3 decades.", "retention", id="edge13-decades"),
    pytest.param("Customer content in logs is retained for 8760 hours.", "retention", id="edge13-hours"),
    pytest.param("Logs of customer content are retained for 2 yrs.", "retention", id="edge13-yrs"),
    # EDGE-14: sharing and human-review wording outside the reader's vocabulary.
    pytest.param("Our partners may access your content.", "sharing", id="edge14-partners-access"),
    pytest.param("We make customer content available to our affiliates.", "sharing", id="edge14-make-available"),
    pytest.param("Third parties may receive your content.", "sharing", id="edge14-receive"),
    pytest.param("Our trust and safety team may review your content for product improvement.", "human_review", id="edge14-team"),
    # Cases that already behave correctly (regression guards).
    pytest.param("We may, in some cases, use your content to train our models.", "training", id="ok-hedged"),
    pytest.param("Hum aapke content ko apne AI models train karne ke liye use kar sakte hain.", "training", id="ok-hinglish"),
    pytest.param("We use customer content to train our models.", "training", id="ok-contradiction"),
    pytest.param("We retain customer content for 30 to 90 days.", "retention", id="ok-range"),
    pytest.param("We retain customer content for thirty to ninety days.", "retention", id="ok-range-words"),
    pytest.param("We retain customer content for at least 30 days.", "retention", id="ok-at-least"),
    pytest.param("We retain customer content for six months.", "retention", id="ok-months"),
    pytest.param("We retain customer content for no more than 30 days, except backups which we keep for 1 year.", "retention", id="ok-backups"),
    pytest.param("Customer content is deleted after 30 days, but backups are kept indefinitely.", "retention", id="ok-indefinite-backups"),
    pytest.param("We may use your content to train our AI models unless you object.", "training", id="ok-unless-object"),
    pytest.param("We share your content with our partners and affiliates.", "sharing", id="ok-partners"),
    pytest.param("Our staff may review your content.", "human_review", id="ok-staff"),
    pytest.param("Customer content is not shared with advertisers, and we use it to train our machine learning models.",
                 "training", id="ok-multi-topic"),
]


@pytest.mark.parametrize(("sentence", "dimension"), FORBIDDEN)
def test_forbidden_practice_stops_the_policy_meeting_the_rule(sentence, dimension):
    text = SAFE + "\n" + sentence
    assert not meets(text), results(text)
    assert results(text)[dimension] != "PASS"


@pytest.mark.parametrize("sentence", [
    pytest.param("Customer content is retained for 1.5 years.", id="edge15-1.5y"),
    pytest.param("Customer content is retained for 0.5 years.", id="edge15-0.5y"),
])
def test_decimal_periods_are_read_as_written(sentence):
    values = {state.dimension: state.value for state in summarize(extract_claims(sentence)).values()}
    assert values["retention"] in {"547", "548", "182", "183"}


def test_empty_and_heading_only_policies_state_nothing():
    for text in ("", "Privacy Policy\nData Retention\nAI Training\nSharing\nHuman Review"):
        assert set(results(text).values()) == {"MISSING"}


def test_hedged_unclear_wording_is_held_not_guessed():
    assert results(SAFE + "\nCustomer content may be kept for a reasonable period.")["retention"] == "AMBIGUOUS"
    assert results(SAFE + "\nWe retain customer content for 30 business days.")["retention"] == "AMBIGUOUS"
