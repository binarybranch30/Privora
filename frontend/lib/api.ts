// Typed client for one Privora workspace instance. Requests go through the Next.js
// rewrite /api/ws/<workspace>/* to that workspace's own backend.

export type Workspace = { id: string; label: string };

export const WORKSPACES: Workspace[] = (process.env.NEXT_PUBLIC_PRIVORA_WORKSPACES ?? "production:Production,sandbox:Northstar Sandbox")
  .split(",").map(item => item.split(":")).filter(parts => parts[0]).map(([id, label]) => ({ id: id.trim(), label: (label ?? id).trim() }));

export const LOCAL_SESSION = process.env.NEXT_PUBLIC_PRIVORA_LOCAL_SESSION === "1";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function api<T>(workspace: string, path: string, init?: { method?: string; body?: unknown; signal?: AbortSignal }): Promise<T> {
  const method = init?.method ?? (init?.body === undefined ? "GET" : "POST");
  const response = await fetch(`/api/ws/${workspace}/${path}`, {
    method, cache: "no-store", signal: init?.signal,
    headers: method === "GET" ? undefined : { "Content-Type": "application/json", "X-Privora-Live": "1" },
    body: init?.body === undefined ? undefined : JSON.stringify(init.body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const detail = typeof payload?.detail === "string" ? payload.detail : response.status === 502 || response.status === 500
      ? "This workspace's service isn't reachable." : `Request failed (${response.status}).`;
    throw new ApiError(detail, response.status);
  }
  return response.json() as Promise<T>;
}

export async function openLocalSession(workspace: string) {
  const response = await fetch(`/api/local-session/${workspace}`, { method: "POST", headers: { "X-Privora-Local-Session": "1" } });
  return response.ok;
}

export type DimensionState = {
  dimension: "training" | "retention" | "sharing" | "human_review";
  label: string; status: "RESOLVED" | "AMBIGUOUS" | "MISSING"; value: string | null; text: string;
  quotes: string[]; ambiguous: string[]; check?: "PASS" | "FAIL" | "AMBIGUOUS" | "MISSING" | null;
};

export type Provider = {
  id: string; name: string; kind: string; category: string; description: string; processors: string[]; added?: boolean;
  policy_url: string | null; fetch_status: string; last_checked: string | null; last_attempt: string | null;
  status: string; reason: string; approval_origin: string | null; current_version: number | null; approved_version: number | null;
  dimensions: DimensionState[]; tasks: Record<string, number>;
  /** Readings of the extended topics (residency, secondary use, ...). `enforced` when the current rule version checks it. */
  extended_dimensions?: ExtendedDimensionState[];
};

export type ExtendedDimensionState = Omit<DimensionState, "dimension"> & { dimension: string; enforced: boolean };

export type DimensionChange = { dimension: DimensionState["dimension"]; before: Pick<DimensionState, "status" | "value" | "quotes" | "ambiguous"> | null;
  after: Pick<DimensionState, "status" | "value" | "quotes" | "ambiguous"> };

export type ChangeBrief = {
  id: number; service_id: string; service: string; observed_at: string; relevance: string | null; enforcement: string;
  reason: string; carried_forward: boolean | null; version: number | null; previous_version: number | null;
  dimensions: DimensionChange[]; held: number; is_current: boolean; service_status: string | null;
};

export type Actor = { id: string; name: string; department: string; title: string;
  workflows: { id: string; name: string; provider: string }[]; tasks: Record<string, number> };

export type Overview = {
  workspace: { id: string; name: string; environment: "production" | "sandbox"; auto_authorize: boolean; check_seconds: number };
  counts: Record<string, number>; counts_24h: Record<string, number>;
  providers: Provider[]; actors: Actor[];
  workload: { active: boolean; session_id: string | null; started_at: string | null; rate_per_min: number | null };
  latest_change: ChangeBrief | null; waiting: number;
  /** Held work moved to a pre-approved alternative in the last 24 hours. Missing on older servers. */
  rerouted_24h?: number;
};

export type Receipt = { received_at: string; byte_count: number | null; processor: string | null; receiver: string | null; result: Record<string, unknown> | null };

export type Task = {
  id: string; client_task_id: string; status: string; decision: string | null; reason: string | null;
  actor: { id: string; name: string; department: string };
  workflow: { id: string; name: string; operation: string };
  resource: { id: string; title: string; classification: "PUBLIC" | "CONFIDENTIAL" };
  provider: { id: string; name: string };
  policy_version: number | null; rule_version: number | null; policy_change_id: number | null; attempts: number;
  created_at: string; updated_at: string; expires_at: string | null; delivered_at: string | null; receipt: Receipt | null;
  /** "REDACTED" when a redacted copy was sent after the task waited past its hold limit. */
  fallback?: string | null;
  /** Set only while the task is held (WAITING_POLICY): when the wait began and the workflow's hold limit. */
  hold?: TaskHold | null;
  /** Set when the task was moved to a pre-approved alternative: the provider its workflow normally uses. */
  rerouted_from?: { id: string; name: string } | null;
};

export type TaskHold = { since: string | null; limit_minutes: number | null; action: HoldAction | null; deadline: string | null; overdue: boolean };

/** GET /api/agents/recent: people whose agents called Privora's MCP tools recently. */
export type RecentAgents = { window_seconds: number; calls: number;
  agents: { actor: { id: string; name: string }; calls: number; tools: Record<string, number>; last_tool: string; last_at: string }[] };

/** GET /api/notices: vendor emails announcing terms changes (404 when the inbox is off). */
export type VendorNotice = {
  id: string; received_at: string | null; sender: string | null; sender_domain: string | null; subject: string;
  status: "MATCHED" | "UNMATCHED" | "AMBIGUOUS_SENDER"; service: { id: string; name: string } | null;
  effective_date: string | null; days_until: number | null; effective_quote: string | null; summary: string;
};

export type TraceStep = { check: string; label: string; result: "PASS" | "FAIL" | "AMBIGUOUS" | "MISSING" | "OVERRIDDEN" | "INFO";
  expected: string; observed: string; quotes: string[] };

export type TaskEvent = { id: number; at: string; status: string; decision: string | null; reason: string | null;
  policy_change_id: number | null; policy_version: number | null; rule_version: number | null; trace: TraceStep[] | null };

export type TaskDetail = Task & { events: TaskEvent[] };

export type StreamEvent = { id: number; at: string; status: string; decision: string | null; reason: string | null;
  task_id: string; actor_id: string; provider_id: string; classification: string; resource_id: string; policy_change_id: number | null };

export type ServiceDetail = Provider & {
  versions: { number: number; observed_at: string; digest: string; claims_digest: string | null; authorized_by: string | null; source: string }[];
  content: string | null; claims: { dimension: string; value: string | null; status: string; quote: string; text: string }[];
  changes: ChangeBrief[]; workflows: { id: string; name: string; actor: string; provider: string; operation: string; resources: string[] }[];
};

export type ChangeDetail = ChangeBrief & {
  passages: { old: string; new: string }[]; rule: string; content: string; previous_content: string;
  workflows: { workflow: string; name: string; actor: string; actor_name: string; department: string;
    outcomes: Record<string, { decision: string; reason: string }>; held: number }[];
  after_observation: Record<string, number>; delivered_elsewhere: number;
  review_candidates: Task[]; held_tasks: Task[]; trace: TraceStep[] | null;
};

export type RuleInput = { training: string[]; retention_max_days: number; sharing: string[]; human_review: string[];
  public_allowed: boolean; summary?: string; reason: string };

export type RuleChangeResult = { version: number; approvals_withdrawn: number; providers_approved: number; held_work_released: number };

export type RuleVersion = { rule_id: string; version: number; summary: string; current: boolean; created_at: string;
  reason?: string | null; created_by?: string;
  requirements: { CONFIDENTIAL: { training: string[]; retention_max_days: number; sharing: string[]; human_review: string[] }; PUBLIC: { allow: boolean } } };

export type BlastRadius = {
  service: { id: string; name: string }; current_version: number | null; approved_version: number | null;
  versions: { version: number | null; from: string | null; until: string | null; deliveries: number; confidential_deliveries: number;
    confidential_documents: number; bytes: number; departments: string[];
    documents: { id: string; title: string; classification: string; deliveries: number; bytes: number; first: string | null; last: string | null; agents: string[] }[];
    agents: { id: string; name: string; department: string; deliveries: number; confidential_deliveries: number }[] }[];
  held: { tasks: number; documents: { id: string; title: string; held: number; agents: string[] }[] };
  registered: { workflows: number; agents: string[]; documents: { id: string; title: string; classification: string }[] };
};

export type MonitorState = "OK" | "PENDING" | "FAILING" | "EXPIRED" | "UNREADABLE" | "LATE";

export type MonitorService = {
  id: string; name: string; kind: string; policy_url: string; fetch_status: string; state: MonitorState;
  last_success: string | null; last_attempt: string | null; seconds_since_success: number | null;
  seconds_since_attempt: number | null; grace_remaining_seconds: number | null;
};

export type MonitorHealth = { checked_at: string; check_seconds: number; stale_seconds: number; stale: string[]; services: MonitorService[] };

// ------------------------------------------------------------ upcoming terms changes (transitions)

export type TransitionOutcome = "WOULD_HOLD" | "WOULD_MEET_RULE" | "UNKNOWN" | "HOLDING_NOW" | "NO_CHANGE_ANNOUNCED";
export type DeletionStatus = "DRAFT" | "SENT" | "CONFIRMED" | "REFUSED" | "WITHDRAWN";
export type HoldAction = "escalate" | "cancel" | "redact";

export type TransitionService = { id: string; name: string; status: string; category: string;
  privacy_contact: string | null; opt_out_url: string | null };

export type TransitionSummary = {
  service: TransitionService; phase: "BEFORE" | "AFTER" | null; outcome: TransitionOutcome;
  effective_date: string | null; days_until: number | null; review_by: string | null; open_actions: number; link: string | null;
  held_now: number; retroactive: boolean; deletion: DeletionStatus | null;
};

export type TransitionAction = { id: string; title: string; detail: string; status: "DONE" | "TODO" | "IN_PROGRESS" | "INFO"; link: string | null };

export type DeletionRequest = {
  id: string; service_id: string; status: DeletionStatus; created_at: string; created_by?: string;
  recipient: string | null; subject: string; body: string; task_count: number; byte_count: number;
  first_sent_at: string | null; last_sent_at: string | null; sent_at: string | null; follow_up_on: string | null;
  closed_at: string | null; note: string | null;
};

export type TransitionWorkflow = {
  id: string; name: string; actor: string; actor_name: string; documents: string[]; document_count: number;
  max_hold_minutes: number | null; when_held_too_long: HoldAction;
  alternatives: { id: string; name: string; ready: boolean; reason: string | null }[];
};

export type TransitionPlan = Omit<TransitionSummary, "held_now" | "retroactive" | "deletion"> & {
  notice: { id: string; subject: string; received_at: string | null; effective_quote: string | null; sender_domain: string | null } | null;
  preview: {
    status: string | null; url: string | null; outcome: string | null; sender_verified: boolean;
    changed: { dimension: string; topic: string; now: string; new: string }[];
    problems: { dimension: string; topic: string; result: string; requires: string; says: string; quotes: string[] }[];
  } | null;
  /** The sentence in the new terms saying they also cover content sent before, if any. */
  retroactive: string | null;
  traffic: { days: number; confidential: number; public: number; confidential_per_day: number; held_now: number };
  already_sent: { tasks: number; confidential: number; redacted: number; bytes: number; first: string | null; last: string | null;
    documents: string[]; document_count: number };
  workflows: TransitionWorkflow[];
  continuity: { business_hours: string | null; timezone: string; reroute: boolean; redacted_fallback: boolean };
  actions: TransitionAction[];
  deletion_requests: DeletionRequest[];
};

export type CalendarEvent = {
  uid: string; date: string; kind: "EFFECTIVE" | "REVIEW_DEADLINE" | "DELETION_FOLLOW_UP";
  service: { id: string; name: string }; summary: string; description: string; url: string | null; days_until: number;
};

export type CalendarFeed = { events: CalendarEvent[]; subscribe: boolean };

export type Continuity = {
  business_hours: { hours: string; days: string; timezone: string; morning_grace_minutes: number } | null;
  open_now: boolean | null; next_opening: string | null; reroute: boolean; redacted_fallback: boolean;
  review_lead_days: number; task_ttl_minutes: number;
  workflows: { id: string; name: string; provider: string; max_hold_minutes: number | null; when_held_too_long: HoldAction; alternatives: string[] }[];
  last_24h: { kept_overnight: number; overdue: number; redacted_sent: number; redaction_refused: number; stopped: number; expired: number };
};

/** GET /api/observability: request metrics this instance measured itself (in memory, since it started). */
export type MinuteStats = { minute: string; requests: number; client_errors: number; server_errors: number; avg_ms: number | null; p95_ms: number | null };
export type RouteStats = { route: string; requests: number; client_errors: number; server_errors: number; avg_ms: number | null; p95_ms: number | null };
export type RequestLogEntry = { at: string; method: string; route: string; status: number; ms: number; client: string; client_id: string };
export type Observability = {
  generated_at: string; since: string; window_minutes: number; requests_last_minute: number;
  window: { requests: number; failed: number; client_errors: number; server_errors: number; failure_rate: number; error_rate: number; avg_ms: number | null; p95_ms: number | null };
  active: { window_seconds: number; clients: number; by_kind: Record<string, number> };
  series: MinuteStats[]; routes: RouteStats[]; recent: RequestLogEntry[];
  excluded: { route: string; requests: number }; lifetime: { requests: number; excluded: number };
};

// ------------------------------------------------------------ fallbacks (pre-approved backups)

export type FallbackStop = {
  id: string; name: string; role: "primary" | "backup"; position: number;
  decision: "ALLOW" | "REVIEW_REQUIRED" | "BLOCK"; reason: string;
  /** True for the one stop confidential work goes to right now. */
  active: boolean;
};

export type FallbackWorkflow = {
  id: string; name: string; actor: { id: string; name: string }; classification: "CONFIDENTIAL" | "PUBLIC";
  /** The workflow's own provider first, then its backups in order. */
  route: FallbackStop[];
  state: "PRIMARY" | "BACKUP" | "WAITING"; active: string | null; held_now: number;
  /** Tasks moved to each backup in the last 24 hours, by provider id. */
  moved_24h: Record<string, number>;
  max_hold_minutes: number | null; when_held_too_long: HoldAction;
};

/** GET /api/fallbacks: each workflow's route and where its work goes now. Workflows with backups come first. */
export type Fallbacks = { reroute: boolean; with_backup: number; without_backup: number; workflows: FallbackWorkflow[] };
