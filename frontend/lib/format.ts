// Plain-language wording for engine codes. Every string the UI shows for a decision
// comes from the backend's reason code; this file only translates it.

export const REASONS: Record<string, string> = {
  TRAINING_ALLOWED: "Terms now allow training on customer content",
  RETENTION_EXCEEDS_LIMIT: "Terms keep content longer than the rule allows",
  SHARING_EXCEEDS_LIMIT: "Terms allow sharing beyond service providers",
  HUMAN_REVIEW_ALLOWED: "Terms let people read customer content",
  AMBIGUOUS_TRAINING: "Training wording is unclear",
  AMBIGUOUS_RETENTION: "Retention wording is unclear",
  AMBIGUOUS_SHARING: "Sharing wording is unclear",
  AMBIGUOUS_HUMAN_REVIEW: "Human-access wording is unclear",
  MISSING_TRAINING: "Terms don't say whether content trains models",
  MISSING_RETENTION: "Terms don't say how long content is kept",
  MISSING_SHARING: "Terms don't say who content is shared with",
  MISSING_HUMAN_REVIEW: "Terms don't say whether people see content",
  AWAITING_REVIEW: "This version of the terms is waiting for review",
  POLICY_UNAVAILABLE: "Current terms couldn't be verified",
  SOURCE_UNAVAILABLE: "The data source isn't available",
  POLICY_REQUIREMENTS_MET: "Terms meet every requirement",
  PUBLIC_TRANSFER_ALLOWED: "Public content",
  PUBLIC_TRANSFER_PROHIBITED: "Public transfers are not allowed",
  ADMIN_ATTESTED: "Approved by a reviewer",
  DESTINATION_DISABLED: "Destination unavailable",
  UNKNOWN_CLASSIFICATION: "Unknown classification",
  TASK_EXPIRED: "Waited too long and expired",
  DELIVERY_OUTCOME_UNKNOWN: "Delivery outcome unknown; not resent",
  SOURCE_OR_RECEIVER_RETRY: "Retrying after a connection problem",
  SOURCE_OR_RECEIVER_UNAVAILABLE: "Source or service unavailable",
  CANCELLED_BY_REVIEWER: "Cancelled by a reviewer",
  POLICY_APPROVAL_CARRIED_FORWARD: "Same meaning as an approved version",
  CLAIMS_MEET_REQUIREMENTS: "Terms meet every requirement",
  POLICY_CONFLICTS_WITH_RULE: "Terms conflict with the rule",
  POLICY_REVIEW_REQUIRED: "New terms need review",
  POLICY_APPROVED: "Approved by a reviewer",
  RULE_CHANGED: "The rule changed and these terms no longer meet it",
  APPROVAL_REVOKED: "A reviewer withdrew the approval",
};

export function reason(code: string | null | undefined) {
  if (!code) return "";
  return REASONS[code] ?? code.replaceAll("_", " ").toLowerCase().replace(/^\w/, c => c.toUpperCase());
}

export const STATUS_LABEL: Record<string, string> = {
  QUEUED: "Queued", RUNNING: "Sending", WAITING_POLICY: "Held", DELIVERED: "Delivered", BLOCKED: "Blocked",
  EXPIRED: "Expired", INTERRUPTED: "Interrupted", FAILED: "Failed", CANCELLED: "Cancelled",
  ADMITTED: "Admitted", RESUMED: "Resumed",
};

export function tone(status: string | null | undefined): "allow" | "hold" | "block" | "neutral" {
  if (!status) return "neutral";
  if (["DELIVERED", "ADMITTED", "RESUMED", "APPROVED", "PASS", "ALLOW", "OK"].includes(status)) return "allow";
  if (["WAITING_POLICY", "REVIEW_REQUIRED", "AMBIGUOUS", "MISSING", "QUEUED", "RUNNING", "OVERRIDDEN"].includes(status)) return "hold";
  if (["BLOCKED", "FAIL", "BLOCK", "EXPIRED", "INTERRUPTED", "FAILED"].includes(status)) return "block";
  return "neutral";
}

