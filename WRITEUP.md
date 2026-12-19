# Never Twice — submission write-up (English, ready to paste)

**Theme:** 02 Agentic support — Never Solve It Twice

**One-liner:** Four support agents share one Meko datapack, so a fix learned
on one shift resolves the same ticket instantly on the next — with a
decision trace proving why, and token cost measured before/after.

## Problem
Support knowledge dies in closed tickets. When the same SSO redirect loop
returns next shift, a different agent re-runs the whole investigation:
IdP logs, cookie checks, browser matrix. Same answer, full price, slower
customer.

## Solution
- **Triage agent** runs `context_search` on the datapack before solving;
  hits come back relevance-scored, so only the useful slice is sent.
- **Resolver agent** solves genuinely new issues and writes the lesson with
  `memory_add` as private memory (agent-labelled, confidence-scored).
- **QA reviewer agent** is the promotion gate: verified lessons move
  private → shared; low-confidence guesses never pollute team knowledge.
  Each promotion versions the support-runbook artifact.
- **Next-shift resolver** retrieves the promoted lesson and answers from it,
  citing the memory ID.
- Every action writes a **decision trace** (who, what, why, cited memories,
  tokens sent) and the conversation is stored verbatim — auditability is a
  by-product, not a report someone writes later.

## Use of Meko (30%)
Conversations, private→shared memory, relevance-scored knowledge search,
decision tracing and versioned artifacts — all in one governed datapack,
shared by every agent. Promotion is governed in code, not by hoping agents
share nicely.

## Measured impact
On the synthetic demo, the repeat ticket resolves with 84.2% fewer context
tokens than the from-scratch baseline at equal answer quality (the verified
fix, cited). Numbers are printed by the demo and reproducible offline.

## Honest scope
Demo data is synthetic. The datapack interface runs locally so judges can
reproduce without keys, and `meko_adapter.py` implements the same calls
against live Meko Cloud MCP (datapack `never-twice-support`, key via env
only, unit-tested against the documented tool shapes; first authenticated
live run pending the owner's key export). AI-assisted build, disclosed.
