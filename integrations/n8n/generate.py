"""Generate the n8n workflow pack in integrations/n8n/*.json.

The JSON files are what you import into n8n; this script is how they are written, so the shared parts
(signature check, Config node, credentials by name, never a secret) stay identical across workflows.
Edit here and re-run from the repository root:  uv run python integrations/n8n/generate.py
"""
import json, uuid, pathlib

OUT = pathlib.Path("integrations/n8n")
NS = uuid.UUID("6b0f3c1e-5d2a-4c8e-9f11-7a0e2d3c4b5a")


def nid(flow, name):
    return str(uuid.uuid5(NS, f"{flow}/{name}"))


class Flow:
    def __init__(self, slug, name, tags):
        self.slug, self.name, self.tags = slug, name, tags
        self.nodes, self.conn = [], {}

    def node(self, name, type_, version, params, pos, **extra):
        node = {"parameters": params, "id": nid(self.slug, name), "name": name, "type": type_, "typeVersion": version,
                "position": list(pos)}
        node.update(extra)
        self.nodes.append(node)
        return name

    def link(self, src, dst, kind="main", out=0, index=0):
        outputs = self.conn.setdefault(src, {}).setdefault(kind, [])
        while len(outputs) <= out:
            outputs.append([])
        outputs[out].append({"node": dst, "type": kind, "index": index})

    def write(self):
        data = {"name": self.name, "nodes": self.nodes, "connections": self.conn, "active": False,
                "settings": {"executionOrder": "v1"}, "pinData": {},
                "meta": {"templateCredsSetupCompleted": False, "privora": "integrations/n8n/" + self.slug + ".md"},
                "tags": [{"name": tag} for tag in self.tags]}
        (OUT / f"{self.slug}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def verified_webhook(flow, path, config_fields, x=0, y=300):
    """Webhook -> Config -> HMAC -> IF signature -> Respond 200 / Respond 401. Returns the name of the 'valid' branch end."""
    flow.node("Privora event", "n8n-nodes-base.webhook", 2,
              {"httpMethod": "POST", "path": path, "responseMode": "responseNode", "options": {}}, (x, y), webhookId=nid(flow.slug, "webhook-id"))
    assignments = [{"id": nid(flow.slug, "cfg-" + key), "name": key, "value": value, "type": "string"} for key, value in config_fields.items()]
    flow.node("Config", "n8n-nodes-base.set", 3.4,
              {"assignments": {"assignments": assignments}, "includeOtherFields": True, "options": {}}, (x + 220, y),
              notes="Edit these values after importing. Keep the webhook secret identical to the one in LIVE_WEBHOOKS.")
    flow.node("Compute signature", "n8n-nodes-base.crypto", 1,
              {"action": "hmac", "type": "SHA256", "value": "={{ JSON.stringify($json.body) }}",
               "dataPropertyName": "expectedSignature", "secret": "={{ $json.webhookSecret }}", "encoding": "hex"}, (x + 440, y),
              notes="Privora signs the compact JSON body; re-serialising the parsed body gives the same bytes.")
    flow.node("Signature valid?", "n8n-nodes-base.if", 2,
              {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                              "conditions": [{"id": nid(flow.slug, "sig-cond"),
                                              "leftValue": "={{ $json.headers['x-privora-signature'] }}",
                                              "rightValue": "=sha256={{ $json.expectedSignature }}",
                                              "operator": {"type": "string", "operation": "equals"}}],
                              "combinator": "and"}, "options": {}}, (x + 660, y))
    flow.node("Accept", "n8n-nodes-base.respondToWebhook", 1.1,
              {"respondWith": "json", "responseBody": "={{ { \"received\": $json.body.id } }}", "options": {"responseCode": 200}}, (x + 880, y - 100))
    flow.node("Reject", "n8n-nodes-base.respondToWebhook", 1.1,
              {"respondWith": "text", "responseBody": "invalid signature", "options": {"responseCode": 401}}, (x + 880, y + 120))
    for a, b in [("Privora event", "Config"), ("Config", "Compute signature"), ("Compute signature", "Signature valid?")]:
        flow.link(a, b)
    flow.link("Signature valid?", "Accept", out=0)
    flow.link("Signature valid?", "Reject", out=1)
    return "Accept"


