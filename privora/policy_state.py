"""Turn a fetched policy into a stored version, its claims, and an authorization state."""
import hashlib

from sqlalchemy import select

from .claims import DIMENSIONS, EXTENDED_DIMENSIONS, Claim, claims_digest, digest_variants, enforced, extract_claims, summarize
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


REVOKED = "REVOKED"


def last_authorized(db, service_id):
    return db.scalar(select(Version).where(Version.service_id == service_id, Version.authorized_by.is_not(None),
                                           Version.authorized_by != REVOKED)
                     .order_by(Version.number.desc()).limit(1))


def meaning_revoked(db, service_id, meaning, *, exclude=None, states=None):
    """Whether a reviewer withdrew approval for this meaning after it was last approved.

    With `states`, a version counts as the same meaning if its fingerprint matches these states under any choice
    of enforced extended topics, so a withdrawal survives a rule change that adds or drops one of them."""
    meanings = {meaning} | (digest_variants(states) if states else set())
    query = select(Version.authorized_by).where(Version.service_id == service_id, Version.claims_digest.in_(meanings),
                                                Version.authorized_by.is_not(None))
    if exclude is not None:
        query = query.where(Version.id != exclude)
    return db.scalar(query.order_by(Version.number.desc()).limit(1)) == REVOKED


def current_requirements(db, rule):
    row = db.get(RuleVersion, (rule.id, rule.current_version)) if rule and rule.current_version else None
    return row


def enforced_dimensions(requirement):
    """Extended topics the given rule version enforces (none for a rule written before they existed)."""
    return enforced(requirement.requirements.get("CONFIDENTIAL")) if requirement is not None else ()


def same_meaning(db, approved, meaning, include):
    """Whether an approved version means what `meaning` means, judged on the topics the current rule covers.

    Its stored fingerprint was taken under the rule of its day. When a rule version has since added or dropped an
    extended topic, the approved version's own readings are fingerprinted again under the current topics (reading
    the extended topics from its stored text first if it predates them), so a wording-only change still carries
    the approval forward and a change on a newly enforced topic does not."""
    if approved.claims_digest == meaning:
        return True
    if include:
        backfill_extended_claims(db, approved)
    return claims_digest(version_states(db, approved), include) == meaning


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
    # A new version means new text. The same text served at another final address (a CDN or locale
    # redirect) is not a change; service.source already records where it was last read.
    if previous and previous.digest == digest:
        return previous, None

    claims = extract_claims(content)
    states = summarize(claims)
    requirement = current_requirements(db, rule)
    include = enforced_dimensions(requirement)
    meaning = claims_digest(states, include)
    service.current_version = (service.current_version or 0) + 1
    version = Version(service_id=service.id, number=service.current_version, source=service.source,
                      content=content, digest=digest, claims_digest=meaning)
    db.add(version)
    db.flush()
    db.add_all(PolicyClaim(version_id=version.id, dimension=item.dimension, value=item.value,
                           quote=item.quote, status=item.status) for item in claims)

    approved_before = last_authorized(db, service.id)
    carried = bool(approved_before and same_meaning(db, approved_before, meaning, include))
    meets = bool(requirement and requirements_met(states, requirement.requirements["CONFIDENTIAL"]))
    # A withdrawn approval sticks to its meaning: a reworded version is neither carried forward
    # nor approved automatically until a reviewer approves it again.
    revoked = meaning_revoked(db, service.id, meaning, exclude=version.id, states=states)
    # An automatic approval only ever meant "these terms met the rule". After a rule change it is carried
    # forward only if the terms still meet it; a reviewer's attestation carries forward regardless.
    if carried and not meets and approved_before.authorized_by != "ADMIN_REVIEW":
        carried = False
    if revoked:
        carried = False
        service.status, service.approved_version, service.approval_origin = "REVIEW_REQUIRED", None, None
        service.verified_no_training = False
        service.reason = "APPROVAL_REVOKED"
    elif carried:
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
        for name in DIMENSIONS + include
        if name not in before or (before[name].status, before[name].value) != (states[name].status, states[name].value)
    ]
    changed_text = " ".join(item["new"] for item in passages)
    if previous is None:
        relevance = "INITIAL"
    elif previous.claims_digest == meaning or (include and claims_digest(before, include) == meaning):
        relevance = "UNRELATED"
    elif any(claim.status == "AMBIGUOUS" and claim.quote in changed_text and (claim.dimension in DIMENSIONS or claim.dimension in include)
             for claim in claims):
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


