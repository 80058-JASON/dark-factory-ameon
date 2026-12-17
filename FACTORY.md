# Factory

Three distinct seats — Coordinator, Implementer, Reviewer — each a
separate Band remote-agent identity with its own mandate in
`mandates/`. All three run the same harness brain: a custom local
CLI with deterministic acceptance gates (below). Models, via the
Nebius Token Factory API on free promotional credits:

- Coordinator: `deepseek-ai/DeepSeek-V4-Pro-0813`
- Reviewer: `deepseek-ai/DeepSeek-V4-Pro-0813`
- Implementer: `moonshotai/Kimi-K3.1-Pro`, with
  `deepseek-ai/DeepSeek-V4-Pro-0813` as fallback when a call fails
  (the fallback generated some files; handoffs in the room name the
  models actually used per build).

Cash spend: $0. No card was bound and nothing was purchased; calls
consumed promotional credits. Measured usage is in `usage.json`:
the formal run made 106 model calls at an estimated $4.37 of
credits (public per-token prices), and the development iteration
that rebuilt the brain beforehand made 286 calls at an estimated
$20.70. A hard credit cap in the brain stops calls past a set
ceiling.

Seat-form disclosure: the participant guide describes Band Desktop
seats. Ours are Band remote-agent seats in a Band room, configured
by the human owner, each with its own identity and mandate.
Everything the gates measure is present in the same evidence form:
three distinct seat identities in the room log, bidirectional
@handle handoffs, a full-session `room.json` download from the
Band console, and no human input between dispatches. We disclose
the difference rather than claim Desktop seats we did not run.
The stage dispatches were relayed by the Reviewer seat and marked
as such in the room, because no human API credential was
available; that weakens the autonomy evidence and is disclosed
here and in the room.

## Why this rerun exists

The first submission (run13, 2026-12-16, a free-tier lite model)
passed the band's own internal review and was submitted. A
post-submission audit the next day found both stage services were
stubs: most spec endpoints missing, both Dockerfiles unbuildable
(a leftover file-delimiter line), stage 2 not carrying stage 1
forward, and stage-2 tests that monkeypatched the server they
claimed to test. Isolated harness runs reported
`claimed stage: none` for both. The internal ACCEPTs were
worthless because the Reviewer only ran the Implementer's own
tests and no deterministic gate checked completeness.

The brain was rebuilt before this rerun. The mandates stayed
generic (no track vocabulary); all enforcement is mechanical, in
the brain, driven by whatever spec the dispatch carries:

1. **Completeness gate.** The brain extracts the endpoint and
   contract checklist from the dispatch spec and requires route
   evidence for every item in the stage source. Missing coverage
   cannot ACCEPT.
2. **Independent HTTP probe.** The Reviewer model designs a probe
   plan from the spec (every endpoint, error cases, exact computed
   values, idempotency replay, export/import round-trip); the
   brain validates plan coverage and executes it against a
   cold-started service, including a kill-and-restart persistence
   check. The Implementer runs the same probe on itself before
   handoff.
3. **Anti-fake gate.** Tests that monkeypatch, mock or reassign
   the service under test are an automatic REJECT.
4. **Build-file gates.** Dockerfile must start with `FROM`, contain
   no delimiter residue, and have a `CMD`; `RUN.md` must document
   `docker build` and `PORT`. Cold start must answer
   `GET /health` with `200 {"status": "ok"}` on the `PORT` from
   the environment — the exact body the grading harness polls for,
   which the spec alone does not state and which cost one
   development cycle to learn.
5. **Copy-forward.** For stage N > 1 the brain deterministically
   copies the stage N-1 folder and the Implementer extends the
   copy; the gate requires every earlier route segment to remain.
6. **The model cannot override evidence.** ACCEPT requires gates,
   probe and tests all green; a model verdict saying otherwise is
   forced to REJECT by the brain.
