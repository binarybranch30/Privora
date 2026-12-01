from dataclasses import asdict, dataclass, field
from typing import Literal

from .claims import ALL_DIMENSIONS, LABELS, REGIONS, describe, satisfies


@dataclass(frozen=True)
class Decision:
    decision: Literal["ALLOW", "BLOCK", "REVIEW_REQUIRED"]
    reason: str


def evaluate(classification, service, rule):
    if service is None:
        return Decision("BLOCK", "UNKNOWN_DESTINATION")
    if not service.enabled:
        return Decision("BLOCK", "DESTINATION_DISABLED")
    if classification not in {"PUBLIC", "CONFIDENTIAL"}:
        return Decision("BLOCK", "UNKNOWN_CLASSIFICATION")
    if rule is None:
        return Decision("BLOCK", "UNKNOWN_ORGANIZATION")
    if classification == "PUBLIC":
        if rule.allow_public:
            return Decision("ALLOW", "PUBLIC_TRANSFER_ALLOWED")
        return Decision("BLOCK", "PUBLIC_TRANSFER_PROHIBITED")
    if service.status == "RESTRICTED":
        return Decision("BLOCK", service.reason)
    if (
        service.status != "APPROVED"
        or service.current_version is None
        or service.approved_version != service.current_version
    ):
        return Decision("REVIEW_REQUIRED", service.reason if service.status == "REVIEW_REQUIRED" else "POLICY_REVIEW_REQUIRED")
    if rule.no_training and not service.verified_no_training:
        return Decision("BLOCK", "AI_TRAINING_CONFLICT")
    return Decision("ALLOW", "POLICY_APPROVED")


# ---------------------------------------------------------------------------
# Claim-based evaluation with a structured trace.
#
# The trace is produced while the decision is made, step by step, so the
# explanation shown to people is exactly the logic that ran.
# ---------------------------------------------------------------------------

FAIL_REASON = {
    "training": "TRAINING_ALLOWED", "retention": "RETENTION_EXCEEDS_LIMIT",
    "sharing": "SHARING_EXCEEDS_LIMIT", "human_review": "HUMAN_REVIEW_ALLOWED",
    "residency": "RESIDENCY_OUTSIDE_ALLOWED_REGIONS", "secondary_use": "SECONDARY_USE_ALLOWED",
    "deletion": "DELETION_COMMITMENT_MISSING", "opt_out": "OPT_OUT_TOO_NARROW",
}
# Where each topic's requirement sits in a rule version's CONFIDENTIAL map. Extended topics are checked only when present.
REQUIREMENT_KEYS = {"training": "training", "retention": "retention_max_days", "sharing": "sharing", "human_review": "human_review",
                    "residency": "residency", "secondary_use": "secondary_use", "deletion": "deletion", "opt_out": "opt_out"}


@dataclass(frozen=True)
class Step:
    check: str
    label: str
    result: Literal["PASS", "FAIL", "AMBIGUOUS", "MISSING", "OVERRIDDEN", "INFO"]
    expected: str = ""
    observed: str = ""
    quotes: tuple[str, ...] = ()


@dataclass(frozen=True)
class TransferDecision:
    decision: Literal["ALLOW", "BLOCK", "REVIEW_REQUIRED"]
    reason: str
    trace: list = field(default_factory=list)

    def trace_dicts(self):
        return [asdict(step) for step in self.trace]


def expected_text(dimension, requirement):
    if dimension == "retention":
        return f"at most {requirement} days"
    if dimension == "residency":
        return "only in " + ", ".join(REGIONS.get(code, code) for code in requirement)
    return " or ".join(describe(dimension, value) for value in requirement)


def check_dimension(dimension, state, requirement):
    """Compare one dimension of a policy with the organisation's requirement."""
    label = LABELS[dimension]
    expected = expected_text(dimension, requirement)
    observed = describe(dimension, state.value) if state else "not stated"
    quotes = tuple(state.quotes) if state else ()
    if state and state.value is not None:
        if not satisfies(dimension, state.value, requirement):
            return Step(dimension, label, "FAIL", expected, observed, quotes)
    if state and state.status == "AMBIGUOUS":
        return Step(dimension, label, "AMBIGUOUS", expected, "unclear wording", tuple(state.ambiguous))
    if not state or state.status == "MISSING":
        return Step(dimension, label, "MISSING", expected, "not stated", ())
    return Step(dimension, label, "PASS", expected, observed, quotes)


