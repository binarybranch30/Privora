// Derived, plain-language state. Every function here reads only what the backend reported.

import type { ChangeBrief, Overview, Provider } from "./api";
import { fetchProblem, plural, reason, TOPIC } from "./format";

export type Tone = "ok" | "warn" | "bad" | "neutral" | "info";

export type ServiceState = { label: string; tone: Tone; detail: string };

/** One answer to "can my agents send confidential work to this service right now, and why?" */
export function serviceState(service: Provider): ServiceState {
  if (service.fetch_status === "PENDING" && service.current_version === null)
    return { label: "Not read yet", tone: "neutral", detail: "Privora hasn't read these terms yet." };
  const unreadable = service.fetch_status !== "OK" && service.fetch_status !== "INTERNAL" && service.fetch_status !== "PENDING";
  if (service.status === "APPROVED") {
    const by = service.approval_origin === "ADMIN_REVIEW" ? "Approved by a reviewer" : "Meets your rule";
    return unreadable
      ? { label: by, tone: "warn", detail: `The last read failed: ${fetchProblem(service.fetch_status)}. The last version read keeps deciding for a short grace period.` }
      : { label: by, tone: "ok", detail: service.approval_origin === "ADMIN_REVIEW"
          ? `Version ${service.approved_version} was approved by a reviewer with written evidence.`
          : `Version ${service.approved_version} meets every requirement of your rule.` };
  }
  if (unreadable && service.current_version === null)
    return { label: "Can't read terms", tone: "bad", detail: `Privora couldn't read the terms: ${fetchProblem(service.fetch_status)}.` };
  const failing = service.dimensions.filter(item => item.check === "FAIL");
  if (failing.length)
    return { label: "Breaks your rule", tone: "bad", detail: failing.map(item => `${TOPIC[item.dimension]}: ${reasonFor(item.dimension)}`).join(". ") + "." };
  const unclear = service.dimensions.filter(item => item.check === "AMBIGUOUS" || item.check === "MISSING");
  if (unclear.length)
    return { label: "Needs review", tone: "warn", detail: `Unclear or missing: ${unclear.map(item => TOPIC[item.dimension].toLowerCase()).join(", ")}. Privora never guesses, so a person decides.` };
  return { label: "Needs review", tone: "warn", detail: reason(service.reason) || "This version of the terms is waiting for a reviewer." };
}

function reasonFor(dimension: string) {
  return { training: "may train AI models on your content", retention: "keeps content longer than allowed",
    sharing: "shares content beyond service providers", human_review: "lets people read your content" }[dimension] ?? "breaks the rule";
}

/** True when confidential work to this service is (or would be) held. */
export function blocksConfidential(service: Provider) {
  return service.status !== "APPROVED";
}

export type AttentionItem = { id: string; tone: Tone; title: string; detail: string; href: string; action: string };

/** What a person needs to look at, most important first. */
export function attention(overview: Overview, base: string): AttentionItem[] {
  const items: AttentionItem[] = [];
  for (const service of [...overview.providers, ...(overview.sources ?? [])]) {
    const state = serviceState(service);
    const held = service.tasks.WAITING_POLICY ?? 0;
    if (service.status !== "APPROVED" && service.kind === "SOURCE") {
      items.push({ id: `src-${service.id}`, tone: state.tone === "bad" ? "bad" : "warn",
        title: `${service.name} (document source): ${state.label.toLowerCase()}`,
        detail: `${state.detail} Confidential documents read from it are held until its terms are approved.`,
        href: `${base}/services/${service.id}`, action: "Review" });
    } else if (service.status !== "APPROVED") {
      const change = overview.latest_change?.service_id === service.id ? overview.latest_change : null;
      items.push({
        id: `svc-${service.id}`, tone: state.tone === "bad" ? "bad" : "warn",
        title: `${service.name}: ${state.label.toLowerCase()}`,
        detail: `${state.detail} ${held ? `${plural(held, "confidential request")} held.` : "Confidential work to it will be held."}`,
        href: change ? `${base}/changes/${change.id}` : `${base}/services/${service.id}`,
        action: change ? "See the change" : "Review",
      });
    } else if (state.tone === "warn") {
      items.push({ id: `read-${service.id}`, tone: "warn", title: `Can't read ${service.name}'s terms`, detail: state.detail,
        href: `${base}/services/${service.id}`, action: "Open" });
    }
  }
  const blocked = overview.counts_24h.BLOCKED ?? 0;
  if (blocked) items.push({ id: "blocked", tone: "bad", title: `${plural(blocked, "request")} blocked in the last 24 hours`,
    detail: "Blocked requests were refused outright and won't resume.", href: `${base}/requests?status=BLOCKED`, action: "View" });
  return items.sort((a, b) => (a.tone === "bad" ? 0 : 1) - (b.tone === "bad" ? 0 : 1));
}

/** A change is open while it is the service's current version and the service isn't approved. */
export function isOpen(change: ChangeBrief) {
  return change.is_current && change.service_status !== "APPROVED";
}

export type Verdict = { label: string; tone: Tone; sentence: string };

export function verdict(change: ChangeBrief): Verdict {
  if (change.previous_version === null)
    return change.enforcement === "APPROVED"
      ? { label: "Meets your rule", tone: "ok", sentence: "First reading: the terms meet every requirement." }
      : { label: "Needs review", tone: "warn", sentence: `First reading: ${reason(change.reason).toLowerCase()}.` };
  if (change.relevance === "UNRELATED")
    return { label: "No effect", tone: "neutral", sentence: change.carried_forward
      ? "Only the wording changed. The approval carried forward and nothing was held."
      : "Only the wording changed; nothing about your data." };
  if (change.enforcement === "APPROVED")
    return { label: "Meets your rule", tone: "ok", sentence: change.carried_forward
      ? "The new terms mean the same as an approved version, so the approval carried forward."
      : "The new terms still meet every requirement." };
  if (change.relevance === "AMBIGUOUS")
    return { label: "Unclear wording", tone: "warn", sentence: "Privora can't read the new wording with confidence, so confidential work waits for a person." };
  return { label: "Breaks your rule", tone: "bad", sentence: `${reason(change.reason)}. Confidential work to ${change.service} is held.` };
}

/** The Policy Sandbox site that serves a sandbox provider's terms, and its edit page. */
export function sandboxSite(policyUrl: string | null) {
  if (!policyUrl) return null;
  const match = policyUrl.match(/^(https?:\/\/[^/]+)\/p\/([^/]+)\/privacy/);
  return match ? { site: match[1], edit: `${match[1]}/edit/${match[2]}`, view: policyUrl } : null;
}

/** The verdict sentence in the past tense once the change no longer holds anything. */
export function pastTense(sentence: string) {
  return sentence.replace(/ is held\.$/, " was held while this version was current.").replace("waits for a person.", "waited for a person.");
}
