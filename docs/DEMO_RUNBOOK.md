# Demo runbook

About six minutes. Two parts: real providers in Production, then live enforcement in the Sandbox.

## Before you present (10 minutes before)

1. Close memory-heavy apps. Start Docker Desktop.
2. `git pull`, then `.\start.cmd` (Windows) or `./start.sh` (macOS). Wait for "Privora is running." Note the Policy Sandbox passcode it prints.
3. Connect Claude Code once: run the `claude mcp add ...` command the launcher printed, in any terminal. Check with `claude mcp list`.
4. Open http://127.0.0.1:3000 (Production) and, in a second tab, https://127.0.0.1:8450 (accept the certificate warning, sign in with the passcode).
5. Reset the Sandbox: `uv run python -m workspaces.sandbox.reset` (or the site's **Reset** page, `/reset`). Every service goes back to its original terms and nothing is left held.
6. In the dashboard, switch to **Northstar Sandbox** and confirm all nine services show **Approved** under Services: CodePilot, FinanceParse, SupportFlow, DocMind, TranslateX, MeetingIQ, VectorVault, MarketForge and VoiceForge.
7. Open `/qr` on the Policy Sandbox site and keep it in a tab: judges scan it to open the site on their phones.
8. If the Sandbox uses the public Policy Sandbox site (`POLICY_SITE_URL` in `secrets/policy-site.env`), open it once to wake it up; give judges its address and passcode. If the venue internet fails, delete that line and run the launcher again to switch to the local site.
9. Have a fallback: if the venue network is bad, run `.\start.cmd -SandboxOnly` (or `./start.sh --sandbox-only`) and present the Sandbox part only.

## Part 1: Production (real terms, about 2 minutes)

1. Production opens first. Point at the board: real providers, each reading taken from the provider's own website, with the exact sentence behind it.
2. Select **Add a website**, type `mistral.ai`, and select **Find and track its terms**. Privora looks through the site and tracks its Data Processing Addendum, saying why it chose it.
3. Type `zoom.us`. Privora isn't sure which page is the policy, so it tracks nothing and asks. Say: "It never guesses which document governs your data."
4. Open one provider in **Services**: the readings, the sentence for each, and "Review and approve" for a reviewer with an enterprise agreement. Production approves a version automatically only if its published terms meet every requirement; none of these real pages does, because each leaves at least one topic unstated.
5. A real agent: in Claude Code, ask *"Use the privora tools to send the order service code and the public HTTP client example for code review, then tell me what happened to each."* The public file is delivered and reviewed; the confidential one waits, because Anthropic's published terms state no retention commitment.
6. In the dashboard open **Services → Anthropic API → Review and approve**, and write the evidence (for example *"Our enterprise agreement limits retention to 30 days and excludes our data from training."*). The held file is delivered: ask Claude Code for its status and it reports the findings (a hard-coded key and a SQL injection). Say plainly that until an API key is configured, Privora's local stand-in does the review.

Afterwards, remove anything you added during the demo (Services → Remove) if you want the board back to the checked list.

## Part 2: Sandbox (live enforcement, about 4 minutes)

1. Switch to **Northstar Sandbox** and select **Start Privora**. Eight employees start sending real documents through the gateway; every dot is a real request.
2. On the Policy Sandbox site, open **FinanceParse → Edit**, add *"We retain customer content for 365 days."* (or let a judge type their own), and publish.
3. Within a few seconds Priya's confidential invoices park at the gate in amber. Public work and every other service keep flowing.
4. Open **Policy changes**: the sentence before and after, the rule it breaks, who is affected, and the decision trace. **Review queue** shows the held work, nothing lost.
5. On the site, select **Revert to the original terms**. The meaning matches the approved version, so the approval carries forward and the held invoices are delivered.
6. If a judge writes something vague (*"We may keep some information for an extended period"*), Privora holds it as **unclear** rather than guessing. That is the designed outcome.
7. Voice data (optional): on **VoiceForge → Edit**, add *"We may use customer audio recordings and voice data to train and improve our AI models."* Rahul's recorded sales calls wait; Dev's public webinar recording is still delivered. Note: the reader doesn't yet treat "recordings" or "transcripts" as customer data on their own, so phrase voice edits with "data" or "customer content".

## Between judges

Run `uv run python -m workspaces.sandbox.reset`. It publishes the original terms on the site, signs testers out, cancels held Sandbox requests with reason `SANDBOX_RESET`, and re-reads every service. The cancelled requests stay in **Requests** with that reason, so the previous judge's run is still in the history. `--site-only` or `--privora-only` do one half.

## If something goes wrong

| Symptom | Fix |
| --- | --- |
| "Not connected" in the sidebar | Run `.\start.cmd` again; it restarts everything in about 20 seconds |
| A port is in use | Close the app it names, or run `.\stop.cmd` then `.\start.cmd` |
| Production providers say "Can't read" | The venue network is blocking them; continue with the Sandbox |
| Work stays held after a revert | Check the service's text on the site really matches the original; select Revert again, or reset the Sandbox |
| A judge's edit was refused with "Not published" | Judge sessions are on and someone else published first; their text is kept, so read the live terms and publish again |
| Anything else | `logs\<component>.log` names the error |