export function ago(value: string | null | undefined, now = Date.now()) {
  if (!value) return "never";
  const delta = Math.round((now - new Date(value).getTime()) / 1000);
  if (delta < -5) {
    const ahead = -delta;
    return ahead < 60 ? `in ${ahead}s` : ahead < 3600 ? `in ${Math.floor(ahead / 60)}m` : ahead < 86400 ? `in ${Math.floor(ahead / 3600)}h` : `in ${Math.floor(ahead / 86400)}d`;
  }
  const seconds = Math.max(0, delta);
  if (seconds < 5) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  const date = new Date(value);
  return date.toLocaleDateString([], { month: "short", day: "numeric", ...(date.getFullYear() !== new Date(now).getFullYear() ? { year: "numeric" } : {}) });
}

export function clock(value: string | null | undefined) {
  return value ? new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
}

export function initials(name: string) {
  return name.split(/\s+/).map(part => part[0]).join("").slice(0, 2).toUpperCase();
}

export function sum(record: Record<string, number> | undefined, keys: string[]) {
  return keys.reduce((total, key) => total + (record?.[key] ?? 0), 0);
}

export const VALUE_TEXT: Record<string, string> = {
  PROHIBITED: "never used for training", OPT_IN: "only with opt-in consent", OPT_OUT: "used unless you opt out",
  PERMITTED: "allowed", NONE: "none", SERVICE_PROVIDERS_ONLY: "service providers only", PARTNERS: "partners and third parties",
  SALE: "may be sold", ABUSE_ONLY: "abuse and safety review only",
};

/** A sentence fragment saying what the provider now does, e.g. "may train its AI models on your content". */
export function stance(dimension: string, value: string | null, status?: string) {
  if (status === "AMBIGUOUS" && value === null) return `describes ${dimension === "human_review" ? "human access" : dimension} in wording Privora can’t verify`;
  if (value === null) return `no longer says anything about ${dimension.replace("_", " ")}`;
  if (dimension === "training") return { PERMITTED: "may train its AI models on your content", OPT_OUT: "trains on your content unless you opt out",
    OPT_IN: "trains on your content only with opt-in consent", PROHIBITED: "never trains on your content" }[value] ?? value;
  if (dimension === "retention") return value === "INDEFINITE" ? "may keep your content indefinitely" : value === "0" ? "doesn’t keep your content" : `keeps your content for ${value} days`;
  if (dimension === "sharing") return { NONE: "shares your content with no one", SERVICE_PROVIDERS_ONLY: "shares your content only with its service providers",
    PARTNERS: "may share your content with partners and third parties", SALE: "may sell your content" }[value] ?? value;
  return { NONE: "keeps people away from your content", ABUSE_ONLY: "lets staff see your content only for abuse or safety review",
    PERMITTED: "lets its staff read your content" }[value] ?? value;
}

export function valueText(dimension: string, value: string | null) {
  if (value === null) return "not stated";
  if (dimension === "retention") return value === "INDEFINITE" ? "kept indefinitely" : value === "0" ? "not retained" : `${value} days`;
  if (dimension === "training" && value === "PERMITTED") return "may train models";
  if (dimension === "human_review" && value === "PERMITTED") return "people may read content";
  if (dimension === "human_review" && value === "NONE") return "no human access";
  if (dimension === "sharing" && value === "NONE") return "not shared";
  return VALUE_TEXT[value] ?? value;
}

export const TOPIC: Record<string, string> = { training: "AI training", retention: "Data retention", sharing: "Third-party sharing", human_review: "Human access" };
export const DIMENSIONS = ["training", "retention", "sharing", "human_review"] as const;

const FETCH_PROBLEM: Record<string, string> = {
  ROBOTS_DENIED: "the site's robots.txt doesn't allow automated reading of this page",
  ROBOTS_UNAVAILABLE: "the site's robots.txt couldn't be read, so Privora won't fetch the page",
  URL_NOT_ALLOWLISTED: "the page redirects to a different website, which Privora doesn't follow",
  NONPUBLIC_ADDRESS: "the address doesn't resolve to a public server",
  POLICY_UNAVAILABLE: "the page wasn't found",
  MALFORMED_POLICY: "the page has no readable text (it may need JavaScript to render)",
  RESPONSE_TOO_LARGE: "the page is larger than 4 MB",
  UNSUPPORTED_POLICY_TYPE: "the address isn't a web page",
  UNSUPPORTED_CONTENT_ENCODING: "the site sent the page in an encoding Privora doesn't accept",
  TOO_MANY_REDIRECTS: "the page redirects too many times",
  FETCH_FAILED: "the site didn't answer",
};

