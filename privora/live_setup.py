"""Provision a workspace database or import Open Terms Archive history into it."""
import argparse

from alembic import command
from alembic.config import Config

from .db import Service, sessions
from .live_archive import import_archive
from .live_config import LiveSettings


def reinterpret(db):
    """Recompute claims for stored versions after the reader improves. The text itself is unchanged."""
    from sqlalchemy import delete, select

    from .claims import claims_digest, enforced, extract_claims, summarize
    from .db import Rule, Version
    from .models import PolicyClaim, RuleVersion

    # The fingerprint covers the extended topics the current rule enforces, as record_observation does.
    rule = db.scalar(select(Rule).limit(1))
    current = db.get(RuleVersion, (rule.id, rule.current_version)) if rule and rule.current_version else None
    include = enforced(current.requirements.get("CONFIDENTIAL")) if current else ()
    total = differs = 0
    for version in db.scalars(select(Version)):
        claims = extract_claims(version.content)
        digest = claims_digest(summarize(claims), include)
        total += 1
        if digest != version.claims_digest:
            differs += 1
        db.execute(delete(PolicyClaim).where(PolicyClaim.version_id == version.id))
        db.add_all(PolicyClaim(version_id=version.id, dimension=item.dimension, value=item.value,
                               quote=item.quote, status=item.status) for item in claims)
        version.claims_digest = digest
    return total, differs


def main():
    parser = argparse.ArgumentParser(description="Provision workspace storage or import Open Terms Archive history")
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("migrate")
    sub.add_parser("reinterpret", help="Re-read every stored policy version with the current claims reader")
    archive = sub.add_parser("import-archive")
    for argument in ("service_id", "archive", "release", "provider", "terms"):
        archive.add_argument(argument)
    archive.add_argument("--policy-url")
    args = parser.parse_args()
    settings = LiveSettings.load()
    if args.operation == "migrate":
        config = Config("alembic.ini")
        config.attributes["database_url"] = settings.database_url
        command.upgrade(config, "head")
        print(f"Workspace '{settings.workspace}' database is up to date. Configuration syncs when the service starts.")
        return
    if args.operation == "reinterpret":
        with sessions(settings.database_url).begin() as db:
            changed = reinterpret(db)
        print(f"Re-read {changed[0]} stored versions; {changed[1]} now read differently. Approvals were not changed.")
        return
    with sessions(settings.database_url).begin() as db:
        service = db.get(Service, args.service_id)
        if service is None or not service.source.startswith("https://"):
            parser.error("Start the workspace once so its registry is synced, and use a service with an HTTPS policy")
        count = import_archive(db, service, args.archive, args.release, args.provider, args.terms, args.policy_url)
        print(f"Imported {count} historical versions")


if __name__ == "__main__":
    main()
