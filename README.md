# Never Twice — support agents that never solve the same ticket twice

ContextCon: Remember Everything (YugabyteDB / HackerEarth), theme 02
**Agentic support — "Never Solve It Twice"**, with auditability (07) and
token-efficiency (08) measured on the same build.

## Problem
Support agents (human or AI) re-investigate issues another agent already
solved last shift. The fix lives in a closed ticket, a chat thread, or
someone's head — so the next agent pays the full investigation cost again.

## How it works
Four agents share one governed **datapack** (Meko context layer):

1. **Triage** searches shared memory *before* solving and scores relevance.
2. **Resolver (shift A)** solves a new issue from scratch and records the
   lesson as *private* memory.
3. **QA reviewer** verifies and *promotes* the lesson private → shared
   (confidence gate ≥ 0.7); the support runbook artifact is versioned.
4. **Resolver (shift B)** — a different agent — hits the same issue, retrieves
   the promoted lesson, and resolves immediately.

Every step writes a **decision trace** (agent, action, why, cited memory IDs,
context tokens sent), so "why did the agent do that?" is answerable in
seconds. Conversations, memory, knowledge search, traces and versioned
artifacts all live in the datapack — the full Meko context surface.

## Run the demo (offline, zero dependencies)
```sh
python3 never_twice.py     # JSON: per-ticket results, token metrics, traces
python3 -m pytest tests/   # or: python3 -c "import tests.test_never_twice"
```
All tickets/customers are synthetic. The local `Datapack` class mirrors the
Meko calls for key-free reproduction; the live wiring is `meko_adapter.py`.

## Run against live Meko Cloud
```sh
export MEKO_API_KEY=...   # portal Settings > API Keys; never commit it
export MEKO_DATAPACK_NAME=never-twice-support
python3 meko_adapter.py --live-demo
```
See `MEKO-INTEGRATION.md` for the tool mapping and verification status.

## Measured result (synthetic demo)
Ticket T-1042 (same SSO loop, next shift) resolved from shared memory with
**84.2% fewer context tokens (385 → 61)** than re-running the full investigation
(exact numbers printed by the demo). Quality is held equal: the answer is
the verified fix, cited by memory ID in the trace.

## Files
- `never_twice.py` — datapack, agents, synthetic demo
- `meko_adapter.py` — live Meko Cloud MCP adapter (env-only key)
- `tests/` — offline demo tests + adapter tests (fake MCP transport)
- `WRITEUP.md` — submission write-up
- `VIDEO-SCRIPT.md` — <5 minute demo script
- `MEKO-INTEGRATION.md` — mapping to Meko MCP / datapack setup
- `SUBMISSION.md` — rules checklist + registration steps
