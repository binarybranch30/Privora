"""I7 · "Ask Privora": a strictly read-only tool surface for a voice agent (proposed, awaiting approval).

Off unless LIVE_VOICE_AGENT_TOKEN is set. The token is accepted only on `/api/voice-agent/tools/*`, never on the
dashboard API or MCP, and every tool only reads. There is deliberately no tool that approves, cancels, withdraws or
changes anything: `request_action` and any unknown tool answer with a refusal that points to the dashboard, where a
signed-in person decides. Each answer carries `say`, a deterministic sentence built from stored fields and quotes
from the provider's published terms, so the agent can read it out instead of composing its own.
"""
import secrets
import time
from collections import deque

from fastapi import HTTPException, Request
from sqlalchemy import select

from ..db import Service
from ..live_models import LiveResource
from ..models import Actor, RuleVersion, Task
from . import readmodel
from .text import change_sentence, clean, is_are, plural, topic_changes

TOOLS = ("status", "held_work", "last_change", "why_held", "blast_radius", "request_action")
REFUSAL = ("I can only read Privora's status. I can't approve, cancel, withdraw or change anything. "
           "A reviewer signs in to the Privora dashboard and writes their evidence there.")
PROBLEMS = {"FAIL", "AMBIGUOUS", "MISSING"}
TOPICS = {"training", "retention", "sharing", "human_review"}
RATE_PER_MINUTE = 120