def requirement_steps(states, confidential):
    return [check_dimension(name, states.get(name), confidential[REQUIREMENT_KEYS[name]])
            for name in ALL_DIMENSIONS if confidential.get(REQUIREMENT_KEYS[name]) is not None]


def requirements_met(states, confidential):
    return all(step.result == "PASS" for step in requirement_steps(states, confidential))


def evaluate_transfer(*, classification, provider, provider_fresh, states, requirements, source=None, source_ok=True, monitoring=""):
    """Decide one transfer. `requirements` is the current rule version's requirement map."""
    steps = []
    if provider is None or not provider.enabled:
        steps.append(Step("destination", "Destination registered", "FAIL", "enabled provider", "unknown or disabled"))
        return TransferDecision("BLOCK", "DESTINATION_DISABLED", steps)
    steps.append(Step("destination", "Destination registered", "PASS", "enabled provider", provider.name))
    if source is not None and not source_ok:
        steps.append(Step("source", "Data source", "FAIL", "enabled source with current terms", "unavailable"))
        return TransferDecision("REVIEW_REQUIRED" if classification == "CONFIDENTIAL" else "BLOCK", "SOURCE_UNAVAILABLE", steps)
    if classification not in requirements:
        steps.append(Step("classification", "Data classification", "FAIL", "PUBLIC or CONFIDENTIAL", classification or "unknown"))
        return TransferDecision("BLOCK", "UNKNOWN_CLASSIFICATION", steps)
    steps.append(Step("classification", "Data classification", "INFO", "", classification))

    if classification == "PUBLIC":
        allowed = bool(requirements["PUBLIC"].get("allow"))
        steps.append(Step("rule", "Public content rule", "PASS" if allowed else "FAIL",
                          "public transfers allowed", "allowed" if allowed else "prohibited"))
        return TransferDecision("ALLOW" if allowed else "BLOCK",
                                "PUBLIC_TRANSFER_ALLOWED" if allowed else "PUBLIC_TRANSFER_PROHIBITED", steps)

    if not provider_fresh:
        steps.append(Step("monitoring", "Current terms observed", "FAIL", "a successful read within the grace period",
                          monitoring or "unavailable or stale"))
        return TransferDecision("REVIEW_REQUIRED", "POLICY_UNAVAILABLE", steps)
    steps.append(Step("monitoring", "Current terms observed", "PASS", "a successful read within the grace period",
                      monitoring or f"version {provider.current_version}"))

    authorized = provider.current_version is not None and provider.approved_version == provider.current_version
    attested = authorized and provider.approval_origin == "ADMIN_REVIEW"
    checks = requirement_steps(states, requirements["CONFIDENTIAL"])
    first_problem = next((step for step in checks if step.result != "PASS"), None)
    if first_problem and attested:
        checks = [Step(step.check, step.label, "OVERRIDDEN", step.expected, step.observed, step.quotes)
                  if step.result != "PASS" else step for step in checks]
    steps.extend(checks)

    if first_problem and not attested:
        reason = (FAIL_REASON[first_problem.check] if first_problem.result == "FAIL"
                  else f"{first_problem.result}_{first_problem.check.upper()}")
        steps.append(Step("authorization", "Version authorized", "FAIL", "terms that meet every requirement",
                          "held until the terms change or a person reviews them"))
        return TransferDecision("REVIEW_REQUIRED", reason, steps)
    if not authorized:
        steps.append(Step("authorization", "Version authorized", "FAIL", "approved current version",
                          f"version {provider.current_version} awaiting review"))
        return TransferDecision("REVIEW_REQUIRED", "AWAITING_REVIEW", steps)
    origin = {"ADMIN_REVIEW": "approved by a reviewer", "AUTO": "terms meet every requirement",
              "CARRIED_FORWARD": "same meaning as an approved version"}.get(provider.approval_origin or "", "approved")
    steps.append(Step("authorization", "Version authorized", "PASS", "approved current version",
                      f"version {provider.current_version}, {origin}"))
    return TransferDecision("ALLOW", "ADMIN_ATTESTED" if first_problem else "POLICY_REQUIREMENTS_MET", steps)
