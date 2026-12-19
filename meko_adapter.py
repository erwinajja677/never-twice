"""Live Meko adapter for Never Twice (Meko Cloud, MCP over HTTPS).

Talks to the documented Meko MCP endpoint https://mcp.mekodata.ai/mcp
(JSON-RPC 2.0, streamable HTTP) with a user API key from the environment.
The key is never hardcoded, logged, or written to disk:

    export MEKO_API_KEY=...            # portal: Settings > API Keys
    export MEKO_DATAPACK_ID=...        # or MEKO_DATAPACK_NAME=never-twice-support
    python3 meko_adapter.py            # resolve datapack + smoke-test search
    python3 meko_adapter.py --live-demo

Tool names/inputs follow https://docs.mekodata.ai/reference/mcp-server/ :
context_search, memory_add, memory_promote, conversation_create,
conversation_add_message, artifact_put, datapack_search, track_token_usage.
Datapack management also exists over REST (https://api.mekodata.ai/api/v1);
memory/conversation/search stay on MCP, so this adapter is MCP-only.
Zero dependencies: stdlib urllib only.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass

MCP_URL = os.environ.get("MEKO_MCP_URL", "https://mcp.mekodata.ai/mcp")
USER_AGENT = "never-twice/1.0"  # Meko rejects requests without a User-Agent


class MekoError(RuntimeError):
    pass


def _parse_rpc_body(raw: bytes) -> dict:
    """Accept a plain JSON body or an SSE stream of `data:` lines."""
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    last: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            try:
                last = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
    return last


class MekoMCPClient:
    """Minimal MCP streamable-HTTP client (initialize + tools/call)."""

    def __init__(self, api_key: str, url: str = MCP_URL, transport=None):
        if not api_key:
            raise MekoError("MEKO_API_KEY is not set")
        self.api_key = api_key
        self.url = url
        self.session_id: str | None = None
        self._seq = 0
        self._initialized = False
        # transport(method, url, headers, body_bytes) -> (status, headers, raw)
        self._transport = transport or self._urllib_transport

    @staticmethod
    def _urllib_transport(method, url, headers, body):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers or {}), e.read()

    def _rpc(self, method: str, params: dict | None = None, notify: bool = False):
        self._seq += 1
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if not notify:
            payload["id"] = self._seq
        if params is not None:
            payload["params"] = params
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        status, resp_headers, raw = self._transport(
            "POST", self.url, headers, json.dumps(payload).encode())
        sid = resp_headers.get("Mcp-Session-Id") or resp_headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        if notify:
            return None
        body = _parse_rpc_body(raw)
        if status >= 400 or "error" in body:
            err = body.get("error", {})
            detail = err.get("message") or repr(raw[:200])
            raise MekoError(f"{method} failed: HTTP {status} {detail}")
        return body.get("result", {})

    def initialize(self) -> dict:
        if self._initialized:
            return {}
        result = self._rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "never-twice", "version": "1.0"},
        })
        self._rpc("notifications/initialized", {}, notify=True)
        self._initialized = True
        return result

    def call_tool(self, name: str, arguments: dict) -> dict:
        self.initialize()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise MekoError(f"tool {name} error: {result.get('content')}")
        # MCP tools return content blocks; Meko puts JSON in a text block.
        for block in result.get("content", []) or []:
            if block.get("type") == "text":
                try:
                    return json.loads(block["text"])
                except (json.JSONDecodeError, KeyError):
                    return {"text": block.get("text", "")}
        return result.get("structuredContent") or result


@dataclass
class LiveMemory:
    id: str
    agent_id: str
    text: str
    kind: str = "lesson"
    scope: str = "private"
    confidence: float = 0.9
    source_ticket: str = ""


class MekoDatapack:
    """Same surface as never_twice.Datapack, backed by live Meko Cloud.

    Traces are kept locally for the demo's `why()` view and also written to
    Meko as conversation turns; token usage is reported via
    track_token_usage when a conversation exists.
    """

    def __init__(self, client: MekoMCPClient, datapack_id: str,
                 name: str = "never-twice-support"):
        self.client = client
        self.datapack_id = datapack_id
        self.name = name
        self.memories: list[LiveMemory] = []
        self.traces: list = []
        self.artifacts: dict[str, list[dict]] = {}
        self._conversations: dict[str, str] = {}  # ticket_id -> conversation_id

    # -- datapack resolution -------------------------------------------------
    @classmethod
    def from_env(cls) -> "MekoDatapack":
        client = MekoMCPClient(os.environ.get("MEKO_API_KEY", ""))
        datapack_id = os.environ.get("MEKO_DATAPACK_ID", "").strip()
        name = os.environ.get("MEKO_DATAPACK_NAME", "never-twice-support")
        if not datapack_id:
            found = client.call_tool("datapack_search", {"name": name, "limit": 5})
            packs = found.get("datapacks") or found.get("items") or []
            match = next((p for p in packs
                          if (p.get("name") or p.get("datapack_name")) == name), None)
            if not match:
                raise MekoError(f"datapack {name!r} not found; create it in the "
                                "portal or set MEKO_DATAPACK_ID")
            datapack_id = match.get("datapack_id") or match.get("id")
        return cls(client, datapack_id, name)

    # -- Meko-surface calls ----------------------------------------------------
    def memory_add(self, agent_id, text, kind="lesson", scope="private",
                   confidence=0.8, source_ticket="") -> LiveMemory:
        out = self.client.call_tool("memory_add", {
            "text": text, "agent_id": agent_id, "datapack_id": self.datapack_id,
            "metadata": {"kind": kind, "confidence": confidence,
                         "source_ticket": source_ticket, "app": "never-twice"},
        })
        mem_id = str(out.get("memory_id") or out.get("id") or uuid.uuid4().hex[:8])
        m = LiveMemory(mem_id, agent_id, text, kind, scope, confidence, source_ticket)
        self.memories.append(m)
        return m

    def _conversation(self, agent_id: str, ticket_id: str) -> str:
        if ticket_id not in self._conversations:
            out = self.client.call_tool("conversation_create", {
                "agent_id": agent_id, "session_id": f"never-twice-{ticket_id}",
                "datapack_id": self.datapack_id, "title": f"Ticket {ticket_id}",
            })
            self._conversations[ticket_id] = str(
                out.get("conversation_id") or out.get("id") or ticket_id)
        return self._conversations[ticket_id]

    def conversation_add_message(self, agent_id, ticket_id, role, text):
        conv = self._conversation(agent_id, ticket_id)
        self.client.call_tool("conversation_add_message", {
            "conversation_id": conv, "agent_id": agent_id,
            "datapack_id": self.datapack_id,
            "input": f"[{role}] ticket {ticket_id}",
            "output": text,
            "seed": f"{ticket_id}-{role}-{uuid.uuid4().hex[:8]}",
        })

    def context_search(self, query: str, agent_id: str, limit: int = 3) -> list[dict]:
        out = self.client.call_tool("context_search", {
            "query": query, "agent_id": agent_id,
            "datapack_id": self.datapack_id, "limit": limit,
        })
        hits: list[dict] = []
        # Buckets: memory / knowledge_base / conversation (docs: check each).
        for bucket in ("memory", "knowledge_base", "conversation"):
            section = out.get(bucket) or {}
            rows = section.get("results") if isinstance(section, dict) else section
            for row in rows or []:
                text = row.get("text") or row.get("content") or row.get("memory") or ""
                score = row.get("score", row.get("relevance", 0.5))
                mem = LiveMemory(str(row.get("memory_id") or row.get("id") or "?"),
                                 agent_id, text, scope="shared")
                hits.append({"memory": mem, "relevance": round(float(score), 3),
                             "source": bucket})
        hits.sort(key=lambda h: -h["relevance"])
        return hits[:limit]

    def promote(self, memory_id: str, approver: str) -> bool:
        m = next((x for x in self.memories if x.id == memory_id), None)
        if m is None or m.scope == "shared" or m.confidence < 0.7:
            return False  # governance gate stays in our code, as designed
        self.client.call_tool("memory_promote", {
            "memory_ids": [memory_id], "agent_id": approver,
            "datapack_id": self.datapack_id,
        })
        m.scope = "shared"
        from never_twice import est_tokens
        self.trace(approver, "promote",
                   f"lesson {m.id} verified, safe for every agent",
                   [m.id], "shared", est_tokens(m.text))
        return True

    def artifact_put(self, name: str, content: str, agent_id: str) -> int:
        versions = self.artifacts.setdefault(name, [])
        version = len(versions) + 1
        out = self.client.call_tool("artifact_put", {
            "filename": f"{name}-v{version}.md",
            "content_base64": base64.b64encode(content.encode()).decode(),
            "content_type": "text/markdown", "agent_id": agent_id,
            "datapack_id": self.datapack_id,
        })
        versions.append({"version": version, "content": content, "by": agent_id,
                         "content_hash": out.get("content_hash")})
        return version

    def trace(self, agent_id, action, why, inputs, output, tokens_sent):
        from never_twice import Trace
        t = Trace(uuid.uuid4().hex[:8], agent_id, action, why, inputs,
                  output, tokens_sent)
        self.traces.append(t)
        return t

    def why(self, trace_id: str) -> str:
        t = next((x for x in self.traces if x.id == trace_id), None)
        if t is None:
            return "no such trace"
        cited = [m.text for m in self.memories if m.id in t.inputs]
        return (f"agent={t.agent_id} action={t.action}\nwhy: {t.why}\n"
                f"based on: {cited or t.inputs}\noutput: {t.output}\n"
                f"context tokens sent: {t.tokens_sent}")


def run_live_demo() -> dict:
    """Same synthetic tickets as the offline demo, against live Meko."""
    from never_twice import (TICKETS, ResolverAgent, ReviewerAgent,
                             TriageAgent, est_tokens)
    pack = MekoDatapack.from_env()
    triage = TriageAgent("triage-1", "triage", pack)
    resolver_a = ResolverAgent("resolver-shift-a", "resolver", pack)
    resolver_b = ResolverAgent("resolver-shift-b", "resolver", pack)
    reviewer = ReviewerAgent("qa-reviewer", "reviewer", pack)
    results = []
    for i, ticket in enumerate(TICKETS):
        t = triage.classify(ticket)
        resolver = resolver_a if i == 0 else resolver_b
        r = resolver.solve(ticket, t)
        promoted = (reviewer.review_and_promote(t["new_memory_id"])
                    if "new_memory_id" in t else False)
        results.append({"ticket": ticket["id"], "agent": resolver.id,
                        "known_issue": t["known_issue"],
                        "reused_memory": r["reused_memory"],
                        "tokens_sent": r["tokens_sent"], "promoted": promoted,
                        "answer": r["answer"], "trace_id": r["trace_id"]})
    baseline = est_tokens(TICKETS[1]["text"] + TICKETS[0]["investigation"])
    reused = results[1]["tokens_sent"]
    return {"datapack": pack.name, "datapack_id": pack.datapack_id,
            "results": results,
            "token_efficiency": {"baseline_tokens": baseline,
                                 "with_shared_memory": reused,
                                 "reduction_pct": round(100 * (1 - reused / baseline), 1)},
            "why_example": pack.why(results[1]["trace_id"])}


if __name__ == "__main__":
    if "--live-demo" in sys.argv:
        print(json.dumps(run_live_demo(), indent=2))
    else:
        pack = MekoDatapack.from_env()
        hits = pack.context_search("SSO redirect loop after password reset",
                                   "triage-1")
        print(json.dumps({"datapack": pack.name, "datapack_id": pack.datapack_id,
                          "smoke_search_hits": len(hits)}, indent=2))
