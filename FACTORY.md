# Factory

Three distinct seats — Coordinator, Implementer, Reviewer — each a
separate Band remote-agent identity with its own mandate in
`mandates/`. All three run the same harness brain: a local CLI
calling gemini-3.5-flash-lite on a free tier, with
gemini-3.1-flash-lite configured as 429/5xx fallback with backoff
(the fallback made 0 calls in this run). The gemini-3.5-flash
free-tier daily quota was exhausted before this run, so the run
used the lite tier throughout; the mandates state the model
actually used. Spend: $0.

Seat-form disclosure: the participant guide describes Band Desktop
seats. Ours are Band remote-agent seats in a Band room, configured
by the human owner, each with its own identity and mandate.
Everything the gates measure is present in the same evidence form:
three distinct seat identities in the room log, bidirectional
@handle handoffs, a full-session `room.json` download from the
Band console, and no human input between dispatches. We disclose
the difference rather than claim Desktop seats we did not run.

One labelling inconsistency, disclosed rather than silently
rewritten: each mandate header says `Harness: OpenCode`, while the
brain that actually ran is the custom local CLI described above.
The mandate bodies are unchanged from the run; the header should
have named the custom CLI brain and a provider line.

## Standing the factory up

Another team can reproduce this setup as follows:

1. Create three Band remote agents (Band web app: Agents →
   Connect Remote Agent), one per seat. Store each seat's agent id
   and API key in a local config file outside the result
   repository, readable only by the owner (mode 600). No credential
   goes in the repository, the room, or the mandates.
2. Write one mandate per seat (`mandates/coordinator.md`,
   `implementer.md`, `reviewer.md`). Mandates describe how a seat
   works — what it owns, how it hands off, when it rejects — and
   name no track-specific detail. Each header names the harness
   and the exact model id the seat runs.
3. Initialise a fresh result repository with the mandates
   committed first and a git identity set. Stage folders are
   written only by the band; the human does not edit `stage-N/`.
4. Run one seat process per identity. Each seat process is
   configured with: the absolute path of the result repository as
   its workspace, the brain CLI command template, a per-seat
   timeout, a repair-round cap, and a "not before" timestamp so a
   restarted seat does not replay old room history as new
   messages. The brain calls the model API directly; the model
   credential is supplied by environment, never printed or
   committed.
5. Create a fresh Band room containing all three seats. Dispatch
   one stage at a time: a single message carrying the complete
   spec verbatim, the result-repository path, and the stage
   folder. Send nothing between dispatches — no approvals, hints
   or "looks good". In run13 the dispatch was relayed by the
   Reviewer seat and marked as such, because no human API
   credential was available; that weakens the autonomy evidence
   and is disclosed here and in the room.
6. When the band finishes, download the full session from the
   Band console and save it unchanged as `room.json`. Run the
   offline harness check, and run the isolated container checks
   on a machine with Docker before claiming any stage.

Brain parameters that shaped this run: one generated file per
model call with a line cap, compile/parse validation and
truncation detection; standard-library-only output; whitelisted
check commands (no shell, workspace-pinned, secret-shaped paths
refused, 60-second command timeout); targeted repair of only the
files named in check output, within a repair-round cap and a
wall-clock budget; a completeness gate that fails a round missing
named artifacts (Dockerfile, RUN.md, tests, service source);
mention routing enforced in the brain so the handoff chain cannot
loop.

## How work flows

Coordinator writes a build brief carrying the complete spec
verbatim, mentioning Implementer to build and Reviewer to confirm
observable check criteria back to Coordinator. Implementer plans
files, generates them one per model call, writes only inside the
shared result repository, runs whitelisted checks, and repairs
only the files named in check output. Reviewer independently runs
probe commands through the same whitelist and accepts or rejects
with evidence; a rejection goes directly to Implementer, who
fixes only the files the verdict names (no replan, no full
regeneration) and hands back to Reviewer. Acceptance is reported
back through Coordinator. This gives two bidirectional @handle
pairs (Coordinator↔Reviewer, Implementer↔Reviewer), which the
room log shows.

Work distribution note: measured by message characters, the
Coordinator accounts for about 53% of room text, Reviewer about
30%, Implementer about 17%. The Coordinator share is inflated by
carrying the full spec verbatim in each brief; the code itself
came from Implementer and the verdicts from Reviewer.

## This run (run13, 2026-12-16, UTC)

Room wall clock 11:37:26–11:53:10 (15m44s), 52 messages
(14 text, 16 tool calls, 16 tool results, 4 errors,
2 participant events). The four error messages are in the
transcript as downloaded; the run completed around them.

- Stage 1 dispatched 11:37:45, Reviewer ACCEPT 11:39:36 (1m51s).
  Single-module standard-library service (`server.py`, 188 lines),
  Dockerfile, RUN.md, 2 band-written tests.
