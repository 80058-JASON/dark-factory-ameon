# Ameon Factory — Exposure

Team: Ameon (solo human owner) with a three-seat agent band
(Coordinator, Implementer, Reviewer).
Track: Exposure. Stages 1–2 were attempted in one room (run13,
2026-12-16 UTC); stages 3–4 were not attempted.

## How to read this repository

- `FACTORY.md` — the factory: seat setup, how work flows, measured
  time and spend, failures it caught, and the post-submission audit
  that found the stage services incomplete.
- `mandates/` — one generic mandate per seat
  (`coordinator.md`, `implementer.md`, `reviewer.md`).
- `room.json` — the full Band session download for run13
  (52 messages), saved unchanged.
- `usage.json` — measured model usage. The seats ran a custom CLI
  brain on a free-tier model, not Claude Code or Codex, so the
  harness usage collector records no sessions; measured calls,
  latency and spend are reported there and in `FACTORY.md`.
  Token counts were not recorded and are not estimated.
- `stage-1/`, `stage-2/` — the services the band produced, each with
  its own `Dockerfile` and `RUN.md`. These folders are band output
  and are not hand-edited.

The presentation PDF and demo video are submitted through the event
form, not stored in this repository.

## Verified status (post-submission audit, 2026-12-17)

Stated plainly so this repository does not claim more than it is:

- Offline `harness check` passes: gates 1, 2 and the mandate part
  of gate 4. Gate 3 is not checked by that command.
- In a real Docker environment, both stage Dockerfiles fail to
  build: their first line is a leftover file-delimiter marker, not
  a Dockerfile instruction. Isolated harness runs therefore report
  `claimed stage: none` for both stages.
- A spec audit found both services incomplete relative to their
  stage specifications (stage 1 implements only a small subset of
  its endpoints; stage 2 does not carry stage 1 forward and its
  container entry point does not start a server). The band's
  internal ACCEPT verdicts in `room.json` do not match the spec,
  and **no stage pass is claimed**.
- Model spend was $0 (free tier only).

`FACTORY.md` documents what the factory did, what it caught, what
it missed, and the brain-level fixes required before any rerun.
