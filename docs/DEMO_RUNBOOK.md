# Demo runbook

About six minutes. Two parts: real providers in Production, then live enforcement in the Sandbox.

## Before you present (10 minutes before)

1. Close memory-heavy apps. Start Docker Desktop.
2. `git pull`, then `.\start.cmd`. Wait for "Privora is running." Note the Policy Sandbox passcode it prints.
3. Open http://127.0.0.1:3000 (Production) and, in a second tab, https://127.0.0.1:8450 (accept the certificate warning, sign in with the passcode).
4. On the Policy Sandbox site, select **Revert to the original terms** for every service you'll edit, so every Sandbox provider is approved.
5. In the dashboard, switch to **Northstar Sandbox** and confirm all four services show **Approved** under Services.
6. Have a fallback: if the venue network is bad, run `.\start.cmd -SandboxOnly` and present the Sandbox part only.

## Part 1: Production (real terms, about 2 minutes)

1. Production opens first. Point at the board: real providers, each reading taken from the provider's own website, with the exact sentence behind it.
2. Select **Add a website**, type `mistral.ai`, and select **Find and track its terms**. Privora looks through the site and tracks its Data Processing Addendum, saying why it chose it.
3. Type `zoom.us`. Privora isn't sure which page is the policy, so it tracks nothing and asks. Say: "It never guesses which document governs your data."
4. Open one provider in **Services**: the readings, the sentence for each, and "Review and approve" for a reviewer with an enterprise agreement. Nothing in Production is approved automatically.

Afterwards, remove anything you added during the demo (Services → Remove) if you want the board back to the checked list.

## Part 2: Sandbox (live enforcement, about 4 minutes)

1. Switch to **Northstar Sandbox** and select **Start Privora**. Eight employees start sending real documents through the gateway; every dot is a real request.
2. On the Policy Sandbox site, open **FinanceParse → Edit**, add *"We retain customer content for 365 days."* (or let a judge type their own), and publish.
3. Within a few seconds Priya's confidential invoices park at the gate in amber. Public work and every other service keep flowing.
4. Open **Policy changes**: the sentence before and after, the rule it breaks, who is affected, and the decision trace. **Review queue** shows the held work, nothing lost.
5. On the site, select **Revert to the original terms**. The meaning matches the approved version, so the approval carries forward and the held invoices are delivered.
6. If a judge writes something vague (*"We may keep some information for an extended period"*), Privora holds it as **unclear** rather than guessing. That is the designed outcome.

## If something goes wrong

| Symptom | Fix |
| --- | --- |
| "Not connected" in the sidebar | Run `.\start.cmd` again; it restarts everything in about 20 seconds |
| A port is in use | Close the app it names, or run `.\stop.cmd` then `.\start.cmd` |
| Production providers say "Can't read" | The venue network is blocking them; continue with the Sandbox |
| Work stays held after a revert | Check the service's text on the site really matches the original; select Revert again |
| Anything else | `logs\<component>.log` names the error |