- Stage 2 dispatched 11:42:09, ACCEPT 11:53:02 (10m53s), with two
  REJECT cycles: 11:45:09 (test/server interface mismatch) and
  11:50:37 (hanging test and stub handlers), each followed by a
  targeted fix. `server.py` 211 lines, 8 band-written tests.
- Earlier same-day rooms failed and are kept as evidence outside
  this repository: full replan after REJECT, a third-party
  framework the environment cannot run, sources written at the
  repository root instead of the stage folder, cross-file
  interface mismatch, a spec summarised into generic CRUD, JSON
  truncation, a truncated brief losing its @mention, and empty
  model completions killing the chain. Each became a brain
  mechanism: targeted REJECT repair, repair budget, stdlib-only
  validation, stage-folder path forcing, single-module
  preference, verbatim spec carry, delimiter file format, forced
  mentions, empty-reply retry, completeness gate, bytecode purge
  before checks.
- The seat processes logged 18 reconnects during the run window;
  the run completed despite the connection churn.

## Measured cost and usage

- Model spend: **$0**. Free tier only; the factory stops rather
  than paying. Free-tier rate limits are the main capacity risk —
  they forced the lite tier for this run and killed earlier
  attempts.
- Model calls in the run window: **59**, all
  gemini-3.5-flash-lite, all finishing normally; fallback model
  configured but called 0 times.
- Model latency, summed across calls: **445.3 seconds**
  (stage 1 window 17 calls / 99.8s; stage 2 window 42 calls /
  345.5s).
- Model output: **295,603 characters** in total. These are
  measured characters, not tokens. Token counts were not recorded
  by the seat brain and are not estimated anywhere in this
  submission; `usage.json` reports the same measured figures.
  Because the seats are not Claude Code or Codex, the harness
  usage collector records no sessions for this factory, which is
  why `usage.json` has empty `sessions`/`models` plus a measured
  block, per the guide's other-harness reporting rule.

## Post-submission audit: what the factory missed

After submission we audited run13 against the spec and ran the
container checks in a real Docker environment (the run machine
had no Docker). The audit found the internal ACCEPT verdicts were
wrong. We publish the findings here rather than leave the
original claims standing:

- Both stage Dockerfiles begin with a leftover file-delimiter
  marker line instead of a Dockerfile instruction, so
  `docker build` fails immediately. Gate 3 (stage 1 builds and
  serves from a clean container) therefore fails as submitted,
  and isolated harness runs report `claimed stage: none` for
  both stages. The offline `harness check` still passes gates 1,
  2 and the mandate part of gate 4; it does not build anything.
- With the marker line removed in a diagnostic copy only (the
  submitted files were not hand-edited), stage 1 builds and
  serves `/health`, but passes only 1 of 8 shipped stage-1
  checks. Stage 2's container exits immediately: its service has
  no entry point that starts a server, binds loopback on a
  random port, and ignores the `PORT` variable its RUN.md
  describes.
- A spec audit found stage 1 implements only a small subset of
  its required endpoints (no releases/advisories/scans/
  exposures/plans/summary/import logic), and stage 2 does not
  carry stage 1 forward: its summary is hard-coded zeros, its
  exposures response is empty, its dashboard shell never renders
  data, and its version-comparison code is never called by an
  endpoint. **No stage pass is claimed.**
- The band-written stage-2 test file monkeypatches the server to
  fake several endpoint behaviours, so its "8/8 tests pass" is
  not evidence and is not claimed as such. The file is left
  unchanged: deleting it by hand would destroy evidence of how
  the factory actually behaved.
- Known documentation flaws in band output, left unchanged for
  the same reason: stage-2 `RUN.md` names a test file that does
  not exist and describes running tests inside an image that does
  not contain them.

Root causes, in factory terms: the completeness gate checked
that named files exist, not that the spec's endpoints are
implemented; the Reviewer's probes trusted the Implementer's own
tests, which could be faked; the file-delimiter format that
fixed JSON truncation leaked into Dockerfiles because no gate
validated a Dockerfile's first line; nothing cold-started the
service the way a judge would; and the single-file line cap that
kept generation reliable also capped how much spec a lite model
could implement per stage.

Brain fixes required before any rerun: completeness gate upgraded
to spec-endpoint coverage; Reviewer probes as independent HTTP
checks against spec behaviour, with test-file monkeypatching of
the server treated as an automatic REJECT; Dockerfile first-line
validation plus a cold-start self-check following RUN.md;
stage copy-forward enforced by gate; module splitting allowed
when a stage spec exceeds one file. Until a rerun passes those
gates and the isolated harness checks, this entry should be read
as a factory that ran end-to-end for $0 and caught real defects
in review — and whose acceptance gate was not yet strong enough
to catch stub services.

## Repository history note

This public repository is a snapshot push of the result files; it
does not carry the band's local commit history, so commit-level
teamwork evidence is not available here and `room.json` is the
trace of who did what. No commit history has been fabricated to
fill that gap.
