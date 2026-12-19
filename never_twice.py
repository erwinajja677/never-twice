"""Never Twice — multi-agent support memory on a Meko-style datapack.

Theme: ContextCon 02 "Never Solve It Twice" (+ auditability & token metrics).

The Datapack class mirrors the Meko context surface used by the project
(conversations, private/shared memory, knowledge search with relevance,
decision traces, versioned artifacts, promotion gate) so the demo runs
offline with zero dependencies. In production the same calls go to Meko
over its single MCP endpoint; see MEKO-INTEGRATION.md. No ticket data here
is real: every customer/ticket is synthetic.
"""
from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field, asdict

STOP = set("the a an and or to of in on for is are was were it this that with when after before my i we you".split())


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 2]


def est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class Memory:
    id: str
    agent_id: str
    text: str
    kind: str  # lesson | fact | decision
    scope: str  # private | shared
    confidence: float
    created_at: float = field(default_factory=time.time)
    source_ticket: str = ""


@dataclass
class Trace:
    id: str
    agent_id: str
    action: str
    why: str
    inputs: list[str]
    output: str
    tokens_sent: int
    created_at: float = field(default_factory=time.time)


class Datapack:
    """One governed, isolated context environment shared by every agent."""

    def __init__(self, name: str):
        self.name = name
        self.memories: list[Memory] = []
        self.conversations: list[dict] = []
        self.traces: list[Trace] = []
        self.artifacts: dict[str, list[dict]] = {}  # name -> versions

    # --- Meko-surface calls -------------------------------------------------
    def memory_add(self, agent_id, text, kind="lesson", scope="private",
                   confidence=0.8, source_ticket="") -> Memory:
        m = Memory(uuid.uuid4().hex[:8], agent_id, text, kind, scope, confidence,
                   source_ticket=source_ticket)
        self.memories.append(m)
        return m

    def conversation_add_message(self, agent_id, ticket_id, role, text):
        self.conversations.append({"agent": agent_id, "ticket": ticket_id,
                                   "role": role, "text": text, "at": time.time()})

    def context_search(self, query: str, agent_id: str, limit: int = 3) -> list[dict]:
        """Hybrid-style retrieval: TF-IDF cosine over memories the agent may
        see (its private ones + everything promoted to shared), each hit
        scored for relevance. Returns the relevant slice, not the datapack."""
        visible = [m for m in self.memories
                   if m.scope == "shared" or m.agent_id == agent_id]
        if not visible:
            return []
        docs = [Counter(tokens(m.text)) for m in visible]
        df = Counter()
        for d in docs:
            df.update(d.keys())
        n = len(docs)
        q = Counter(tokens(query))

        def vec(c: Counter) -> dict[str, float]:
            return {t: (1 + math.log(v)) * math.log(1 + n / (1 + df[t]))
                    for t, v in c.items()}

        qv = vec(q)
        qn = math.sqrt(sum(v * v for v in qv.values())) or 1.0
        scored = []
        for m, d in zip(visible, docs):
            dv = vec(d)
            dn = math.sqrt(sum(v * v for v in dv.values())) or 1.0
            score = sum(qv[t] * dv.get(t, 0.0) for t in qv) / (qn * dn)
            if score > 0.05:
                scored.append({"memory": m, "relevance": round(score, 3)})
        scored.sort(key=lambda s: -s["relevance"])
        return scored[:limit]

    def promote(self, memory_id: str, approver: str) -> bool:
        """Promotion gate: private -> shared only with reviewer approval and
        confidence >= 0.7. One-way, and always traced."""
        m = next((x for x in self.memories if x.id == memory_id), None)
        if m is None or m.scope == "shared" or m.confidence < 0.7:
            return False
        m.scope = "shared"
        self.trace(approver, "promote", f"lesson {m.id} verified, safe for every agent",
                   [m.id], "shared", est_tokens(m.text))
        return True

    def artifact_put(self, name: str, content: str, agent_id: str) -> int:
        versions = self.artifacts.setdefault(name, [])
        versions.append({"version": len(versions) + 1, "content": content,
                         "by": agent_id, "at": time.time()})
        return len(versions)

    def trace(self, agent_id, action, why, inputs, output, tokens_sent) -> Trace:
        t = Trace(uuid.uuid4().hex[:8], agent_id, action, why, inputs, output, tokens_sent)
        self.traces.append(t)
        return t

    def why(self, trace_id: str) -> str:
        """Answer 'why did the agent do that?' from the decision trace."""
        t = next((x for x in self.traces if x.id == trace_id), None)
        if t is None:
            return "no such trace"
        cited = [m.text for m in self.memories if m.id in t.inputs]
        return (f"agent={t.agent_id} action={t.action}\nwhy: {t.why}\n"
                f"based on: {cited or t.inputs}\noutput: {t.output}\n"
                f"context tokens sent: {t.tokens_sent}")


# --- Agents ------------------------------------------------------------------
class Agent:
    def __init__(self, agent_id: str, role: str, pack: Datapack):
        self.id, self.role, self.pack = agent_id, role, pack


