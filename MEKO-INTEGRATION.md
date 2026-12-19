# Meko integration — live adapter

Status (19 Dec 2026): free Meko Cloud account created, datapack
`never-twice-support` created, API key generated in the portal
(Settings > API Keys, shown once / downloaded by the account owner).
The key value is **not** in this repo, chat, or any file here — it is
supplied at runtime via the `MEKO_API_KEY` environment variable only.

## Adapter: `meko_adapter.py` (zero dependencies, stdlib only)

Talks to the documented Meko MCP endpoint `https://mcp.mekodata.ai/mcp`
(JSON-RPC 2.0 streamable HTTP, `Authorization: Bearer …` + mandatory
`User-Agent`; session id captured from `Mcp-Session-Id`; plain-JSON and
SSE responses both parsed). Tool names/inputs per
https://docs.mekodata.ai/reference/mcp-server/ ; datapack REST reference:
https://docs.mekodata.ai/reference/datapack-api/ (memory, conversation
capture and search stay on MCP, so the adapter is MCP-only).

| Demo call | Live Meko tool |
|---|---|
| `memory_add(agent, text, confidence…)` | `memory_add` (metadata: kind/confidence/ticket) |
| `context_search(query, agent)` | `context_search` (memory/knowledge/conversation buckets, relevance-scored) |
| `conversation_add_message(...)` | `conversation_create` (session per ticket) + `conversation_add_message` |
| `promote(memory_id, approver)` | confidence gate ≥ 0.7 in our code, then `memory_promote` |
| `artifact_put(name, content)` | `artifact_put` (base64, versioned filename, content hash) |
| datapack resolution | `datapack_search` by exact name, or `MEKO_DATAPACK_ID` |

Notes from the docs honoured in code: no tool-level `scope` argument
(retired in MCP v2.1.0); `datapack_id` selects the datapack per call
(one shared MCP URL for every datapack); free-tier meters apply
(1,000 context searches, 10,000 memory adds, 1,000 conversation turns).

## Run it live

```sh
export MEKO_API_KEY=...                 # from the portal, never committed
export MEKO_DATAPACK_NAME=never-twice-support
python3 meko_adapter.py                 # resolve datapack + smoke search
python3 meko_adapter.py --live-demo     # full 4-agent demo on Meko Cloud
python3 tests/test_meko_adapter.py      # offline adapter tests (fake MCP)
```

An MCP-client config example is in `mcp.json.example`.

## Honest verification status

Adapter logic is unit-tested against a fake MCP transport implementing
the documented tool shapes (initialize, session header, SSE parsing,
promotion gate, bucket normalisation). The first **live** run still
needs the account owner to export the downloaded key in their shell —
until then, live numbers are not claimed; the 84.2% token figure is
from the reproducible offline demo (`never_twice.py`).
