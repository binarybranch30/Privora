import pathlib, sys
from privora.claims import extract_claims, summarize
from privora.engine import requirement_steps
from privora.monitor import normalize
REQ = {"training": ["PROHIBITED", "OPT_IN"], "retention_max_days": 30, "sharing": ["NONE", "SERVICE_PROVIDERS_ONLY"], "human_review": ["NONE", "ABUSE_ONLY"]}
ok = True
BASELINES = pathlib.Path(__file__).resolve().parents[2] / "policy_site" / "baselines"
paths = sorted(BASELINES.glob("*.md"))
if not paths:
    sys.exit(f"No baselines found in {BASELINES}")
for path in paths:
    text = normalize(path.read_text(encoding="utf-8"))
    claims = extract_claims(text)
    states = summarize(claims)
    steps = requirement_steps(states, REQ)
    bad = [s for s in steps if s.result != "PASS"]
    amb = [c for c in claims if c.status == "AMBIGUOUS"]
    print(path.name, {k: (v.status, v.value) for k, v in states.items()}, "ambiguous:", len(amb))
    for s in bad: print("   FAIL", s.check, s.result, s.observed, s.quotes[:1])
    for c in amb: print("   AMBIGUOUS", c.dimension, c.quote[:160])
    ok = ok and not bad and not amb
sys.exit(0 if ok else 1)