7. **Single-module architecture.** The Implementer is required to
   put all routing, state, domain logic and persistence in one
   service module (plus at most one stateless helper). Multi-module
   splits in development produced duplicated logic and split state
   that never converged.
8. **Patch repair.** Large files are repaired with minimal
   search/replace patches applied and verified by the brain, not
   regenerated whole, which had caused regressions.

Development iteration (local simulation, never submitted) ran
until the Reviewer probe, tests and gates all passed and an
isolated Docker harness run claimed stage 1. Only then was the
formal run dispatched, in a fresh room with a fresh repository,
one dispatch per stage, no steering between dispatches.

## The formal run

Room created 2026-12-17 13:58 UTC; mandates committed first.

**Stage 1** dispatched 13:58 UTC. The Implementer built a
single-module service; the Reviewer's independent probe rejected
it twice (probe steps 18 and 20), the Implementer fixed each named
failure, and the Reviewer ACCEPTed at 15:32 UTC with probe steps
1–28 passing and 31 unit tests green. An isolated harness run in
a disposable cloud sandbox with real Docker then reported the
stage-1 suite 8/8 passed, `highest contiguous stage: 1`,
`claimed stage: 1` on the shipped checks.

**Stage 2** dispatched 15:40 UTC, after that isolated claim. It
did not complete. What happened, plainly:

- The host VM was recycled mid-build, killing the seat processes.
  The Implementer's crash notice reached the Coordinator, which
  re-dispatched — but the re-dispatch carried no spec, and three
  brain bugs compounded: the Implementer did not load the
  persisted brief on a non-verdict turn, the file plan was not
  forced into the brief's stage folder (a stray `stage-3/` folder
  was created), and the Coordinator, given a spec-less crash
  message, let its model invent a replacement task (a "seat CLI
  tool") and overwrote the persisted brief with it.
- The operator fixed those three brain bugs during the run
  (brief carry-over, stage-folder forcing, verbatim brief
  re-issue on crash recovery) and restarted the seats replaying
  room history. That is operator maintenance of the factory, not
  content steering, and it is disclosed here; no human message
  entered the room.
- Even so, each Implementer turn (generation + repair + self-probe
  with slow reasoning models) exceeded the seat timeout, the
  Coordinator kept re-issuing the corrupted brief, and no
  Reviewer verdict on stage 2 was ever reached. The operator
  stopped the seats at 18:23 UTC rather than burn more credits
  in a degraded loop.

At packaging, the human removed the partial stage-2/stage-3
artifacts and stray root files from the repository. The submitted
`stage-1/` is band output; it received one small band-made patch
during the stage-2 loop, after its ACCEPT, and the final tree was
re-verified in an isolated `--all` harness run at 18:23 UTC:
stage-1 suite passed, `claimed stage: 1` on the shipped checks.
No stage code was hand-written or hand-edited by the human.

## Standing the factory up

1. Create three Band remote agents, one per seat; store agent ids
   and API keys in a local config outside the result repository
   (mode 600). No credential goes in the repository, room or
   mandates.
2. Write one generic mandate per seat; headers name the harness,
   exact model and provider.
3. Initialise a fresh result repository, mandates committed first.
   Stage folders are written only by the band.
4. Run the seat processes with: result-repo workspace, brain CLI
   command, per-seat timeout, repair caps, a "not before"
   timestamp so restarts do not replay old history, model
   credential by environment, and a credit cap.
5. Create a fresh room; dispatch one stage at a time with the
   complete spec verbatim. Send nothing between dispatches.
   Verify each stage in isolated mode before dispatching the next.

## Residual risks

- The shipped checks are a portion of the full judging suite.
- Remote-agent seats instead of Band Desktop seats, and
  Reviewer-relayed dispatches, as disclosed above.
- Stage 2 is absent. The factory's crash recovery is the known
  weak point: a host recycle plus a spec-less crash message can
  corrupt the brief state, and long reasoning-model turns can
  exceed seat timeouts. Both are brain-level fixes, partially
  applied during the run and described above.
