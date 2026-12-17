# Ameon Factory — Exposure (rerun)

Team: Ameon (solo human owner) with a three-seat agent band
(Coordinator, Implementer, Reviewer).
Track: Exposure. Stage 1 was built and verified in one fresh room
(2026-12-17 UTC). Stage 2 was dispatched in the same room but did
not complete; no stage-2 folder is submitted. Stages 3–4 were not
attempted.

This repository replaces an earlier submission (run13,
2026-12-16) whose stage services a post-submission audit found to
be incomplete stubs with unbuildable Dockerfiles
(`claimed stage: none` for both stages). The factory brain was
rebuilt after that audit; `FACTORY.md` documents what changed and
what the rerun actually did, including its failures.

## How to read this repository

- `FACTORY.md` — the factory: seat setup, deterministic gates,
  measured time and spend, and an honest account of the stage-2
  failure.
- `mandates/` — one generic mandate per seat, headers naming the
  real harness, model and provider each seat ran.
- `room.json` — the full Band session download for the rerun room,
  saved unchanged.
- `usage.json` — measured model usage (calls, tokens, estimated
  credit cost). The seats ran a custom CLI brain, not Claude Code
  or Codex, so the harness usage collector records no sessions.
- `stage-1/` — the service the band produced, with its own
  `Dockerfile` and `RUN.md`. Band output, not hand-edited.

The presentation PDF and demo video are submitted through the
event form, not stored in this repository.

## Verified status (2026-12-17)

- Stage 1, isolated harness run in a real Docker environment
  (no outbound network, 2 vCPU / 3 GiB limits): stage-1 suite
  **8/8 checks passed**, `highest contiguous stage: 1`,
  **`claimed stage: 1` on the shipped checks**. Run twice
  (15:40 UTC and again 18:23 UTC on the final tree), same result.
  The shipped checks are a portion of the full judging suite;
  a full-suite pass is not claimed.
- Stage 2: dispatched 15:40 UTC, did not reach a Reviewer ACCEPT.
  The attempt is documented in `FACTORY.md`; its partial artifacts
  were removed by the human at packaging time and are not part of
  this submission.
- Cash spend: $0. Model calls ran on free promotional credits;
  estimated consumption is reported in `usage.json`.
