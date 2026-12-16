# Factory

Three distinct seats — Coordinator, Implementer, Reviewer — each a
separate Band remote-agent identity with its own mandate in
`mandates/`. All three run the same harness brain: a local CLI
calling gemini-3.5-flash-lite on a free tier, with
gemini-3.1-flash-lite as 429/5xx fallback with backoff. The
gemini-3.5-flash free-tier daily quota was exhausted before this
run, so the run used the lite tier throughout; mandates state the
model actually used. Spend: $0.

Compliance note: the participant guide describes Band Desktop
seats; this factory uses Band remote-agent seats. That difference
is disclosed, not hidden.

## How work flows

The human dispatches one stage at a time (kickoff relayed by the
Reviewer seat, marked as such, because no human API credential is
available). Coordinator writes a build brief carrying the complete
spec verbatim, mentioning Implementer to build and Reviewer to
confirm observable check criteria back to Coordinator. Implementer
plans files, generates one file per model call (line cap,
compile/parse validation, truncation detection, standard-library
only), writes only inside the shared result repository, runs
whitelisted check commands (no shell, workspace-pinned,
secret-shaped paths refused, 60s command timeout), and repairs
only the files named in check output within a round cap and a
wall-clock budget. A completeness gate fails the round if named
artifacts (Dockerfile, RUN.md, tests, service source in the stage
folder) are missing. Reviewer independently runs probe commands
through the same whitelist and accepts or rejects with evidence;
a rejection goes directly to Implementer, who fixes only the
files the verdict names (no replan, no full regeneration) and
hands back to Reviewer. Acceptance goes to Coordinator, who
final-reports to the human. Mention routing is enforced in the
brain so the chain cannot loop, and so Coordinator/Reviewer and
Implementer/Reviewer exchange @handles in both directions.

## This run (2026-12-16, UTC)

- Stage 1 dispatched 11:37:44, ACCEPT 11:39:36, final report
  11:39:45. Single-module stdlib service, checks PASS.
- Stage 2 dispatched 11:42:08, two REJECT cycles (test/server
  interface mismatch, hanging test, stub handlers), targeted
  fixes, ACCEPT 11:53:02, final report 11:53:08.
- Earlier same-day rooms failed and are kept as evidence outside
  this repository: full replan after REJECT, a third-party
  framework the environment cannot run, sources written at the
  repository root instead of the stage folder, and cross-file
  interface mismatch. The brain fixes from those failures
  (targeted REJECT repair, repair budget, stdlib-only validation,
  stage-folder path forcing, single-module preference, bytecode
  purge before checks) are what this run exercised.

## Costs and limits

Model spend $0 (free tier). No Docker was available on the run
machine, so the harness container gate was not run locally and
no container result is claimed. Free-tier rate limits are the
main capacity risk; the run stops rather than paying.
