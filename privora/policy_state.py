"""Turn a fetched policy into a stored version, its claims, and an authorization state."""
import hashlib

from sqlalchemy import select

from .claims import DIMENSIONS, Claim, claims_digest, extract_claims, summarize
from .db import Change, Service, Version, now
from .engine import requirements_met
from .models import PolicyClaim, RuleVersion
from .monitor import changed_passages, normalize


def version_row(db, service_id, number):
    if number is None:
        return None
    return db.scalar(select(Version).where(Version.service_id == service_id, Version.number == number))


def version_states(db, version):
    """Per-dimension claim state for a stored version."""
    if version is None:
        return {}
    rows = db.scalars(select(PolicyClaim).where(PolicyClaim.version_id == version.id).order_by(PolicyClaim.id))
    return summarize([Claim(row.dimension, row.value, row.quote, row.status) for row in rows])


def last_authorized(db, service_id):
    return db.scalar(select(Version).where(Version.service_id == service_id, Version.authorized_by.is_not(None))
                     .order_by(Version.number.desc()).limit(1))


def current_requirements(db, rule):
    row = db.get(RuleVersion, (rule.id, rule.current_version)) if rule and rule.current_version else None
    return row


def _state_dict(state):
    return {"status": state.status, "value": state.value, "quotes": list(state.quotes), "ambiguous": list(state.ambiguous)}


def record_observation(db, service: Service, content: str, *, rule, auto_authorize: bool):
    """Store a fetched policy. Returns (version, change); change is None when nothing changed."""
    content = normalize(content)
    if not content:
        raise ValueError("Policy is empty")
    service.last_checked = now()
    previous = version_row(db, service.id, service.current_version)
    digest = hashlib.sha256(content.encode()).hexdigest()
    if previous and previous.digest == digest and previous.source == service.source:
        return previous, None

    claims = extract_claims(content)
    states = summarize(claims)
    meaning = claims_digest(states)
    service.current_version = (service.current_version or 0) + 1
    version = Version(service_id=service.id, number=service.current_version, source=service.source,
                      content=content, digest=digest, claims_digest=meaning)
    db.add(version)
    db.flush()
    db.add_all(PolicyClaim(version_id=version.id, dimension=item.dimension, value=item.value,
                           quote=item.quote, status=item.status) for item in claims)

    requirement = current_requirements(db, rule)
    approved_before = last_authorized(db, service.id)
    carried = bool(approved_before and approved_before.claims_digest == meaning)
    meets = bool(requirement and requirements_met(states, requirement.requirements["CONFIDENTIAL"]))
    if carried:
        _authorize(service, version, service.approval_origin or approved_before.authorized_by)
        service.reason = "POLICY_APPROVAL_CARRIED_FORWARD"
    elif auto_authorize and meets:
        _authorize(service, version, "AUTO")
        service.reason = "CLAIMS_MEET_REQUIREMENTS"
    else:
        service.status, service.approved_version, service.approval_origin = "REVIEW_REQUIRED", None, None
        service.verified_no_training = False
        service.reason = "POLICY_REVIEW_REQUIRED" if meets or not requirement else "POLICY_CONFLICTS_WITH_RULE"

    passages = changed_passages(previous.content if previous else "", content)
    before = version_states(db, previous)
    dimension_changes = [
        {"dimension": name, "before": _state_dict(before[name]) if name in before else None, "after": _state_dict(states[name])}
        for name in DIMENSIONS
        if name not in before or (before[name].status, before[name].value) != (states[name].status, states[name].value)
    ]
    changed_text = " ".join(item["new"] for item in passages)
    if previous is None:
        relevance = "INITIAL"
    elif previous.claims_digest == meaning:
        relevance = "UNRELATED"
    elif any(claim.status == "AMBIGUOUS" and claim.quote in changed_text for claim in claims):
        relevance = "AMBIGUOUS"
    else:
        relevance = "RELEVANT"
    change = Change(
        service_id=service.id, previous_id=previous.id if previous else None, version_id=version.id,
        passages=passages, clauses=dimension_changes, analysis_status="COMPLETE",
        enforcement=service.status, reason=service.reason,
        rule=f"{rule.id} v{rule.current_version}" if rule else "no rule", relevance=relevance, carried_forward=carried,
    )
    db.add(change)
    db.flush()
    return version, change


def _authorize(service, version, origin):
    service.status, service.approved_version, service.approval_origin = "APPROVED", version.number, origin
    version.authorized_by, version.authorized_at = origin, now()


def approve_current(db, service, *, origin="ADMIN_REVIEW"):
    version = version_row(db, service.id, service.current_version)
    if version is None:
        raise ValueError("No observed version to approve")
    _authorize(service, version, origin)
    service.reason = "POLICY_APPROVED"
    return version