def if_type(flow, name, types, pos):
    return flow.node(name, "n8n-nodes-base.if", 2,
                     {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                                     "conditions": [{"id": nid(flow.slug, name + "-c"),
                                                     "leftValue": "={{ " + " || ".join(f"$json.body.type === '{t}'" for t in types) + " }}",
                                                     "rightValue": "", "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                                     "combinator": "and"}, "options": {}}, pos)


def code(flow, name, js, pos, **extra):
    return flow.node(name, "n8n-nodes-base.code", 2, {"jsCode": js.strip() + "\n"}, pos, **extra)


def http_get(flow, name, path, cred, pos, **extra):
    return flow.node(name, "n8n-nodes-base.httpRequest", 4.2,
                     {"url": "={{ $('Config').first().json.privoraUrl }}" + path, "authentication": "genericCredentialType",
                      "genericAuthType": "httpHeaderAuth", "options": {}}, pos,
                     credentials={"httpHeaderAuth": {"id": "", "name": cred}}, **extra)


SECRET = "REPLACE_WITH_THE_SECRET_FROM_LIVE_WEBHOOKS"

# ---------------------------------------------------------------- 1. policy change -> chat
FORMAT_CHAT = r"""
// Turn a Privora event into a chat message with the clause diff and an "Open in Privora" button.
// Uses only the event's own fields: ids, names, counts, policy quotes and the dashboard link.
const out = [];
for (const item of $input.all()) {
  const e = item.json.body;
  const d = e.data || {};
  const name = (d.service || d.provider || {}).name || 'A provider';
  const lines = [];
  if (e.type === 'policy.changed') {
    lines.push(`*${name} changed its terms* (version ${d.change && d.change.version != null ? d.change.version : '?'})`);
    for (const c of d.what_changed || []) {
      lines.push(`• *${c.topic}*: ~${c.before}~ → *${c.after}*`);
      if (c.quotes && c.quotes.length) lines.push(`> ${c.quotes[0]}`);
    }
    lines.push(d.status === 'APPROVED'
      ? 'The new terms still meet your rule.'
      : `Confidential work to ${name} now waits for review. Held right now: ${d.held_tasks || 0}.`);
  } else if (e.type === 'work.held') {
    lines.push(`*Privora is holding ${d.held_tasks} confidential task${d.held_tasks === 1 ? '' : 's'} for ${name}.*`);
    for (const c of (d.change && d.change.what_changed) || []) lines.push(`• *${c.topic}*: ~${c.before}~ → *${c.after}*`);
  } else {
    lines.push(d.text || e.type);
  }
  const text = lines.join('\n');
  const blocks = [{ type: 'section', text: { type: 'mrkdwn', text } }];
  if (e.link) {
    blocks.push({ type: 'actions', elements: [{ type: 'button', text: { type: 'plain_text', text: 'Open in Privora' }, url: e.link }] });
  }
  out.push({ json: { text, blocks, link: e.link, type: e.type, eventId: e.id } });
}
return out;
"""
f = Flow("01-policy-change-to-chat", "Privora · policy change to Slack, Teams or Discord", ["privora", "alerts"])
verified_webhook(f, "privora-chat", {"webhookSecret": SECRET, "slackChannel": "#privora-alerts", "chatWebhookUrl": ""})
code(f, "Format message", FORMAT_CHAT, (1100, 200))
f.node("Post to Slack", "n8n-nodes-base.slack", 2.2,
       {"select": "channel", "channelId": {"__rl": True, "value": "={{ $('Config').first().json.slackChannel }}", "mode": "name"},
        "messageType": "block", "blocksUi": "={{ JSON.stringify({ blocks: $json.blocks }) }}", "text": "={{ $json.text }}",
        "otherOptions": {}}, (1320, 100), credentials={"slackApi": {"id": "", "name": "Slack bot"}})
f.node("Post to Teams or Discord", "n8n-nodes-base.httpRequest", 4.2,
       {"method": "POST", "url": "={{ $('Config').first().json.chatWebhookUrl }}", "sendBody": True, "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify({ text: $json.text + '\\n' + ($json.link || ''), content: $json.text + '\\n' + ($json.link || '') }) }}",
        "options": {}}, (1320, 300), disabled=True,
       notes="Optional: enable and set chatWebhookUrl in Config to a Teams or Discord incoming webhook.")
f.link("Accept", "Format message")
f.link("Format message", "Post to Slack")
f.link("Format message", "Post to Teams or Discord")
f.write()

# ---------------------------------------------------------------- 2. review needed -> Linear ticket, closed on approval
PLAN_TICKET = r"""
// review.needed opens one ticket per service; review.approved closes it. The open ticket id per service
// is kept in this workflow's static data (it persists between production executions).
const state = $getWorkflowStaticData('global');
state.open = state.open || {};
const out = [];
for (const item of $input.all()) {
  const e = item.json.body;
  const d = e.data || {};
  const service = d.service || {};
  if (e.type === 'review.needed') {
    if (state.open[service.id]) { out.push({ json: { action: 'skip', serviceId: service.id } }); continue; }
    out.push({ json: {
      action: 'create', serviceId: service.id,
      title: `Review ${service.name}'s terms (version ${d.version})`,
      description: [d.text, d.requested_by ? `Requested by: ${d.requested_by}` : null, d.note ? `Note: ${d.note}` : null,
                    e.link ? `Open in Privora: ${e.link}` : null, `Privora event ${e.id}`].filter(Boolean).join('\n\n'),
    } });
  } else if (e.type === 'review.approved') {
    const issueId = state.open[service.id];
    out.push({ json: { action: issueId ? 'close' : 'skip', serviceId: service.id, issueId: issueId || null } });
  } else {
    out.push({ json: { action: 'skip', serviceId: service.id || null } });
  }
}
return out;
"""
REMEMBER = r"""
// Remember the ticket Linear just created for this service.
const state = $getWorkflowStaticData('global');
state.open = state.open || {};
const planned = $('Create?').all(0);       // the "create" plans, in the order Linear received them
return $input.all().map((item, i) => {
  const serviceId = planned[i] ? planned[i].json.serviceId : null;
  if (serviceId && item.json.id) state.open[serviceId] = item.json.id;
  return { json: { serviceId, issueId: item.json.id || null } };
});
"""
FORGET = r"""
// The review was approved and the ticket closed: forget it so the next review.needed opens a new one.
const state = $getWorkflowStaticData('global');
state.open = state.open || {};
for (const item of $('Plan').all()) if (item.json.action === 'close') delete state.open[item.json.serviceId];
return $input.all();
"""
f = Flow("02-review-ticket", "Privora · review needed to a Linear (or Jira) ticket", ["privora", "tickets"])
verified_webhook(f, "privora-tickets", {"webhookSecret": SECRET, "linearTeamId": "REPLACE_WITH_LINEAR_TEAM_ID",
                                        "linearDoneStateId": "REPLACE_WITH_LINEAR_DONE_STATE_ID"})
code(f, "Plan", PLAN_TICKET, (1100, 200))
f.node("Create?", "n8n-nodes-base.if", 2,
       {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                       "conditions": [{"id": nid(f.slug, "create-c"), "leftValue": "={{ $json.action }}", "rightValue": "create",
                                       "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"}, "options": {}},
       (1320, 100))
f.node("Close?", "n8n-nodes-base.if", 2,
       {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                       "conditions": [{"id": nid(f.slug, "close-c"), "leftValue": "={{ $json.action }}", "rightValue": "close",
                                       "operator": {"type": "string", "operation": "equals"}}], "combinator": "and"}, "options": {}},
       (1320, 320))
f.node("Create Linear issue", "n8n-nodes-base.linear", 1,
       {"resource": "issue", "operation": "create", "teamId": "={{ $('Config').first().json.linearTeamId }}",
        "title": "={{ $json.title }}", "additionalFields": {"description": "={{ $json.description }}", "priorityId": 2}},
       (1540, 60), credentials={"linearApi": {"id": "", "name": "Linear"}})
code(f, "Remember ticket", REMEMBER, (1760, 60))
f.node("Close Linear issue", "n8n-nodes-base.linear", 1,
       {"resource": "issue", "operation": "update", "issueId": "={{ $json.issueId }}",
        "updateFields": {"stateId": "={{ $('Config').first().json.linearDoneStateId }}"}},
       (1540, 320), credentials={"linearApi": {"id": "", "name": "Linear"}})
code(f, "Forget ticket", FORGET, (1760, 320))
f.link("Accept", "Plan")
f.link("Plan", "Create?")
f.link("Plan", "Close?")
f.link("Create?", "Create Linear issue", out=0)
f.link("Create Linear issue", "Remember ticket")
f.link("Close?", "Close Linear issue", out=0)
f.link("Close Linear issue", "Forget ticket")
f.write()

# ---------------------------------------------------------------- 3. audit mirror -> Google Sheets
FLATTEN = r"""
// One spreadsheet row per Privora event. Only the event's own fields: no document ever reaches this workflow.
return $input.all().map(item => {
  const e = item.json.body;
  const d = e.data || {};
  const who = d.service || d.provider || {};
  return { json: {
    event_id: e.id, at: e.at, workspace: e.workspace, type: e.type,
    service_id: who.id || '', service: who.name || '',
    version: d.version != null ? d.version : (d.change && d.change.version != null ? d.change.version : ''),
    change_id: d.change_id != null ? d.change_id : (d.change && d.change.id != null ? d.change.id : ''),
    held: d.held_tasks != null ? d.held_tasks : '', released: d.released != null ? d.released : '',
    blocked: d.blocked != null ? d.blocked : '', reason: d.reason || '', summary: d.text || '', link: e.link || '',
  } };
});
"""
f = Flow("03-audit-mirror-sheets", "Privora · audit mirror to Google Sheets", ["privora", "audit"])
verified_webhook(f, "privora-audit", {"webhookSecret": SECRET,
                                      "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/REPLACE_WITH_SHEET_ID/edit"})
code(f, "One row per event", FLATTEN, (1100, 200))
f.node("Append row", "n8n-nodes-base.googleSheets", 4.5,
       {"operation": "append",
        "documentId": {"__rl": True, "value": "={{ $('Config').first().json.spreadsheetUrl }}", "mode": "url"},
        "sheetName": {"__rl": True, "value": "Privora audit", "mode": "name"},
        "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": [], "schema": []},
        "options": {}}, (1320, 200), credentials={"googleSheetsOAuth2Api": {"id": "", "name": "Google Sheets"}})
f.link("Accept", "One row per event")
f.link("One row per event", "Append row")
f.write()

# ---------------------------------------------------------------- 4. daily digest email
DIGEST = r"""
// Build the 9:00 digest from Privora's dashboard API (read-scoped token). Counts, names and dates only.
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const overview = $('Get overview').first().json;
const changes = $('Get changes').all().map(i => i.json).filter(c => c && c.id != null);
const upcomingItem = $('Get upcoming notices').first();
const upcoming = (upcomingItem && upcomingItem.json && upcomingItem.json.upcoming) || [];
const since = Date.now() - 24 * 3600 * 1000;
const recent = changes.filter(c => c.observed_at && Date.parse(c.observed_at) >= since && c.previous_version != null);
const approvedNow = recent.filter(c => c.enforcement === 'APPROVED');
const counts = overview.counts_24h || {};
const dash = $('Config').first().json.dashboardUrl;
const ws = (overview.workspace || {}).id || '';
const rows = recent.map(c => `<li><b>${esc(c.service)}</b> version ${esc(c.version)}: ${esc(c.relevance)}, ${c.enforcement === 'APPROVED' ? 'still approved' : 'needs review'}${c.held ? `, ${c.held} held` : ''}</li>`).join('');
const soon = upcoming.map(u => `<li>${esc(u.summary)} (${esc(u.days_until)} days)</li>`).join('');
const html = `<h2>Privora daily digest · ${esc((overview.workspace || {}).name || ws)}</h2>
<p><b>${overview.waiting || 0}</b> confidential task(s) are held right now.
In the last 24 hours: ${counts.DELIVERED || 0} delivered, ${counts.WAITING_POLICY || 0} held, ${counts.BLOCKED || 0} blocked.</p>
<h3>What changed (${recent.length})</h3><ul>${rows || '<li>No provider changed its terms.</li>'}</ul>
<h3>Approved (${approvedNow.length})</h3><ul>${approvedNow.map(c => `<li>${esc(c.service)} version ${esc(c.version)}</li>`).join('') || '<li>None.</li>'}</ul>
<h3>Announced changes</h3><ul>${soon || '<li>None announced.</li>'}</ul>
<p><a href="${esc(dash)}/#/${esc(ws)}/changes">Open Privora</a></p>`;
return [{ json: { subject: `Privora: ${overview.waiting || 0} held, ${recent.length} change(s) in 24 h`, html } }];
"""
f = Flow("04-daily-digest-email", "Privora · daily digest email at 9:00", ["privora", "digest"])
f.node("Every day at 9:00", "n8n-nodes-base.scheduleTrigger", 1.2,
       {"rule": {"interval": [{"field": "cronExpression", "expression": "0 9 * * *"}]}}, (0, 300))
f.node("Config", "n8n-nodes-base.set", 3.4,
       {"assignments": {"assignments": [
           {"id": nid(f.slug, "u"), "name": "privoraUrl", "value": "http://127.0.0.1:8002", "type": "string"},
           {"id": nid(f.slug, "d"), "name": "dashboardUrl", "value": "http://127.0.0.1:3000", "type": "string"},
           {"id": nid(f.slug, "t"), "name": "to", "value": "privacy-team@example.com", "type": "string"},
           {"id": nid(f.slug, "f"), "name": "from", "value": "privora@example.com", "type": "string"}]},
        "options": {}}, (220, 300))
http_get(f, "Get overview", "/api/overview", "Privora read token", (440, 300))
http_get(f, "Get changes", "/api/changes?limit=50", "Privora read token", (660, 300))
http_get(f, "Get upcoming notices", "/api/notices/upcoming", "Privora read token", (880, 300), onError="continueRegularOutput",
         notes="Returns 404 when the vendor-notice inbox is off; the digest then says none were announced.")
code(f, "Compose digest", DIGEST, (1100, 300), executeOnce=True)
f.node("Send email", "n8n-nodes-base.emailSend", 2.1,
       {"fromEmail": "={{ $('Config').first().json.from }}", "toEmail": "={{ $('Config').first().json.to }}",
        "subject": "={{ $json.subject }}", "emailFormat": "html", "html": "={{ $json.html }}", "options": {}},
       (1320, 300), credentials={"smtp": {"id": "", "name": "SMTP"}})
for a, b in [("Every day at 9:00", "Config"), ("Config", "Get overview"), ("Get overview", "Get changes"),
             ("Get changes", "Get upcoming notices"), ("Get upcoming notices", "Compose digest"), ("Compose digest", "Send email")]:
    f.link(a, b)
f.nodes[3]["executeOnce"] = True   # Get changes: once, not once per overview item
f.nodes[4]["executeOnce"] = True
f.write()

# ---------------------------------------------------------------- 5. escalation
INCIDENT = r"""
// A short incident for the on-call person: what is blocked or held, and where to look.
return $input.all().map(item => {
  const e = $('Privora event').first().json.body;
  const d = e.data || {};
  const who = (d.provider || d.service || {}).name || 'a provider';
  const waiting = item.json.waiting;
  const title = e.type === 'work.blocked'
    ? `Privora blocked ${d.blocked} task(s) for ${who}`
    : `Privora is still holding ${waiting} confidential task(s) after 10 minutes`;
  return { json: { title, details: [d.text, e.link ? `Open in Privora: ${e.link}` : null, `Event ${e.id}`].filter(Boolean).join('\n') } };
});
"""
f = Flow("05-escalation", "Privora · escalate blocked or long-held work to PagerDuty (or SMS)", ["privora", "on-call"])
verified_webhook(f, "privora-escalation", {"webhookSecret": SECRET, "privoraUrl": "http://127.0.0.1:8002", "heldThreshold": "20",
                                           "pagerDutyServiceId": "REPLACE_WITH_PAGERDUTY_SERVICE_ID",
                                           "pagerDutyFrom": "oncall@example.com", "smsFrom": "+15550000000", "smsTo": "+15550000001"})
if_type(f, "Blocked?", ["work.blocked"], (1100, 200))
f.node("Wait 10 minutes", "n8n-nodes-base.wait", 1.1, {"amount": 10, "unit": "minutes"}, (1320, 320), webhookId=nid(f.slug, "wait"))
http_get(f, "Held now", "/api/overview", "Privora read token", (1540, 320))
f.node("Still over the threshold?", "n8n-nodes-base.if", 2,
       {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                       "conditions": [{"id": nid(f.slug, "thr"), "leftValue": "={{ $json.waiting }}",
                                       "rightValue": "={{ Number($('Config').first().json.heldThreshold) }}",
                                       "operator": {"type": "number", "operation": "gt"}}], "combinator": "and"}, "options": {}},
       (1760, 320))
code(f, "Describe incident", INCIDENT, (1980, 200))
f.node("PagerDuty incident", "n8n-nodes-base.pagerDuty", 1,
       {"resource": "incident", "operation": "create", "title": "={{ $json.title }}",
        "serviceId": "={{ $('Config').first().json.pagerDutyServiceId }}", "email": "={{ $('Config').first().json.pagerDutyFrom }}",
        "additionalFields": {"details": "={{ $json.details }}"}}, (2200, 100), credentials={"pagerDutyApi": {"id": "", "name": "PagerDuty"}})
f.node("SMS via Twilio", "n8n-nodes-base.twilio", 1,
       {"operation": "send", "from": "={{ $('Config').first().json.smsFrom }}", "to": "={{ $('Config').first().json.smsTo }}",
        "message": "={{ $json.title }}"}, (2200, 300), disabled=True, credentials={"twilioApi": {"id": "", "name": "Twilio"}},
       notes="Optional: enable for SMS instead of (or as well as) PagerDuty.")
f.link("Accept", "Blocked?")
f.link("Blocked?", "Describe incident", out=0)
f.link("Blocked?", "Wait 10 minutes", out=1)
f.link("Wait 10 minutes", "Held now")
f.link("Held now", "Still over the threshold?")
f.link("Still over the threshold?", "Describe incident", out=0)
f.link("Describe incident", "PagerDuty incident")
f.link("Describe incident", "SMS via Twilio")
f.write()

# ---------------------------------------------------------------- 6. vendor-notice inbox
SHAPE = r"""
// Shape a Gmail message as a Privora notice. Privora decides nothing from it: it re-reads the provider's
// configured terms and previews linked terms on the provider's own domain only.
return $input.all().map(item => {
  const m = item.json;
  const from = (m.from && m.from.value && m.from.value[0] && m.from.value[0].address) || (m.from && m.from.text) || m.from || '';
  return { json: { notice: {
    sender: String(from).slice(0, 320),
    subject: String(m.subject || '').slice(0, 300),
    body: String(m.text || m.textPlain || m.snippet || '').slice(0, 100000),
    html: String(m.html || m.textHtml || '').slice(0, 300000),
    received_at: m.date ? new Date(m.date).toISOString() : null,
    message_id: String(m.messageId || m.headers?.['message-id'] || m.id || '').slice(0, 200) || null,
  } } };
});
"""
f = Flow("06-vendor-notice-inbox", "Privora · vendor-notice inbox (Gmail to Privora)", ["privora", "notices"])
f.node("Privacy notice emails", "n8n-nodes-base.gmailTrigger", 1.2,
       {"pollTimes": {"item": [{"mode": "everyMinute"}]}, "simple": False,
        "filters": {"q": "subject:(privacy OR terms OR \"data processing\" OR DPA OR subprocessor)", "includeSpamTrash": False},
        "options": {}}, (0, 300), credentials={"gmailOAuth2": {"id": "", "name": "Gmail"}})
f.node("Config", "n8n-nodes-base.set", 3.4,
       {"assignments": {"assignments": [{"id": nid(f.slug, "u"), "name": "privoraUrl", "value": "http://127.0.0.1:8002", "type": "string"}]},
        "includeOtherFields": True, "options": {}}, (220, 300))
code(f, "Shape notice", SHAPE, (440, 300))
f.node("Send to Privora", "n8n-nodes-base.httpRequest", 4.2,
       {"method": "POST", "url": "={{ $('Config').first().json.privoraUrl }}/api/notices",
        "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
        "sendBody": True, "specifyBody": "json", "jsonBody": "={{ JSON.stringify($json.notice) }}", "options": {}},
       (660, 300), credentials={"httpHeaderAuth": {"id": "", "name": "Privora notice token"}},
       notes="Token scope: refresh. Privora answers with what it matched, the effective date and the preview outcome.")
f.link("Privacy notice emails", "Config")
f.link("Config", "Shape notice")
f.link("Shape notice", "Send to Privora")
f.write()

# ---------------------------------------------------------------- 7. n8n AI agent governed by Privora (MCP)
SYSTEM = ("You are a document assistant. You may only send documents to outside services through the Privora tools. "
          "Call list_my_workflows to see which workflows and documents you may use, check_transfer to ask what Privora "
          "would decide, and submit_task to send. Privora decides; you don't. If a task is WAITING_POLICY, tell the user "
          "it is held by Privora and why (quote the reason), and do not try another route. Never claim a held task was delivered.")
f = Flow("07-ai-agent-through-privora", "Privora · n8n AI agent that sends work through Privora's MCP gate", ["privora", "mcp", "agent"])
f.node("When chat message received", "@n8n/n8n-nodes-langchain.chatTrigger", 1.1, {"options": {}}, (0, 300),
       webhookId=nid(f.slug, "chat"))
f.node("AI Agent", "@n8n/n8n-nodes-langchain.agent", 1.7, {"options": {"systemMessage": SYSTEM}}, (260, 300))
f.node("Anthropic Chat Model", "@n8n/n8n-nodes-langchain.lmChatAnthropic", 1.3,
       {"model": {"__rl": True, "mode": "list", "value": "claude-sonnet-5-5", "cachedResultName": "Claude Sonnet 5.5"}, "options": {}},
       (120, 520), credentials={"anthropicApi": {"id": "", "name": "Anthropic"}})
f.node("Conversation memory", "@n8n/n8n-nodes-langchain.memoryBufferWindow", 1.3, {"contextWindowLength": 10}, (300, 520))
f.node("Privora MCP", "@n8n/n8n-nodes-langchain.mcpClientTool", 1.1,
       {"endpointUrl": "http://127.0.0.1:8002/mcp/", "serverTransport": "httpStreamable", "authentication": "bearerAuth",
        "include": "all", "options": {}}, (480, 520), credentials={"httpBearerAuth": {"id": "", "name": "Privora actor token"}},
       notes="Bearer = one actor's token from secrets/<workspace>-actors.env. Privora's MCP endpoint accepts only Host 127.0.0.1/localhost.")
f.link("When chat message received", "AI Agent")
f.link("Anthropic Chat Model", "AI Agent", kind="ai_languageModel")
f.link("Conversation memory", "AI Agent", kind="ai_memory")
f.link("Privora MCP", "AI Agent", kind="ai_tool")
f.write()
print("written", sorted(p.name for p in OUT.glob("*.json")))