export function fetchProblem(status: string) {
  return FETCH_PROBLEM[status] ?? status.replaceAll("_", " ").toLowerCase();
}

/** Whether a service's terms are being read successfully. PENDING means not read yet; INTERNAL means not a watched page. */
export function readable(fetchStatus: string) {
  return fetchStatus === "OK" || fetchStatus === "INTERNAL";
}

/** What the rule requires for one topic, in words. */
export function ruleText(dimension: string, requirements: { training: string[]; retention_max_days: number; sharing: string[]; human_review: string[] } | undefined) {
  if (!requirements) return "";
  if (dimension === "retention") return `at most ${requirements.retention_max_days} days`;
  const allowed = requirements[dimension as "training" | "sharing" | "human_review"] ?? [];
  return allowed.map(value => valueText(dimension, value)).join(" or ");
}

/** A short headline for what a change did, e.g. "now may train models" or "reworded; same meaning". */
export function changeHeadline(change: { relevance: string; dimensions: { dimension: string; before: { value: string | null; status: string } | null; after: { value: string | null; status: string } }[]; previous_version: number | null }) {
  if (change.previous_version === null) return "First reading of the terms";
  if (change.relevance === "UNRELATED" || change.dimensions.length === 0) return "Reworded; nothing about your data changed";
  const word = (dimension: string, reading: { value: string | null; status: string }) =>
    reading.status === "AMBIGUOUS" && reading.value === null ? "unclear wording" : valueText(dimension, reading.value);
  return change.dimensions.map(item => `${TOPIC[item.dimension]}: ${item.before ? word(item.dimension, item.before) + " → " : ""}${word(item.dimension, item.after)}`).join(" · ");
}

/** Split two passages into word-level runs marking what was removed and added. */
export function wordDiff(before: string, after: string) {
  const a = before.split(/(\s+)/), b = after.split(/(\s+)/);
  if (a.length * b.length > 400_000) return { before: [{ text: before, changed: true }], after: [{ text: after, changed: true }] };
  const table: number[][] = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--)
    table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
  const left: { text: string; changed: boolean }[] = [], right: { text: string; changed: boolean }[] = [];
  const push = (list: typeof left, text: string, changed: boolean) => {
    const last = list[list.length - 1];
    if (last && last.changed === changed) last.text += text; else list.push({ text, changed });
  };
  let i = 0, j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { push(left, a[i], false); push(right, b[j], false); i++; j++; }
    else if (table[i + 1][j] >= table[i][j + 1]) push(left, a[i++], true);
    else push(right, b[j++], true);
  }
  while (i < a.length) push(left, a[i++], true);
  while (j < b.length) push(right, b[j++], true);
  return { before: left, after: right };
}

export function dateTime(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
}

export function plural(count: number, word: string, many = `${word}s`) {
  return `${count.toLocaleString()} ${count === 1 ? word : many}`;
}

const SHORT: Record<string, Record<string, string>> = {
  training: { PROHIBITED: "never", OPT_IN: "opt-in only", OPT_OUT: "unless opted out", PERMITTED: "may train" },
  sharing: { NONE: "none", SERVICE_PROVIDERS_ONLY: "service providers", PARTNERS: "partners", SALE: "may sell" },
  human_review: { NONE: "none", ABUSE_ONLY: "abuse review only", PERMITTED: "staff may read" },
};

/** A compact value for table cells whose column header already names the topic. */
export function shortValue(dimension: string, value: string | null) {
  if (value === null) return "not stated";
  if (dimension === "retention") return value === "INDEFINITE" ? "indefinite" : value === "0" ? "none" : `${value} days`;
  return SHORT[dimension]?.[value] ?? valueText(dimension, value);
}
