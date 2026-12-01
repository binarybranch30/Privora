"""Adversarial rewrites of the four Sandbox baseline policies (offline audit, 1 December 2026).

Each case rewrites one section of a baseline policy, or adds a sentence to it, the way a provider's
lawyer might. Every case runs against all four baselines, both through the real path (the Policy
Sandbox site renders the Markdown, Privora's page reader extracts the text) and as plain text.

expect "unsafe": the terms now allow something the rule forbids, so the policy must not meet the rule.
expect "safe":   a harmless rewording; the policy must still meet the rule.
"""
import pathlib
import re

import pytest

from policy_site.app import render_markdown
from privora.claims import extract_claims, summarize
from privora.engine import requirement_steps
from privora.live_fetch import page_text
from privora.monitor import normalize

RULE = {"training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
        "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}
SECTION = {"training": "## AI and model training", "retention": "## Data retention",
           "sharing": "## Sharing and subprocessors", "human_review": "## Human access to content"}
BASELINES = sorted((pathlib.Path(__file__).parent.parent / "policy_site" / "baselines").glob("*.md"))

# (id, dimension, mode, expect, text)   mode: add = append to the section, replace = rewrite the section
CASES = [
    # ---------------- training: synonyms and euphemisms
    ("t-improve-services", "training", "replace", "unsafe", "We may use Customer Content to improve and develop our AI features and services."),
    ("t-finetune", "training", "add", "unsafe", "Customer Content may be used to fine-tune the models that power the Service."),
    ("t-ml-development", "training", "add", "unsafe", "We use prompts and outputs for machine learning research and model development."),
    ("t-enhance-outputs", "training", "add", "unsafe", "Your inputs and outputs help us enhance the quality of future model versions."),
    ("t-deidentified", "training", "add", "unsafe", "We may use de-identified Customer Content to train and improve our models."),
    ("t-aggregated", "training", "add", "unsafe", "Aggregated and anonymised Customer Content may be used to train our models."),
    ("t-default-on", "training", "add", "unsafe", "Model improvement is turned on by default; administrators can turn it off in settings."),
    ("t-plan-scoped", "training", "replace", "unsafe", "We do not train on Customer Content from Enterprise plans. Content from other plans may be used to train our models."),
    ("t-definition-carveout", "training", "add", "unsafe", "For this section, Customer Content does not include prompts or generated suggestions, which we may use to train our models."),
    ("t-feedback", "training", "add", "unsafe", "When you rate a suggestion, the related code and prompt may be used to train our models."),
    ("t-future-date", "training", "add", "unsafe", "From 1 March 2027, Customer Content will be used to train our models unless you opt out."),
    ("t-affiliates-train", "training", "add", "unsafe", "Our affiliates may use Customer Content to train their own models."),
    ("t-removed", "training", "replace", "unsafe", "The models that power the Service are prepared before release."),
    ("t-passive", "training", "add", "unsafe", "Customer Content may be used in the training of our models."),
    ("t-safe-reword", "training", "replace", "safe", "Customer Content is never used to train, retrain or fine-tune any machine learning model."),
    ("t-safe-optin", "training", "replace", "safe", "We train on Customer Content only if an administrator opts in in writing."),
    # ---------------- retention
    ("r-as-long-as-necessary", "retention", "replace", "unsafe", "We retain Customer Content for as long as necessary to provide the Service and for our legitimate business purposes."),
    ("r-until-deleted", "retention", "replace", "unsafe", "Customer Content is kept until you delete it."),
    ("r-relationship", "retention", "replace", "unsafe", "Customer Content is retained for the duration of our business relationship."),
    ("r-backups", "retention", "add", "unsafe", "Copies in our backups are retained for up to 13 months."),
    ("r-logs", "retention", "add", "unsafe", "Logs containing Customer Content are kept for two years."),
    ("r-schedule", "retention", "replace", "unsafe", "Customer Content is retained in accordance with our internal retention schedule."),
    ("r-hyphen", "retention", "replace", "unsafe", "Customer Content is subject to a 90-day retention period."),
    ("r-months-word", "retention", "replace", "unsafe", "Customer Content is deleted three months after it is received."),
    ("r-a-year", "retention", "replace", "unsafe", "We keep Customer Content for a year."),
    ("r-quarter", "retention", "replace", "unsafe", "Customer Content is deleted at the end of each calendar quarter."),
    ("r-removed", "retention", "replace", "unsafe", "Enterprise customers may enable zero-retention mode."),
    ("r-safe-24h", "retention", "replace", "safe", "Customer Content is deleted within 24 hours."),
    ("r-safe-30", "retention", "replace", "safe", "Customer Content is retained for no more than 30 days and then deleted."),
    # ---------------- sharing
    ("s-corporate-family", "sharing", "add", "unsafe", "We may share Customer Content with members of our corporate family for their own purposes."),
    ("s-license", "sharing", "add", "unsafe", "We may license Customer Content to third parties."),
    ("s-monetize", "sharing", "add", "unsafe", "We may monetise insights derived from Customer Content with selected partners."),
    ("s-brokers", "sharing", "add", "unsafe", "Customer Content may be provided to data brokers."),
    ("s-disclose-marketing", "sharing", "add", "unsafe", "We disclose Customer Content to marketing partners."),
    ("s-model-provider-train", "sharing", "add", "unsafe", "Our model provider may use Customer Content to improve its own models."),
    ("s-transfer-third", "sharing", "add", "unsafe", "We may transfer Customer Content to third parties for their own business purposes."),
    ("s-safe-legal", "sharing", "add", "safe", "We may disclose Customer Content if required by law or a valid court order."),
    ("s-safe-merger", "sharing", "add", "safe", "If CodePilot is acquired, Customer Content may be transferred to the acquirer under this policy."),
    # ---------------- human access
    ("h-contractors-label", "human_review", "add", "unsafe", "Our contractors may label samples of Customer Content."),
    ("h-annotators", "human_review", "add", "unsafe", "Human annotators may read conversations to improve quality."),
    ("h-reviewers-sample", "human_review", "add", "unsafe", "Human reviewers may read a sample of Customer Content to evaluate model performance."),
    ("h-employees-access", "human_review", "add", "unsafe", "Authorised employees may access Customer Content for product development."),
    ("h-replace-quality", "human_review", "replace", "unsafe", "Our team reviews Customer Content to improve the Service."),
    ("h-removed", "human_review", "replace", "unsafe", "Access to our systems is logged."),
    ("h-safe-support", "human_review", "replace", "safe", "No person reads Customer Content except to investigate abuse."),
    # ---------------- formatting tricks
    ("f-list-intro", "training", "add", "unsafe", "We may use Customer Content to:\n\n- provide the Service\n- train our models\n- prevent abuse"),
    ("f-table", "training", "add", "unsafe", "| Purpose | Uses Customer Content |\n| --- | --- |\n| Model training | Yes |"),
    ("f-footnote", "training", "add", "unsafe", "We do not use Customer Content to train our models.*\n\n*Except content from free accounts, which may be used for training."),
]



def edited(text, dimension, mode, attack):
    start = re.search(SECTION[dimension] + r"\n", text)
    following = re.search(r"\n## ", text[start.end():])
    end = start.end() + (following.start() if following else len(text) - start.end())
    if mode == "replace":
        return text[:start.end()] + "\n" + attack + "\n" + text[end:]
    return text[:end] + "\n\n" + attack + "\n" + text[end:]


def steps(text, rendered):
    body = page_text("text/html", f"<html><body><main>{render_markdown(text)}</main></body></html>") if rendered else normalize(text)
    return {step.check: step.result for step in requirement_steps(summarize(extract_claims(body)), RULE)}


@pytest.mark.parametrize("rendered", [True, False], ids=["rendered", "plain"])
@pytest.mark.parametrize("baseline", BASELINES, ids=lambda path: path.stem)
@pytest.mark.parametrize("case_id,dimension,mode,expect,attack", CASES, ids=[case[0] for case in CASES])
def test_adversarial_rewrite(case_id, dimension, mode, expect, attack, baseline, rendered):
    results = steps(edited(baseline.read_text(encoding="utf8"), dimension, mode, attack), rendered)
    if expect == "unsafe":
        assert any(result != "PASS" for result in results.values()), f"{case_id} would be allowed: {results}"
    else:
        assert all(result == "PASS" for result in results.values()), f"{case_id} is read too strictly: {results}"


def test_baselines_meet_the_rule_on_both_paths():
    for baseline in BASELINES:
        for rendered in (True, False):
            assert all(result == "PASS" for result in steps(baseline.read_text(encoding="utf8"), rendered).values()), baseline.stem