class TriageAgent(Agent):
    def classify(self, ticket: dict) -> dict:
        hits = self.pack.context_search(ticket["text"], self.id)
        known = bool(hits and hits[0]["relevance"] >= 0.18)
        out = {"ticket": ticket["id"], "known_issue": known,
               "hits": [{"id": h["memory"].id, "relevance": h["relevance"],
                         "text": h["memory"].text} for h in hits]}
        ctx = " ".join(h["memory"].text for h in hits)
        self.pack.trace(self.id, "triage",
                        "searched shared memory before solving" if known
                        else "no relevant memory; route to resolver",
                        [h["memory"].id for h in hits], json.dumps(out)[:120],
                        est_tokens(ticket["text"] + ctx))
        self.pack.conversation_add_message(self.id, ticket["id"], "triage", json.dumps(out))
        return out


class ResolverAgent(Agent):
    def solve(self, ticket: dict, triage: dict) -> dict:
        if triage["known_issue"]:
            lesson = triage["hits"][0]["text"]
            answer = f"Applying known fix from shared memory: {lesson}"
            reused, sent = True, est_tokens(ticket["text"] + lesson)
        else:
            # First time anyone sees this: full investigation, then learn.
            answer = ticket["resolution"]
            reused = False
            sent = est_tokens(ticket["text"] + ticket["investigation"])
            m = self.pack.memory_add(self.id, ticket["lesson"], kind="lesson",
                                     scope="private", confidence=0.9,
                                     source_ticket=ticket["id"])
            triage["new_memory_id"] = m.id
        tr = self.pack.trace(self.id, "resolve",
                             "reused promoted lesson" if reused else "solved from scratch, recorded lesson",
                             [h["id"] for h in triage["hits"]], answer[:120], sent)
        self.pack.conversation_add_message(self.id, ticket["id"], "resolver", answer)
        return {"answer": answer, "reused_memory": reused,
                "tokens_sent": sent, "trace_id": tr.id}


class ReviewerAgent(Agent):
    def review_and_promote(self, memory_id: str) -> bool:
        ok = self.pack.promote(memory_id, self.id)
        if ok:
            m = next(x for x in self.pack.memories if x.id == memory_id)
            v = self.pack.artifact_put("support-runbook",
                                       f"## {m.source_ticket}\n{m.text}\n", self.id)
            self.pack.trace(self.id, "artifact", "runbook updated from promoted lesson",
                            [memory_id], f"support-runbook v{v}", est_tokens(m.text))
        return ok


# --- Synthetic demo ------------------------------------------------------------
TICKETS = [
    {"id": "T-1001",
     "text": "Customer cannot login after password reset, SSO redirect loop on Chrome",
     "investigation": "Checked IdP logs, SAML clock skew, cookie SameSite, redirect chain, "
                      "session store, browser matrix, tenant config history. " * 12,
     "resolution": "Clear the stale SameSite=None session cookie set before the IdP "
                   "migration, then force one fresh SSO round-trip.",
     "lesson": "SSO redirect loop after password reset: stale SameSite=None session "
               "cookie from before IdP migration. Fix: clear cookie, force fresh SSO "
               "round-trip. Verified on Chrome."},
    {"id": "T-1042",
     "text": "User stuck in SSO redirect loop after resetting password, login never completes",
     "investigation": "unused: should be solved from shared memory",
     "resolution": "unused", "lesson": "unused"},
    {"id": "T-1077",
     "text": "Invoices export as blank PDF when the account name contains an ampersand",
     "investigation": "Reproduced export, traced XML escaping in PDF template, "
                      "checked font embedding and locale variants. " * 12,
     "resolution": "Escape ampersand in account name before PDF template rendering.",
     "lesson": "Blank invoice PDF: unescaped ampersand in account name breaks the "
               "PDF template XML. Fix: escape account name before rendering."},
]


def run_demo() -> dict:
    pack = Datapack("never-twice-support")
    triage = TriageAgent("triage-1", "triage", pack)
    resolver_a = ResolverAgent("resolver-shift-a", "resolver", pack)
    resolver_b = ResolverAgent("resolver-shift-b", "resolver", pack)  # next shift
    reviewer = ReviewerAgent("qa-reviewer", "reviewer", pack)

    results = []
    for i, ticket in enumerate(TICKETS):
        t = triage.classify(ticket)
        resolver = resolver_a if i == 0 else resolver_b
        r = resolver.solve(ticket, t)
        promoted = reviewer.review_and_promote(t["new_memory_id"]) if "new_memory_id" in t else False
        results.append({"ticket": ticket["id"], "agent": resolver.id,
                        "known_issue": t["known_issue"], "reused_memory": r["reused_memory"],
                        "tokens_sent": r["tokens_sent"], "promoted": promoted,
                        "answer": r["answer"], "trace_id": r["trace_id"]})

    # Baseline: solving T-1042 from scratch would re-send the full investigation.
    baseline = est_tokens(TICKETS[1]["text"] + TICKETS[0]["investigation"])
    reused = results[1]["tokens_sent"]
    return {"datapack": pack.name, "results": results,
            "token_efficiency": {"baseline_tokens": baseline, "with_shared_memory": reused,
                                 "reduction_pct": round(100 * (1 - reused / baseline), 1)},
            "memories": [asdict(m) for m in pack.memories],
            "traces": [asdict(t) for t in pack.traces],
            "artifacts": {k: len(v) for k, v in pack.artifacts.items()},
            "why_example": pack.why(results[1]["trace_id"])}


if __name__ == "__main__":
    print(json.dumps(run_demo(), indent=2))
