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
  APPROVAL_REVOKED: "A reviewer withdrew the approval of these terms",
  RULE_CHANGED: "The rule changed and these terms no longer meet it",
  POLICY_APPROVAL_CARRIED_FORWARD: "Same meaning as an approved version",
  CLAIMS_MEET_REQUIREMENTS: "Terms meet every requirement",
  POLICY_CONFLICTS_WITH_RULE: "Terms conflict with the rule",
  POLICY_REVIEW_REQUIRED: "New terms need review",
  POLICY_APPROVED: "Approved by a reviewer",
  HOLD_LIMIT_REACHED: "Stopped after the hold limit",
  REDACTED_FALLBACK: "Redacted copy",
  FALLBACK_NEEDS_REVIEW: "Redacted copy needs a person",
  OUTSIDE_BUSINESS_HOURS: "Outside business hours",
};

export function reason(code: string | null | undefined) {
  if (!code) return "";
  return REASONS[code] ?? code.replaceAll("_", " ").toLowerCase().replace(/^\w/, c => c.toUpperCase());
}

export const STATUS_LABEL: Record<string, string> = {
  QUEUED: "Queued", RUNNING: "Sending", WAITING_POLICY: "Held", DELIVERED: "Delivered", BLOCKED: "Blocked",
  EXPIRED: "Expired", INTERRUPTED: "Interrupted", FAILED: "Failed", CANCELLED: "Cancelled",
  ADMITTED: "Admitted", RESUMED: "Resumed",
  HOLD_EXTENDED: "Kept until business hours", OVERDUE: "Passed its hold limit", FALLBACK: "Redacted copy queued",
  REDACTED: "Sent as a redacted copy", FALLBACK_REFUSED: "Redacted copy refused",
};

export function tone(status: string | null | undefined): "allow" | "hold" | "block" | "neutral" {
  if (!status) return "neutral";
  if (["DELIVERED", "ADMITTED", "RESUMED", "APPROVED", "PASS", "ALLOW", "OK"].includes(status)) return "allow";
  if (["WAITING_POLICY", "REVIEW_REQUIRED", "AMBIGUOUS", "MISSING", "QUEUED", "RUNNING", "OVERRIDDEN", "HOLD_EXTENDED", "OVERDUE", "FALLBACK"].includes(status)) return "hold";
  if (["BLOCKED", "FAIL", "BLOCK", "EXPIRED", "INTERRUPTED", "FAILED", "FALLBACK_REFUSED"].includes(status)) return "block";
  return "neutral";
}

export function ago(value: string | null | undefined, now = Date.now()) {
  if (!value) return "never";
  const seconds = Math.max(0, Math.round((now - new Date(value).getTime()) / 1000));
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

/** A span of seconds in plain words: "45 s", "4 min 12 s", "2 h 5 min". */
export function duration(seconds: number) {
  const s = Math.max(0, Math.round(seconds));
  // Non-breaking spaces keep a figure and its unit on one line.
  if (s < 60) return `${s}\u00a0s`;
  if (s < 3600) return `${Math.floor(s / 60)}\u00a0min${s % 60 ? ` ${s % 60}\u00a0s` : ""}`;
  const minutes = Math.floor((s % 3600) / 60);
  return `${Math.floor(s / 3600)}\u00a0h${minutes ? ` ${minutes}\u00a0min` : ""}`;
}

/** A calendar date ("2026-11-30") as a local date, so it never shifts a day across time zones. */
export function calendarDate(value: string) {
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  return new Date(year, (month || 1) - 1, day || 1);
}

/** "30 Nov", with the year when it isn't this year. */
export function shortDate(value: string | null | undefined, now = Date.now()) {
  if (!value) return "";
  const date = /^\d{4}-\d{2}-\d{2}$/.test(value) ? calendarDate(value) : new Date(value);
  return date.toLocaleDateString([], { day: "numeric", month: "short", ...(date.getFullYear() !== new Date(now).getFullYear() ? { year: "numeric" } : {}) });
}

/** A day count in plain words: "today", "tomorrow", "in 12 days", "yesterday", "3 days ago". */
export function inDays(days: number) {
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}

/** Minutes as "45 min", "90 min" or "6 h". */
export function minutesText(value: number) {
  return value < 120 || value % 60 ? `${value}\u00a0min` : `${value / 60}\u00a0h`;
}

/** Bytes as "512 bytes", "1.4 KB", "3.2 MB". */
export function bytes(count: number) {
  if (count < 1024) return `${count} bytes`;
  if (count < 1024 * 1024) return `${(count / 1024).toFixed(1)} KB`;
  if (count < 1024 ** 3) return `${(count / 1024 / 1024).toFixed(1)} MB`;
  return `${(count / 1024 ** 3).toFixed(1)} GB`;
}