def backfill_extended_claims(db, version):
    """Read the extended topics of a version stored before they existed. The four original topics, and so the
    version's existing fingerprint, are left exactly as they are. Idempotent: a version that already has extended
    readings, or whose text has none, gains nothing new."""
    if version is None or db.scalar(select(PolicyClaim.id).where(PolicyClaim.version_id == version.id,
                                                                  PolicyClaim.dimension.in_(EXTENDED_DIMENSIONS)).limit(1)):
        return 0
    added = [item for item in extract_claims(version.content) if item.dimension in EXTENDED_DIMENSIONS]
    db.add_all(PolicyClaim(version_id=version.id, dimension=item.dimension, value=item.value,
                           quote=item.quote, status=item.status) for item in added)
    db.flush()
    return len(added)


def apply_rule_change(db, rule, *, auto_authorize):
    """Bring every service's approval in line with the rule's current version. Returns counts.

    A reviewer's approval stays: it is an attestation that holds whatever the published terms say.
    An automatic or carried-forward approval only meant "the terms met the rule", so it is withdrawn
    when they no longer meet it (reason RULE_CHANGED). With automatic approval on, a current version
    that now meets the rule is approved, unless a reviewer withdrew approval for that meaning."""
    requirement = current_requirements(db, rule)
    counts = {"withdrawn": 0, "approved": 0}
    if requirement is None:
        return counts
    for service in db.scalars(select(Service).where(Service.enabled.is_(True), Service.current_version.is_not(None))):
        version = version_row(db, service.id, service.current_version)
        if version is None:
            continue
        if enforced_dimensions(requirement):
            backfill_extended_claims(db, version)
        states = version_states(db, version)
        meets = requirements_met(states, requirement.requirements["CONFIDENTIAL"])
        approved = service.approved_version == service.current_version
        if approved:
            if service.approval_origin != "ADMIN_REVIEW" and not meets:
                service.status, service.approved_version, service.approval_origin = "REVIEW_REQUIRED", None, None
                service.verified_no_training = False
                service.reason = "RULE_CHANGED"
                counts["withdrawn"] += 1
        elif auto_authorize and meets and not meaning_revoked(db, service.id, version.claims_digest, states=states):
            _authorize(service, version, "AUTO")
            service.reason = "CLAIMS_MEET_REQUIREMENTS"
            counts["approved"] += 1
        elif not meets and service.reason != "APPROVAL_REVOKED":
            service.reason = "POLICY_CONFLICTS_WITH_RULE"
    return counts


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


def revoke_current(db, service):
    """Withdraw the approval of the current version. Returns the version.

    Every version of this service with the same meaning is marked REVOKED, so the approval can't come
    back through carry-forward or automatic approval; only a new review restores it. Other services
    and other meanings are untouched."""
    version = version_row(db, service.id, service.current_version)
    if version is None or service.approved_version is None or service.approved_version != service.current_version:
        raise ValueError("The current version is not approved")
    marked = select(Version).where(Version.service_id == service.id, Version.authorized_by.is_not(None),
                                   Version.authorized_by != REVOKED)
    marked = marked.where(Version.claims_digest == version.claims_digest) if version.claims_digest else marked.where(Version.id == version.id)
    for row in db.scalars(marked):
        row.authorized_by, row.authorized_at = REVOKED, now()
    service.status, service.approved_version, service.approval_origin = "REVIEW_REQUIRED", None, None
    service.verified_no_training = False
    service.reason = "APPROVAL_REVOKED"
    return version
