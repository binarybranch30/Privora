"""F2: residency, secondary use, deletion and opt-out scope (proposed, awaiting approval).

Each topic is read with the same contract as the original four: a value only from a quoted sentence, "unclear"
when it is about the topic but can't be read with confidence, and nothing otherwise. The topics are only enforced,
and only part of a version's meaning, when the current rule version sets a requirement for them, and a workspace
must switch them on (workspace.extended_dimensions) before such a rule is accepted.
"""
import pathlib

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from privora.claims import (DIMENSIONS, EXTENDED_DIMENSIONS, claims_digest, combine, describe, digest_variants,
                            extract_claims, summarize)
from privora.db import Change, Service, Version
from privora.engine import requirement_steps, requirements_met
from privora.models import PolicyClaim, RuleVersion
from privora.monitor import normalize
from privora.registry import ConfidentialRequirements, Registry
from tests.test_edge_policy_changes import signed_in
from tests.test_workspace import SAFE, drain, harness, registry_for, statuses  # noqa: F401 - harness is a fixture

CORE_RULE = {"training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30,
             "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}
BASELINES = pathlib.Path(__file__).resolve().parents[1] / "policy_site" / "baselines"


def reading(text, dimension):
    """(status, value) for one topic; the value is None when unclear or missing."""
    state = summarize(extract_claims(text))[dimension]
    return state.status, state.value


# --------------------------------------------------------------- residency
@pytest.mark.parametrize("text, value", [
    ("Customer data is stored and processed exclusively in data centers located in the European Union.", "EU"),
    ("Your content is hosted in the United States and may be replicated to Canada for disaster recovery.", "CA,US"),
    ("Customer Content never leaves the European Economic Area.", "EU"),
    ("We do not transfer customer data outside the EU or the UK.", "EU,UK"),
    ("Customer Content is processed and stored only in the region you select.", "CUSTOMER_SELECTED"),
    ("We may transfer your personal data to, and store it in, countries other than the country in which you reside.", "GLOBAL"),
    ("Your Personal Data may be processed in any country where we or our service providers operate.", "GLOBAL"),
])
def test_residency_reads_named_places(text, value):
    assert reading(text, "residency") == ("RESOLVED", value)


@pytest.mark.parametrize("text", [
    "Customer data is primarily stored in the United States.",          # "primarily": somewhere else too, unnamed
    "Customer data is stored in that region.",                          # which region? nothing before says
    "We cannot guarantee that your content will remain in the EU.",     # a hedge, not a commitment
    "Customer content is stored in the EU, except where our support vendors need access.",
])
def test_residency_unclear_wording_is_never_guessed(text):
    assert reading(text, "residency") == ("AMBIGUOUS", None)


@pytest.mark.parametrize("text", [
    "We do not store customer data in the United States.",              # rules a place out, names none
    "Acme Labs, Inc. is a company registered in Delaware, United States.",
    "Write to our privacy team at 1 Example Street, London, United Kingdom.",
    "We use servers to store your data securely.",
    "Let us know if you have questions about our services.",            # "us" the pronoun, not the US
])
def test_residency_ignores_sentences_that_dont_place_the_data(text):
    assert reading(text, "residency") == ("MISSING", None)


def test_that_region_refers_back_to_a_customer_choice():
    text = ("You choose where your help desk lives when you sign up: United States, European Union or Australia. "
            "Customer Content is hosted in that region, and our service providers process it there too.")
    status, value = reading(text, "residency")
    assert (status, value) == ("RESOLVED", "CUSTOMER_SELECTED")


def test_residency_is_every_place_named_and_anywhere_covers_them_all():
    text = "Customer data is stored in the European Union. Backups of customer data are kept in the United States."
    state = summarize(extract_claims(text))["residency"]
    assert state.value == "EU,US" and len(state.quotes) == 2
    worse = text + " Customer data may be transferred to other countries for support."
    state = summarize(extract_claims(worse))["residency"]
    assert state.value == "GLOBAL" and state.quotes == ("Customer data may be transferred to other countries for support.",)
    assert combine("residency", "EU", "GLOBAL") == "GLOBAL"


# ----------------------------------------------------------- secondary use
@pytest.mark.parametrize("text, value", [
    ("We process Customer Data solely to provide the Services to you.", "NONE"),
    ("We will not use your content for any other purpose.", "NONE"),
    ("We use Customer Content solely to provide the Service to you: to generate completions and answers.", "NONE"),
    ("We may use your content to improve and develop our products and services.", "PERMITTED"),
    ("We may use the content of your messages to personalize advertising.", "ADVERTISING"),
    ("We may use aggregated and de-identified content to analyze trends and improve our services.", "AGGREGATED"),
    ("We will only use your files for other purposes with your explicit consent.", "WITH_CONSENT"),
    ("OpenAI will not use Customer Content to develop or improve the Services, unless Customer explicitly agrees to such use.",
     "WITH_CONSENT"),
])
def test_secondary_use_readings(text, value):
    assert reading(text, "secondary_use") == ("RESOLVED", value)


@pytest.mark.parametrize("text", [
    "Except as described in this policy, we do not use your content for other purposes.",
    "We cannot guarantee that your content will not be used for other purposes.",
    "We do not use your content for other purposes, except as permitted by our partners.",
])
def test_secondary_use_unclear(text):
    assert reading(text, "secondary_use") == ("AMBIGUOUS", None)


@pytest.mark.parametrize("text", [
    "Telemetry data is used to improve performance.",                         # not the customer's content
    "We use your content to train our models.",                               # training is its own topic
    "We do not use your content for advertising.",                            # rules one use out, nothing else
    "Our subprocessors are required to use customer content only to provide the services.",   # their use, not ours
    "We do not share Customer Content with advertisers, affiliates or partners for their own use.",
    "Customer Content is processed and stored only in the region you select.",  # a place, not a purpose
])
def test_secondary_use_not_read_from_other_statements(text):
    assert reading(text, "secondary_use") == ("MISSING", None)


def test_secondary_use_worst_case_wins():
    text = ("We use Customer Content solely to provide the Service to you. "
            "We may use customer content to send you personalized marketing.")
    state = summarize(extract_claims(text))["secondary_use"]
    assert state.value == "ADVERTISING"
    assert state.quotes == ("We may use customer content to send you personalized marketing.",)


# --------------------------------------------------------------- deletion
@pytest.mark.parametrize("text, value", [
    ("Upon written request, we will delete Customer Data and certify the deletion in writing.", "VERIFIED"),
    ("You can ask us to erase your data. We will confirm in writing once your data has been erased.", "VERIFIED"),
    ("You can delete your conversations at any time from your account settings.", "UNVERIFIED"),
    ("Upon termination of the Agreement, we will delete Customer Content within 30 days.", "UNVERIFIED"),
    ("We will delete your content on request, except where the law requires us to keep it.", "UNVERIFIED"),
    ("Once submitted, content cannot be deleted from our systems.", "NOT_COMMITTED"),
])
def test_deletion_readings(text, value):
    assert reading(text, "deletion") == ("RESOLVED", value)


@pytest.mark.parametrize("text", [
    "We will delete your content on request, except where we decide to keep it.",
    "We cannot guarantee that deleted content is removed from every backup.",
])
def test_deletion_unclear(text):
    assert reading(text, "deletion") == ("AMBIGUOUS", None)


@pytest.mark.parametrize("text", [
    "Customer Content is deleted after 30 days.",               # end of a retention period: read as retention
    "If we confirm a security incident, we notify you within 48 hours.",   # "confirm" with nothing about deleting
    "Account information is removed when the organisation is closed.",     # not the customer's content
])
def test_deletion_not_read_from_other_statements(text):
    assert reading(text, "deletion") == ("MISSING", None)


def test_deletion_commitments_add_up_but_a_refusal_wins():
    console = "Administrators can delete Customer Content from the console at any time."
    confirmed = console + " If you would like help, write to us and we will confirm completion in writing."
    assert reading(console, "deletion") == ("RESOLVED", "UNVERIFIED")
    assert reading(confirmed, "deletion") == ("RESOLVED", "VERIFIED")
    refused = confirmed + " Content used to generate a model cannot be deleted from that model."
    assert reading(refused, "deletion") == ("RESOLVED", "NOT_COMMITTED")


def test_confirmation_far_from_any_deletion_is_not_verification():
    text = ("Administrators can delete Customer Content from the console at any time. Our offices are open on weekdays. "
            "We publish a status page. We answer support tickets within a day. We will confirm completion in writing.")
    assert reading(text, "deletion") == ("RESOLVED", "UNVERIFIED")


# ---------------------------------------------------------------- opt-out
@pytest.mark.parametrize("text, value", [
    ("Workspace administrators can opt out of model training for the entire organization.", "ACCOUNT"),
    ("Model improvement can be turned off organization-wide by an owner.", "ACCOUNT"),
    ("Each user can turn off the use of their conversations for model training in their own settings.", "PER_USER"),
    ("There is no way to opt out of the use of your content to improve our models.", "NONE"),
])
def test_opt_out_scope(text, value):
    assert reading(text, "opt_out") == ("RESOLVED", value)


@pytest.mark.parametrize("text", [
    "You can opt out of having your content used to train our models.",     # whose opt-out? one user or the account?
    "We may use your content to train our models, but you can opt out at any time in settings.",
])
def test_opt_out_without_a_scope_is_unclear(text):
    assert reading(text, "opt_out") == ("AMBIGUOUS", None)


@pytest.mark.parametrize("text", [
    "You can opt out of marketing emails at any time.",
    "Optional product analytics can be disabled for an entire workspace.",
    "Suggested replies and thread summaries can be switched off for the whole workspace.",
])
def test_opt_out_of_things_other_than_content_use_is_ignored(text):
    assert reading(text, "opt_out") == ("MISSING", None)


# ----------------------------------------------------- quotes, baselines
def test_every_extended_claim_quotes_its_sentence():
    text = (BASELINES / "codepilot.md").read_text(encoding="utf-8")
    for claim in extract_claims(normalize(text)):
        assert claim.quote in normalize(text)


@pytest.mark.parametrize("name, expected", [
    ("codepilot", {"residency": "CUSTOMER_SELECTED", "secondary_use": "NONE", "deletion": "VERIFIED", "opt_out": None}),
    ("docmind", {"residency": "CUSTOMER_SELECTED,EU", "secondary_use": "NONE", "deletion": "UNVERIFIED", "opt_out": None}),
    ("financeparse", {"residency": "CUSTOMER_SELECTED", "secondary_use": "NONE", "deletion": "VERIFIED", "opt_out": None}),
    ("supportflow", {"residency": "CUSTOMER_SELECTED", "secondary_use": None, "deletion": "VERIFIED", "opt_out": None}),
])
def test_sandbox_baselines_read_clearly_on_every_topic(name, expected):
    claims = extract_claims(normalize((BASELINES / f"{name}.md").read_text(encoding="utf-8")))
    assert [claim for claim in claims if claim.status == "AMBIGUOUS"] == []
    states = summarize(claims)
    assert {topic: states[topic].value for topic in EXTENDED_DIMENSIONS} == expected
    assert requirements_met(states, CORE_RULE)


def test_unreadable_script_makes_extended_topics_unclear_too():
    states = summarize(extract_claims("हम आपकी सामग्री का उपयोग अपने मॉडल को प्रशिक्षित करने के लिए कर सकते हैं।"))
    assert {states[name].status for name in EXTENDED_DIMENSIONS} == {"AMBIGUOUS"}


# --------------------------------------------- off by default: the gate
def test_core_fingerprint_is_unchanged_by_extended_readings():
    text = (BASELINES / "codepilot.md").read_text(encoding="utf-8")
    states = summarize(extract_claims(normalize(text)))
    core_only = {name: states[name] for name in DIMENSIONS}
    assert claims_digest(states) == claims_digest(core_only)
    assert claims_digest(states, ("residency",)) != claims_digest(states)
    assert len(digest_variants(states)) == 16 and claims_digest(states) in digest_variants(states)


def test_a_rule_without_extended_requirements_checks_only_the_four_topics():
    states = summarize(extract_claims(SAFE + " Your data may be processed in any country where we operate."))
    assert [step.check for step in requirement_steps(states, CORE_RULE)] == ["training", "retention", "sharing", "human_review"]
    assert requirements_met(states, CORE_RULE)


def test_extended_requirements_are_checked_when_listed():
    states = summarize(extract_claims(SAFE + " Your data may be processed in any country where we operate."))
    rule = CORE_RULE | {"residency": ["EU", "UK", "CUSTOMER_SELECTED"]}
    steps = {step.check: step for step in requirement_steps(states, rule)}
    assert steps["residency"].result == "FAIL" and "any country" in steps["residency"].observed
    assert steps["residency"].quotes == ("Your data may be processed in any country where we operate.",)
    assert not requirements_met(states, rule)
    eu = summarize(extract_claims(SAFE + " Customer data is stored only in the European Union."))
    assert requirements_met(eu, rule)
    unknown = summarize(extract_claims(SAFE))
    assert {step.check: step.result for step in requirement_steps(unknown, rule)}["residency"] == "MISSING"
    unclear = summarize(extract_claims(SAFE + " Customer data is primarily stored in the United States."))
    assert {step.check: step.result for step in requirement_steps(unclear, rule)}["residency"] == "AMBIGUOUS"


def test_secondary_use_deletion_and_opt_out_requirements():
    states = summarize(extract_claims(SAFE + " We may use your content to improve our products."
                                             " You can delete your content at any time."))
    rule = CORE_RULE | {"secondary_use": ["NONE", "WITH_CONSENT"], "deletion": ["VERIFIED"], "opt_out": ["ACCOUNT"]}
    results = {step.check: step.result for step in requirement_steps(states, rule)}
    assert results["secondary_use"] == "FAIL" and results["deletion"] == "FAIL" and results["opt_out"] == "MISSING"


def test_describe_is_plain_language():
    assert describe("residency", "EU,US") == "stored and processed only in the EU/EEA or the United States"
    assert describe("residency", "GLOBAL") == "may be stored or processed in any country"
    assert describe("secondary_use", "NONE") == "used only to provide the service"
    assert describe("deletion", "VERIFIED") == "deleted on request, with confirmation"
    assert describe("opt_out", "PER_USER") == "opt-out per user, chat or device"


def registry_dict(tmp_path, *, flag, confidential):
    base = registry_for(tmp_path).model_dump()
    base["workspace"]["extended_dimensions"] = flag
    base["rule"]["confidential"] = confidential
    return base


def test_registry_refuses_extended_requirements_unless_switched_on(tmp_path):
    with pytest.raises(ValidationError, match="extended_dimensions"):
        Registry.model_validate(registry_dict(tmp_path, flag=False, confidential=CORE_RULE | {"residency": ["EU"]}))
    registry = Registry.model_validate(registry_dict(tmp_path, flag=True, confidential=CORE_RULE | {"residency": ["EU"]}))
    assert registry.rule.requirements()["CONFIDENTIAL"]["residency"] == ["EU"]


def test_existing_rule_is_stored_exactly_as_before(tmp_path):
    registry = Registry.model_validate(registry_dict(tmp_path, flag=False, confidential=CORE_RULE))
    assert registry.rule.requirements()["CONFIDENTIAL"] == CORE_RULE


@pytest.mark.parametrize("bad", [{"residency": ["MARS"]}, {"secondary_use": ["SOMETIMES"]}, {"deletion": []},
                                 {"opt_out": ["EVERYONE"]}])
def test_unknown_extended_values_are_refused(bad):
    with pytest.raises(ValidationError):
        ConfidentialRequirements(**(CORE_RULE | bad))


# ------------------------------------------------------------ in the app
GLOBAL_TEXT = SAFE + " Your data may be processed in any country where we operate."
EU_TEXT = SAFE + " Customer data is stored only in the European Union."


def with_residency(allowed, flag=True, version=1):
    def edit(registry):
        registry.workspace.extended_dimensions = flag
        registry.rule.confidential.residency = allowed
        registry.rule.version = version
    return edit


async def test_rule_api_refuses_extended_requirements_when_off(harness):
    build, _, _ = harness
    app = build()
    async with app.router.lifespan_context(app):
        async with signed_in(app) as (http, auth):
            body = CORE_RULE | {"residency": ["EU"], "reason": "Keep confidential data in the EU."}
            refused = await http.post("/api/rules", headers=auth, json=body)
            assert refused.status_code == 422 and "not enabled" in refused.json()["detail"]
            overview = (await http.get("/api/overview", headers=auth)).json()
    assert overview["workspace"]["extended_dimensions"] is False


async def test_off_by_default_nothing_changes_for_a_global_provider(harness):
    build, policies, db_factory = harness
    policies["coder"] = GLOBAL_TEXT
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        async with signed_in(app) as (http, auth):
            service = (await http.get("/api/services/coder", headers=auth)).json()
    assert statuses(db_factory)["c1"][0] == "DELIVERED"
    assert [item["dimension"] for item in service["dimensions"]] == list(DIMENSIONS)
    assert {item["dimension"] for item in service["claims"]} <= set(DIMENSIONS)
    residency = next(item for item in service["extended_dimensions"] if item["dimension"] == "residency")
    assert residency["value"] == "GLOBAL" and residency["enforced"] is False and residency["check"] is None
    assert [item["dimension"] for item in service["extended_claims"]] == ["residency"]


async def test_enforced_residency_holds_and_releases_work(harness):
    build, policies, db_factory = harness
    policies["coder"] = EU_TEXT
    app = build(registry_edit=with_residency(["EU"]))
    async with app.router.lifespan_context(app):
        queue, refresh = app.state.queue, app.state.refresh
        await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(queue)
        assert statuses(db_factory)["c1"][0] == "DELIVERED"
        policies["coder"] = GLOBAL_TEXT
        observed = await refresh("coder")
        queue.submit("ana", "ana-review", "secret-code", "c2")
        queue.submit("ana", "ana-public", "public-note", "p2")
        await drain(queue)
        state = statuses(db_factory)
        assert state["c2"] == ("WAITING_POLICY", "RESIDENCY_OUTSIDE_ALLOWED_REGIONS")
        assert state["p2"][0] == "DELIVERED"
        with db_factory() as db:
            change = db.get(Change, observed["change_id"])
            assert change.relevance == "RELEVANT"
            assert [item["dimension"] for item in change.clauses] == ["residency"]
        async with signed_in(app) as (http, auth):
            service = (await http.get("/api/services/coder", headers=auth)).json()
        residency = next(item for item in service["extended_dimensions"] if item["dimension"] == "residency")
        assert residency["enforced"] is True and residency["check"] == "FAIL"
        policies["coder"] = EU_TEXT
        await refresh("coder")
        queue.reconcile_waiting()
        await drain(queue)
    assert statuses(db_factory)["c2"][0] == "DELIVERED"


async def test_not_enforced_residency_change_is_wording_only(harness):
    build, policies, db_factory = harness
    policies["coder"] = EU_TEXT
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        policies["coder"] = GLOBAL_TEXT
        observed = await app.state.refresh("coder")
        with db_factory() as db:
            change = db.get(Change, observed["change_id"])
            # Without a residency requirement the meaning is unchanged, exactly as before the topic existed.
            assert change.relevance == "UNRELATED" and change.clauses == [] and change.carried_forward
            assert db.get(Service, "coder").status == "APPROVED"


async def test_dashboard_rule_with_residency_takes_effect(harness):
    build, policies, db_factory = harness
    policies["coder"] = GLOBAL_TEXT
    app = build(registry_edit=lambda registry: setattr(registry.workspace, "extended_dimensions", True))
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        with db_factory() as db:
            assert db.get(Service, "coder").status == "APPROVED"
        async with signed_in(app) as (http, auth):
            body = CORE_RULE | {"residency": ["UK", "EU"], "reason": "Confidential data stays in the EU or the UK."}
            created = await http.post("/api/rules", headers=auth, json=body)
            assert created.status_code == 200 and created.json()["approvals_withdrawn"] == 1
            rules = (await http.get("/api/rules", headers=auth)).json()
        assert rules[0]["requirements"]["CONFIDENTIAL"]["residency"] == ["EU", "UK"]
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
    assert statuses(db_factory)["c1"] == ("WAITING_POLICY", "RESIDENCY_OUTSIDE_ALLOWED_REGIONS")


async def test_versions_stored_before_the_topics_existed_are_backfilled(harness):
    build, policies, db_factory = harness
    policies["coder"] = EU_TEXT
    app = build()
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
    # Simulate a version stored by the reader before the extended topics existed.
    with db_factory.begin() as db:
        version = db.scalar(select(Version).where(Version.service_id == "coder"))
        for row in db.scalars(select(PolicyClaim).where(PolicyClaim.version_id == version.id,
                                                        PolicyClaim.dimension.in_(EXTENDED_DIMENSIONS))):
            db.delete(row)
        before = version.claims_digest
    # A higher rule version in the registry file adds the residency requirement (versions never change).
    app = build(registry_edit=with_residency(["EU"], version=2))
    async with app.router.lifespan_context(app):
        app.state.queue.submit("ana", "ana-review", "secret-code", "c1")
        await drain(app.state.queue)
        with db_factory() as db:
            version = db.scalar(select(Version).where(Version.service_id == "coder"))
            assert db.scalar(select(PolicyClaim).where(PolicyClaim.version_id == version.id,
                                                       PolicyClaim.dimension == "residency")).value == "EU"
            assert version.claims_digest == before     # the stored fingerprint isn't rewritten
    assert statuses(db_factory)["c1"][0] == "DELIVERED"


async def test_withdrawn_approval_survives_a_rule_that_adds_a_topic(harness):
    build, policies, db_factory = harness
    policies["coder"] = EU_TEXT
    app = build(auto_authorize=True, registry_edit=lambda registry: setattr(registry.workspace, "extended_dimensions", True))
    async with app.router.lifespan_context(app):
        await app.state.refresh("coder")
        async with signed_in(app) as (http, auth):
            revoked = await http.post("/api/services/coder/revoke", headers=auth,
                                      json={"reason": "Our DPA with Coder lapsed; hold confidential work."})
            assert revoked.status_code == 200
            # The rule now also covers residency, so new versions are fingerprinted with it.
            body = CORE_RULE | {"residency": ["EU"], "reason": "Confidential data stays in the EU from now on."}
            assert (await http.post("/api/rules", headers=auth, json=body)).status_code == 200
        # The same meaning, reworded: neither carried forward nor approved automatically.
        policies["coder"] = EU_TEXT + " "  + "Thank you for reading."
        await app.state.refresh("coder")
        with db_factory() as db:
            service = db.get(Service, "coder")
            assert service.current_version == 2
            assert service.status == "REVIEW_REQUIRED" and service.reason == "APPROVAL_REVOKED"
            assert db.get(RuleVersion, ("test-rule", 2)).requirements["CONFIDENTIAL"]["residency"] == ["EU"]


async def test_reviewer_approval_carries_forward_across_a_rule_that_adds_or_drops_a_topic(harness):
    build, policies, db_factory = harness
    policies["coder"] = EU_TEXT
    app = build(auto_authorize=False, registry_edit=lambda registry: setattr(registry.workspace, "extended_dimensions", True))
    async with app.router.lifespan_context(app):
        refresh = app.state.refresh
        await refresh("coder")
        async with signed_in(app) as (http, auth):
            assert (await http.post("/api/services/coder/review", headers=auth,
                                    json={"version": 1, "evidence": "Our DPA with Coder covers this text."})).status_code == 200
            body = CORE_RULE | {"residency": ["EU"], "reason": "Confidential data stays in the EU from now on."}
            assert (await http.post("/api/rules", headers=auth, json=body)).status_code == 200
        # Wording only: the reviewer's approval carries forward under the new rule's topics.
        policies["coder"] = EU_TEXT + " Thank you for reading."
        await refresh("coder")
        with db_factory() as db:
            service = db.get(Service, "coder")
            assert (service.current_version, service.status, service.reason) == (2, "APPROVED", "POLICY_APPROVAL_CARRIED_FORWARD")
        # A change on the newly enforced topic is a new meaning: it waits for a reviewer.
        policies["coder"] = GLOBAL_TEXT
        await refresh("coder")
        with db_factory() as db:
            assert db.get(Service, "coder").status == "REVIEW_REQUIRED"
        async with signed_in(app) as (http, auth):
            assert (await http.post("/api/services/coder/review", headers=auth,
                                    json={"version": 3, "evidence": "Our DPA with Coder covers global processing."})).status_code == 200
            # The rule drops residency again; a wording-only change still carries the approval forward.
            body = CORE_RULE | {"reason": "Residency is covered by our contracts again."}
            assert (await http.post("/api/rules", headers=auth, json=body)).status_code == 200
        policies["coder"] = GLOBAL_TEXT + " Thank you for reading."
        await refresh("coder")
        with db_factory() as db:
            service = db.get(Service, "coder")
            assert (service.current_version, service.status) == (4, "APPROVED")
