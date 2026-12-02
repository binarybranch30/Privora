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
};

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
