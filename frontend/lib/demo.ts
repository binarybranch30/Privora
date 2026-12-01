// Demonstration content for features Privora's backend does not have yet.
// Everything here is shown with a "Demo" tag and is never sent to, or read back from, Privora.
// Replace each block with a real endpoint when the backend grows the feature.

export const DEMO_NOTE = "Demo content: this feature isn't connected to Privora yet, so nothing here is saved or enforced.";

/** Connectors a future "Connect service" flow could offer. Privora today watches a provider's
 *  published terms (Integrations → Add a website); it does not hold OAuth connections. */
export const DEMO_CONNECTORS = [
  { id: "github", name: "GitHub", kind: "Code hosting", detail: "Repositories, pull requests, issues" },
  { id: "slack", name: "Slack", kind: "Messaging", detail: "Channels, messages, files" },
  { id: "google-drive", name: "Google Drive", kind: "File storage", detail: "Documents, sheets, folders" },
  { id: "notion", name: "Notion", kind: "Docs and wikis", detail: "Pages, databases" },
  { id: "jira", name: "Jira", kind: "Issue tracking", detail: "Projects, tickets, comments" },
  { id: "linear", name: "Linear", kind: "Issue tracking", detail: "Issues, cycles, projects" },
] as const;

/** Team members. Privora today has one administrator credential per workspace. */
export const DEMO_MEMBERS = [
  { name: "Naitik Srivastava", email: "owner@example.org", role: "Owner", last: "Now" },
  { name: "Aditi", email: "design@example.org", role: "Reviewer", last: "2 h ago" },
  { name: "Sarthak", email: "infra@example.org", role: "Administrator", last: "Yesterday" },
  { name: "Astitva", email: "quality@example.org", role: "Reviewer", last: "Yesterday" },
] as const;

/** Notification preferences. Privora today can post one webhook when a policy change holds work
 *  (LIVE_ALERT_WEBHOOK in the workspace env file); per-person preferences don't exist yet. */
export const DEMO_NOTIFICATIONS = [
  { id: "held", label: "A policy change holds work", detail: "Email and Slack", on: true },
  { id: "review", label: "A provider needs review", detail: "Email", on: true },
  { id: "unreadable", label: "A provider's terms can't be read", detail: "Email", on: false },
  { id: "rule", label: "Someone changes the rule", detail: "Email", on: true },
] as const;
