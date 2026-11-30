# Verification

What has actually been run, and what it showed. Re-run the checks before every handover:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m workspaces.sandbox.check_baselines
```

## Automated tests (124, all passing on 30 November 2026)

| File | Covers |
| --- | --- |
| `tests/test_claims.py` | The claims reader on phrase tables for all four topics, negation scope, definitions and pointers, headings, worst case, the meaning digest, and 32 sentences copied from real published terms with the reading a careful person gives them |
| `tests/test_workspace.py` | End to end with real vault and receiver subprocesses: hold and resume, carry-forward, unclear wording, the grace period for unreadable terms, reviewer approval, idempotent submission, crash recovery without resending, per-actor MCP authorization, registry sync, database naming, adding and removing providers, and discovery's sure / not-sure paths |
| `tests/test_discovery.py` | Discovery on a fake company site: picks the data processing terms over a consumer policy, ignores blog, careers and applicant pages, asks when only a general privacy policy exists, rejects non-public addresses |
| `tests/test_sources.py` | The hardened fetcher: allowlist, redirects, robots.txt, public-address pinning, size and type limits, the loopback fixture |
| `tests/test_policy_site.py` | Publishing on the Policy Sandbox site changes what Privora reads; every suggested edit changes the outcome |
| `tests/test_production.py` | Production's agent, workflows and documents; what the stand-in code reviewer finds, including SQL built from strings |
| `tests/test_privora.py` | Engine decisions and malformed extraction |

`check_baselines.py` confirms the four Sandbox baseline policies meet the rule with no unclear wording.

## Real provider terms (30 November 2026)

The readings of 13 published business, API and AI-data pages were compared by hand with their text: Anthropic commercial terms, OpenAI API data controls, Google Vertex AI data governance, Azure OpenAI data privacy, Perplexity enterprise terms, Notion AI security practices, Slack privacy principles, Atlassian Intelligence, Figma AI terms, Dropbox AI principles, DeepL Pro data security, Cursor privacy policy and Linear's DPA. Every misreading found was fixed as a general rule, and the sentence was added to `tests/test_claims.py`. These are the suggestions offered in the dashboard. Readings of other pages are automatic and show the sentence they came from.

## Discovery from a homepage (30 November 2026)

| Entered | Result |
| --- | --- |
| openai.com | Tracked API data controls (developers.openai.com) |
| anthropic.com | Tracked commercial terms |
| notion.com | Tracked Notion AI security practices |
| slack.com | Tracked AI principles |
| cursor.com | Tracked enterprise privacy and data governance |
| perplexity.ai | Tracked the DPA |
| linear.app | Tracked the AI addendum |
| mistral.ai | Tracked the DPA (legal.mistral.ai) |
| figma.com | Tracked a dated DPA page; a newer DPA would need re-adding |
| zoom.us, deepl.com | Not sure: asked the administrator to choose |
| vercel.com, cohere.com, github.com | No page stating the four topics found: asked |
| dropbox.com | The site was rate-limiting requests at the time |

## Live end-to-end runs on the Sandbox

- 29 November 2026: a FinanceParse edit to 365-day retention held only Priya's confidential invoices (`RETENTION_EXCEEDS_LIMIT`) while everything else was delivered; reverting carried the approval forward and the held work was delivered. A CodePilot training edit held Riya's confidential code reviews while about 100 other deliveries continued; reverting resumed all 10 held items.
- 30 November 2026, policy site killed mid-workload (before the grace period existed): within one 4-second check, 20 confidential requests were held (`POLICY_UNAVAILABLE`) while 6 public requests were delivered. After restarting the site all held work was delivered. No delivery lacked a receipt.
- 30 November 2026, the same drill with the grace period: for 30 seconds without the site, 21 confidential and 9 public requests were delivered on the last version read, none held, every delivery with a receipt. The trace read "version 3, read just now; latest read failed (fetch failed), using the last version read". The grace-period expiry is covered by `test_unreadable_terms_keep_the_last_decision_for_the_grace_period`.
- 30 November 2026, Sandbox instance killed mid-workload and restarted 5 seconds later: agents reported "Gateway unavailable", reconnected on their own and continued; afterwards no task was left running and every delivery had exactly one receipt. No request happened to be mid-delivery at the moment of the kill, so the live run did not exercise the never-resend path; the automated recovery test does.

## A real agent in Production (30 November 2026)

Claude Code 2.1.332, connected to `http://127.0.0.1:8001/mcp/` with the `claude-code` actor's token (headless, with a one-off MCP config), was asked in plain words to send `order_service.py` and the public HTTP client example for code review. It called Privora's tools and reported: the public example was delivered and reviewed with 0 findings; `order_service.py` (confidential) was not sent and is waiting for review because Anthropic's published terms state no retention commitment (`MISSING_RETENTION`). Anthropic's terms were left unapproved so the approve-and-release step can be shown live; that path is covered by `test_reviewer_can_attest_and_release`.

## Launcher

`start.cmd` was run on the development machine from a stopped stack, as a restart over a running stack, and with its output piped; `stop.cmd` stopped every component. Both workspaces answered through the dashboard proxy with the automatic local sign-in.

## Production terms

All Production providers are read from their live public websites. None is approved automatically.
