# Factory

Three distinct seats — Coordinator, Implementer, Reviewer — each a
separate Band remote-agent identity with its own mandate in
`mandates/`. All three run the same harness brain: a local CLI
(`llm_cli.py`) calling gemini-3.5-flash on a free tier, with
gemini-3.5-flash-lite and gemini-3.1-flash-lite as 429/5xx fallbacks
with backoff. Spend so far: $0.

## How work flows

The human dispatches one stage at a time. Coordinator writes a build
brief and carries the complete task/spec verbatim into the handoff
(summarising a spec away was an observed failure). Implementer writes
files into the shared result repository through a delimiter format,
runs whitelisted check commands (no shell, workspace-pinned,
secret-shaped paths refused), and repairs failures for up to six
rounds; a completeness gate fails the round if named artifacts
(Dockerfile, RUN.md, tests, service source in the stage folder) are
missing, so empty checks can never pass. Reviewer independently runs
probe commands through the same whitelist and accepts or rejects with
evidence. Coordinator re-dispatches on rejection and final-reports to
the human on acceptance. Mention routing is enforced in the brain so
the chain cannot loop: briefs only wake Implementer, handoffs only
Reviewer, verdicts only Coordinator, final reports wake no seat.

## What failed while building the factory

- Free coding-CLI models timed out entirely; a direct model API brain
  replaced them.
- A lite-tier model produced generic CRUD instead of the spec; the
  seats moved to the full flash tier.
- JSON file payloads truncated on large services; delimiter blocks
  replaced them.
- Long briefs were truncated and lost their @mention, misrouting the
  handoff; mentions are now forced at the end and truncation keeps
  head and tail.
- Empty model completions ended two chains; they are now treated as
  transient and retried on the fallback model.
- Stale bytecode made repaired code fail its own tests; check runs
  disable bytecode writing.

## Costs and time

Model spend $0 (free tier). Stage 1 took about 12 minutes of room
time across two implementer rounds, including one rejection cycle.
Free-tier rate limits (429) are the main capacity risk; fallbacks and
backoff are built in, and the run stops rather than paying.
