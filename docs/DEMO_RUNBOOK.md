# Demo runbook

About six minutes. Two parts: real providers in Production, then live enforcement in the Sandbox. Every step below was clicked through on 1 December 2026 against this branch (a copy of the stack on ports 3140–3143). The labels are the dashboard's own.

## Before you present (10 minutes before)

1. Close memory-heavy apps. Start Docker Desktop, or on a Mac without Docker, start Homebrew PostgreSQL and use `--no-docker` (below).
2. `git pull`, then `.\start.cmd` (Windows) or `./start.sh` (macOS); without Docker, `./start.sh --no-docker`. Wait for "Privora is running." Note the Policy Sandbox passcode it prints. Re-running the launcher over a running stack restarts it in about 15 seconds; it never stops another copy of Privora.
3. Connect Claude Code once: run the `claude mcp add ...` command the launcher printed, in any terminal. Check with `claude mcp list`.
4. Open http://127.0.0.1:3000 (Production) and, in a second tab, the Policy Sandbox site (https://127.0.0.1:8450, or the public site; accept the local certificate warning, sign in with the passcode).
5. Reset the Sandbox: `uv run python -m workspaces.sandbox.reset` (or the site's **Reset** page, `/reset`). Every service goes back to its original terms and nothing is left held.
6. In the dashboard, switch to **Northstar Sandbox** in the sidebar's workspace menu and confirm all nine services show **Approved** under Services: CodePilot, FinanceParse, SupportFlow, DocMind, TranslateX, MeetingIQ, VectorVault, MarketForge and VoiceForge.
7. Open `/qr` on the Policy Sandbox site and keep it in a tab: judges scan it to open the site on their phones.
8. If the Sandbox uses the public Policy Sandbox site (`POLICY_SITE_URL` in `secrets/policy-site.env`): check the **Keep the Policy Sandbox site awake** workflow ran green in the last 10 minutes (GitHub → Actions), or open the site once yourself to wake it. Give judges its address and passcode. Know the fallback below.
9. If the venue network is bad, run `.\start.cmd -SandboxOnly` (or `./start.sh --sandbox-only`) and present the Sandbox part only.

## Part 1: Production (real terms, about 2 minutes)

1. Production opens first. Point at the board: each provider's readings were taken from its own website, each with the exact sentence behind it (**Show the sentence** on the service page).
2. Select **Add a website**, type `mistral.ai`, and select **Find and track its terms**. Privora looks through the site and tracks its data processing addendum (`legal.mistral.ai/terms/data-processing-addendum`), saying why it chose it.
3. Type `zoom.us`. Privora isn't sure which page governs your data, so it tracks nothing and asks you to pick (it found a trust page and AI data terms). Say: "It never guesses which document governs your data."
4. Open **Services → Anthropic API**: the readings (*never used for training*; retention, sharing and human review *not stated*), and **Review and approve** for a reviewer with an enterprise agreement. Production approves a version automatically only if its published terms meet every requirement; Anthropic's public commercial terms don't state a retention period, so it **Needs review**.
5. On the same page, **Blast radius**: what this service has received, by terms version, and *Could be sent next* (the three confidential documents registered for Claude Code's workflows). Say: "This tells you your exposure before anything changes. It can't recall anything."
6. A real agent: in Claude Code, ask *"Use the privora tools to check whether the order service code and the public HTTP client example can go for code review, then send them and tell me what happened to each."* `check_transfer` answers `WOULD_WAIT` (reason `MISSING_RETENTION`) for the confidential file and `WOULD_SEND` for the public one; after `submit_task` the public file is delivered and reviewed, and the confidential one waits.
7. **Review and approve** with evidence (for example *"Our enterprise agreement limits retention to 30 days and excludes our data from training."*). The held file is delivered; ask Claude Code for its status and it reports the findings. Say plainly that until an API key is configured, Privora's local stand-in does the review, and every task says who handled it.

Afterwards, remove anything you added during the demo (Services → the provider → Remove) if you want the board back to the checked list.

## Part 2: Sandbox (live enforcement, about 4 minutes)

1. Switch to **Northstar Sandbox** and select **Start Privora** ("Starts the team's everyday work. Enforcement is always on."). Eight employees start sending real documents through the gateway; every card on the gate scene is a recorded request. The button becomes **Pause the organization**.
2. On the Policy Sandbox site, open **FinanceParse → Edit**, add *"We retain customer content for 365 days."* (or let a judge type their own), and publish.
3. Within a few seconds Priya's confidential invoices are held at the gate. Public work and every other service keep flowing.
4. Open **Policy changes**: "FinanceParse keeps your content for 365 days. The previous version said it keeps your content for 30 days", the sentence before and after, what happened to the work (held for FinanceParse, delivered to other services meanwhile), and **How Privora decided**, step by step. Below it, **Blast radius**: what FinanceParse received under the old terms, with an **Exposure list (CSV)**. **Review queue** lists every held request: nothing is lost.
5. On the site, select **Revert to the original terms**. The meaning matches the approved version, so the approval carries forward (`POLICY_APPROVAL_CARRIED_FORWARD`) and the held invoices are delivered within seconds.
6. If a judge writes something vague (*"We may keep some information for an extended period"*), Privora holds it as **unclear** rather than guessing. That is the designed outcome.
7. Voice data (optional): on **VoiceForge → Edit**, add *"We may use customer audio recordings and voice data to train and improve our AI models."* Rahul's recorded sales calls wait; Dev's public webinar recording is still delivered.
8. Optional, 30 seconds: **Privacy Autopilot** (sidebar). Load a sample, scan, and show what would be redacted or blocked. Say that it is a **preview**: the page says "Preview: not enforcing live traffic". Running it in the delivery path is phase 2, not approved.

## Between judges

Run `uv run python -m workspaces.sandbox.reset`. It publishes the original terms on the site, signs testers out, cancels held Sandbox requests with reason `SANDBOX_RESET`, and re-reads every service. The cancelled requests stay in **Requests** with that reason, so the previous judge's run is still in the history. `--site-only` or `--privora-only` do one half.

## Fallback: the public Policy Sandbox site is down or asleep (30 seconds)

Symptoms: the public site doesn't load on a judge's phone, or the dashboard's service shows a failed read. Privora keeps deciding on the last terms it read for 5 minutes in the Sandbox, so nothing breaks at once.

1. On the laptop, in the Privora folder, switch the Sandbox back to the local site and open it to the hotspot (about 10 seconds with `--sandbox-only`; checked on 1 December):

   ```bash
   sed -i '' 's/^POLICY_SITE_URL=/#POLICY_SITE_URL=/' secrets/policy-site.env    # macOS; keeps the URL for later
   PRIVORA_POLICY_SITE_LAN=1 ./start.sh --no-browser --sandbox-only
   ```

   Windows: open `secrets\policy-site.env`, put `#` before `POLICY_SITE_URL=`, then `$env:PRIVORA_POLICY_SITE_LAN = '1'; .\start.cmd -NoBrowser -SandboxOnly`.
2. Turn on the phone hotspot (or use the venue Wi-Fi) with the laptop on it. The launcher prints **On this network** with `https://<laptop address>:8450`. Give judges that address and the local passcode it printed. Their browsers warn about the certificate (it is made for 127.0.0.1); they continue past it. If macOS asks whether Python may accept incoming connections, allow it.
3. The Sandbox reads the local site again within one check (4 seconds); the services stay approved because the local site serves the same baseline terms. Edits judges made on the public site are not on the local one.
4. Afterwards, remove the `#` and re-run the launcher without `PRIVORA_POLICY_SITE_LAN` to go back to the public site and close the local site to the network.

No hotspot either: present from the laptop alone with the local site at https://127.0.0.1:8450.

## If something goes wrong

| Symptom | Fix |
| --- | --- |
| "Not connected" in the sidebar | Run the launcher again; it restarts everything in about 15 seconds |
| A port is in use | The launcher names the program and the folder it was started from. Close it, or `./stop.sh` / `.\stop.cmd` then start again. Another copy of Privora is never stopped for you |
| "Another ./start.sh is still starting Privora" | A launch is already running from this folder; wait for it |
| Docker isn't installed or won't start (macOS) | Start Homebrew PostgreSQL and run `./start.sh --no-docker` (default admin URL `postgresql://$USER@127.0.0.1:5432/postgres`; set `PRIVORA_DATABASE_ADMIN_URL` otherwise). This creates fresh databases there; the Docker database's history isn't copied |
| Production providers say "Can't read" | The venue network is blocking them; continue with the Sandbox |
| The public policy site is slow or down | The fallback above |
| Work stays held after a revert | Check the service's text on the site really matches the original; select Revert again, or reset the Sandbox |
| A judge's edit was refused with "Not published" | Judge sessions are on and someone else published first; their text is kept, so read the live terms and publish again |
| HTTP 429 "Too many sessions" | Each instance keeps 32 sign-ins for 8 hours; restart with the launcher |
| Anything else | `logs/<component>.log` names the error |

## Built but switched off

These are merged but off unless their setting is turned on, mostly because they wait for the product owner's approval (see `docs/ARCHITECTURE_DECISIONS.md`): the extended policy dimensions and rerouting to approved alternatives, Claude-suggested readings, per-judge sessions on the policy site, the event hub and automation tokens, the vendor-notice inbox, the "Ask Privora" voice agent and Slack buttons. Email, spoken alerts and Slack also need real accounts (SMTP, ElevenLabs, a Slack webhook). Don't demo a switched-off feature unless it was turned on and rehearsed.
