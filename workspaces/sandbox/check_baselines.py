"""Check that every Sandbox baseline policy meets the Sandbox rule with no unclear wording.

    python -m workspaces.sandbox.check_baselines

Reads each baseline the way Privora reads the published page (rendered by the Policy Sandbox site, then
reduced to the text inside <main>), compares it with the confidential requirements in
workspaces/sandbox.toml, and exits non-zero on any failed requirement, any unclear sentence, or any
Sandbox provider without a baseline.
"""
import sys
from pathlib import Path

from privora.claims import extract_claims, summarize
from privora.engine import requirement_steps
from privora.live_fetch import page_text
from privora.registry import load_registry

ROOT = Path(__file__).resolve().parents[2]
BASELINES = ROOT / "policy_site" / "baselines"


def published_text(markdown):
    """The baseline as Privora reads it from the site: Markdown rendered to HTML, then the page's main text."""
    from policy_site.app import render_markdown

    return page_text("text/html", f"<html><body><main>{render_markdown(markdown)}</main></body></html>")


def check(path, requirements):
    text = published_text(path.read_text(encoding="utf-8"))
    claims = extract_claims(text)
    states = summarize(claims)
    failed = [step for step in requirement_steps(states, requirements) if step.result != "PASS"]
    unclear = [claim for claim in claims if claim.status == "AMBIGUOUS"]
    return states, failed, unclear


def main():
    registry = load_registry(ROOT / "workspaces" / "sandbox.toml")
    requirements = registry.rule.confidential.model_dump()
    from policy_site.app import PROVIDERS

    ok = True
    expected = {provider.id for provider in registry.providers} | set(PROVIDERS)
    missing = sorted(slug for slug in expected if not (BASELINES / f"{slug}.md").exists())
    for slug in missing:
        print(f"{slug}.md MISSING: a Sandbox provider has no baseline terms")
    ok = not missing
    for path in sorted(BASELINES.glob("*.md")):
        states, failed, unclear = check(path, requirements)
        print(path.name, {name: (state.status, state.value) for name, state in states.items()}, "ambiguous:", len(unclear))
        for step in failed:
            print("   FAIL", step.check, step.result, step.observed, step.quotes[:1])
        for claim in unclear:
            print("   AMBIGUOUS", claim.dimension, claim.quote[:160])
        ok = ok and not failed and not unclear
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