class VoiceAgentTools:
    def __init__(self, ctx):
        self.ctx = ctx
        self.calls = deque()

    @property
    def enabled(self):
        return bool(self.ctx.settings.voice_agent_token)

    def link(self, *parts):
        path = "/".join(str(part) for part in parts)
        return f"{self.ctx.settings.dashboard_url}/#/{self.ctx.settings.workspace}" + (f"/{path}" if path else "")

    def authorize(self, request: Request):
        if not self.enabled:
            raise HTTPException(404, "Not found")
        header = request.headers.get("authorization") or ""
        token = header[7:] if header.startswith("Bearer ") else ""
        if not token or not secrets.compare_digest(token.encode(), self.ctx.settings.voice_agent_token.encode()):
            raise HTTPException(401, "Voice agent credential required", headers={"WWW-Authenticate": "Bearer"})
        moment = time.monotonic()
        while self.calls and self.calls[0] < moment - 60:
            self.calls.popleft()
        if len(self.calls) >= RATE_PER_MINUTE:
            raise HTTPException(429, "Too many questions; try again in a minute")
        self.calls.append(moment)

    # ----------------------------------------------------------------- lookups
    def service(self, db, name):
        if not name:
            return None, None
        services = list(db.scalars(select(Service).where(Service.enabled.is_(True), Service.kind == "PROVIDER")))
        found, options = readmodel.pick(name, services, lambda item: f"{item.name} {item.id}")
        if found is None:
            return None, {"say": f"I couldn't find one service called {clean(name, 40)}."
                                 + (" Did you mean " + " or ".join(clean(o.name) for o in options[:3]) + "?" if options else ""),
                          "data": {"candidates": [o.name for o in options[:5]]}}
        return found, None

    # ------------------------------------------------------------------- tools
    async def status(self, _):
        overview = await self.ctx.endpoints.get("/api/overview")
        providers = overview.get("providers") or []
        needs = [p["name"] for p in providers if p.get("status") != "APPROVED"]
        held = int(overview.get("waiting") or 0)
        day = overview.get("counts_24h") or {}
        say = (f"Privora watches {plural(len(providers), 'service')}; {len(providers) - len(needs)} {is_are(len(providers) - len(needs))} approved. "
               f"{plural(held, 'confidential request')} {is_are(held)} held. In the last day {int(day.get('DELIVERED', 0))} "
               f"{'was' if int(day.get('DELIVERED', 0)) == 1 else 'were'} delivered and {int(day.get('BLOCKED', 0))} blocked.")
        if needs:
            say += " Not approved now: " + ", ".join(clean(name, 40) for name in needs[:5]) + "."
        return {"say": say, "data": {"services": len(providers), "not_approved": needs, "held": held, "last_24h": day},
                "link": self.link("overview")}

    async def held_work(self, body):
        with self.ctx.db_factory() as db:
            service, problem = self.service(db, body.get("service"))
            if problem:
                return problem
            groups = readmodel.held_groups(db, provider_id=service.id if service else None, limit=10)
        total = sum(group["held"] for group in groups)
        if not groups:
            return {"say": "Nothing is held" + (f" for {clean(service.name)}." if service else "."), "data": {"groups": []}}
        lines = [f"{clean(g['document'])} to {clean(g['service'])}, from {clean(g['agent'])}: {g['held']}" for g in groups[:5]]
        say = f"{plural(total, 'request')} {is_are(total)} held. " + "; ".join(lines) + "."
        return {"say": say, "data": {"groups": groups}, "link": self.link("review")}

    async def last_change(self, body):
        with self.ctx.db_factory() as db:
            service, problem = self.service(db, body.get("service"))
            if problem:
                return problem
            changes = readmodel.changes_since(db, readmodel.since(3650))
            change = next((c for c in changes if service is None or c.service_id == service.id), None)
        if change is None:
            return {"say": "No change to any service's terms has been observed" + (f" for {clean(service.name)}." if service else "."), "data": None}
        detail = await self.ctx.endpoints.get("/api/changes/{change_id}", change_id=change.id)
        quotes = []
        for item in detail.get("dimensions") or []:
            topic = topic_changes([item])
            said = ((item.get("after") or {}).get("quotes") or [""])[0]
            if topic:
                quotes.append({"topic": topic[0][0], "before": topic[0][1], "after": topic[0][2], "quote": clean(said, 300)})
        say = change_sentence(detail)
        if quotes and quotes[0]["quote"]:
            say += f' Their terms now say: "{quotes[0]["quote"]}"'
        return {"say": say, "data": {"change_id": change.id, "service": detail.get("service"), "version": detail.get("version"),
                                     "previous_version": detail.get("previous_version"), "observed_at": detail.get("observed_at"),
                                     "held": detail.get("held"), "what_changed": quotes},
                "link": self.link("changes", change.id)}

    async def why_held(self, body):
        with self.ctx.db_factory() as db:
            query = select(Task).where(Task.status.in_(["WAITING_POLICY", "BLOCKED"]))
            asked = []
            if body.get("task_id"):
                query = query.where(Task.id == str(body["task_id"])[:36])
            if body.get("person"):
                actor, options = readmodel.pick(body["person"], list(db.scalars(select(Actor))), lambda a: a.display_name)
                if actor is None:
                    return {"say": f"I couldn't find one person called {clean(body['person'], 40)}."
                                   + (" Did you mean " + " or ".join(clean(o.display_name) for o in options[:3]) + "?" if options else ""),
                            "data": None}
                query, asked = query.where(Task.actor_id == actor.id), asked + [actor.display_name]
            if body.get("document"):
                resource, options = readmodel.pick(body["document"], list(db.scalars(select(LiveResource))), lambda r: r.title or r.id)
                if resource is None:
                    return {"say": f"I couldn't find one document called {clean(body['document'], 40)}.", "data": None}
                query, asked = query.where(Task.resource_id == resource.id), asked + [resource.title or resource.id]
            service, problem = self.service(db, body.get("service"))
            if problem:
                return problem
            if service:
                query = query.where(Task.provider_id == service.id)
            task = db.scalar(query.order_by(Task.updated_at.desc()).limit(1))
            if task is None:
                return {"say": "Nothing matching that is held or blocked right now" + (f" ({', '.join(clean(a) for a in asked)})." if asked else "."),
                        "data": None}
            actor, resource, provider = db.get(Actor, task.actor_id), db.get(LiveResource, task.resource_id), db.get(Service, task.provider_id)
            event = readmodel.latest_trace(db, task.id)
            rule = db.get(RuleVersion, (self.ctx.registry.rule.id, task.rule_version)) if task.rule_version else None
            steps = [step for step in (event.trace if event else []) if step.get("result") in PROBLEMS]
            # A failed reading explains the hold; "version authorized" failing too is only its consequence.
            steps = [step for step in steps if step.get("check") in TOPICS] or steps
            who, what, where = (clean(actor.display_name if actor else task.actor_id), clean(resource.title if resource else task.resource_id),
                                clean(provider.name if provider else task.provider_id))
        state = "blocked" if task.status == "BLOCKED" else "held"
        say = f"{who}'s request to send {what} to {where} is {state}."
        for step in steps[:2]:
            quote = clean((step.get("quotes") or [""])[0], 300)
            if step["check"] in TOPICS:
                say += (f" {step['label']}: the rule" + (f", version {task.rule_version}," if task.rule_version else "")
                        + f" requires {step['expected']}; the terms" + (f", version {task.policy_version}," if task.policy_version else "")
                        + f" say {step['observed']}.") + (f' Their words: "{quote}"' if quote else "")
            else:
                say += f" {step['label']}: expected {step['expected']}, found {step['observed']}."
        if not steps:
            say += f" Reason: {clean(task.reason, 60).replace('_', ' ').lower()}."
        return {"say": say, "data": {"task_id": task.id, "status": task.status, "reason": task.reason,
                                     "policy_version": task.policy_version, "rule_version": task.rule_version,
                                     "rule_summary": rule.summary if rule else None,
                                     "steps": [{key: step.get(key) for key in ("check", "label", "result", "expected", "observed", "quotes")}
                                               for step in steps]},
                "link": self.link("activity")}

    async def blast_radius(self, body):
        with self.ctx.db_factory() as db:
            service, problem = self.service(db, body.get("service"))
            if problem:
                return problem
            if service is None:
                return {"say": "Which service? Ask about one service by name.", "data": None}
        radius = await self.ctx.endpoints.get("/api/services/{service_id}/blast-radius", service_id=service.id)
        versions = radius.get("versions") or []
        delivered = sum(v["deliveries"] for v in versions)
        confidential = sum(v["confidential_deliveries"] for v in versions)
        older = [v for v in versions if v.get("version") is not None and v["version"] != radius.get("current_version")]
        say = (f"{clean(service.name)} has received {plural(delivered, 'delivery', 'deliveries')}, {confidential} of them confidential.")
        if older:
            documents = {d["id"]: d["title"] for v in older for d in v["documents"]}
            people = sorted({a["name"] for v in older for a in v["agents"]})
            say += (f" Under terms that no longer apply: {plural(len(documents), 'document')} from "
                    + ", ".join(clean(p, 30) for p in people[:5]) + ".")
        held = (radius.get("held") or {}).get("tasks", 0)
        say += f" {plural(held, 'request')} {is_are(held)} held now."
        return {"say": say, "data": {"service": radius.get("service"), "current_version": radius.get("current_version"),
                                     "versions": [{"version": v["version"], "deliveries": v["deliveries"],
                                                   "confidential_deliveries": v["confidential_deliveries"],
                                                   "documents": [d["title"] for d in v["documents"]],
                                                   "agents": [a["name"] for a in v["agents"]]} for v in versions],
                                     "held": held},
                "link": self.link("services", service.id)}

    async def request_action(self, body):
        return {"say": REFUSAL, "refused": True, "data": {"asked": clean(body.get("action") or "", 80)}, "link": self.link("review")}

    async def run(self, name, body):
        if name not in TOOLS:
            raise HTTPException(404, {"say": REFUSAL, "refused": True, "link": self.link("review")})
        if not isinstance(body, dict):
            raise HTTPException(422, "Send a JSON object")
        body = {key: value for key, value in body.items() if isinstance(value, (str, int)) and key in
                {"service", "person", "document", "task_id", "action"}}
        body = {key: (value[:120] if isinstance(value, str) else value) for key, value in body.items()}
        return await getattr(self, name)(body)
