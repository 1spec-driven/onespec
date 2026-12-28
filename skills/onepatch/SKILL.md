---
name: onepatch
description: Take an unplanned fix or change from report to delivery — diagnose, confirm with the author, run test-fail-fix-reflect, and deliver to the working tree or as a PR.
---

Before any other step, run `onespec --version` and compare its major and minor numbers with the adjacent
`VERSION` file. If the command is missing or fails, or those numbers differ, stop and name `onespec --version`.
Give the commands `uv tool install 'onespec[telemetry]==<version>'` and then `onespec skills install`, using
the full version from `VERSION`. The Git alternative is
`uv tool install "git+https://github.com/1spec-driven/onespec@v<version>"`, followed by
`onespec skills install`.


# One Patch

Given a problem description, a failing test, or a failed GitHub Actions job, diagnose it, confirm the remedy with the author, fix it, and deliver — either to the working tree or as a pull request with every blocking check green.

## Input

The input is one of:

- a **description** of the problem;
- a **failing test**;
- a failed GitHub Actions **job**: a job id, run id, or run/job URL.

A failing test is run first, before any diagnosis, to confirm what fails. For CI input, read [ci.md](ci.md) for job resolution and triage.

## Fix or change

Say which one this is. A **fix** repairs a defect and runs the full test-fail-fix-reflect cycle below. A **change** alters intended behavior and skips reflect: there is no defect the process should have caught.

## Delivery

CI input defaults to PR delivery; anything else defaults to the working tree. The author may override either way.

Work starts in a clean tree unless the author says to add to dirty work. PR delivery works in its own worktree.
See [pr.md](pr.md). Working-tree delivery ends uncommitted with a proposed commit message. Quick fix uses
working-tree delivery.

## Diagnose

Investigate with the project's tools — read the relevant code, search the codebase, inspect logs, run the code. Where the failure maps to a local command, reproduce it locally first. Present the diagnosis concisely, leading with the conclusion:

- **Root cause** (or **design**, for a change) — the specific mechanism, or the intended behavior and where it lands;
- **Evidence** — the code, log output, or behavior supporting it;
- **Scope** — what is and isn't affected;
- **Remedy** — the approach (not yet implemented).

## Confirmation gate

Ask the author before implementing, unless the remedy is simple and obvious. Small, localized remedies with clear evidence — a wrong flag, a null check, a test expectation, an obvious bug — may proceed. Anything the author would reasonably want to design first stops for approval: architecture changes, large cross-cutting refactors, behavior beyond the reported scope, deleting or rewriting substantial modules. When stopping, present the diagnosis with the remedy, the files touched, and the risks, and offer:

- **Full cycle** — test-fail-fix-reflect (a change skips reflect);
- **Quick fix** — implement directly: no new test, no reflect;
- **Another direction** — the author's text becomes the new framing; go back to Diagnose with it and do not reuse the previous diagnosis unless it still applies.

Ask with the agent's question tool where it has one; otherwise ask in prose.

## Fix

For a full fix, run test-fail-fix-reflect. A change uses the same verification steps and omits reflection.

1. Run an existing test that covers the behavior as the failing control. Add a case when coverage is missing.
2. Implement the remedy and run the focused tests and required project gates.
3. Run the full suite and applicable acceptance on the final state. In PR delivery, use the PR checks for
   verification they already run. A project rule requiring green commits still applies.
4. Reflect on why the defect escaped and name the spec or process change that would have caught it.

A quick fix implements the remedy, runs related existing checks and applicable project gates, and leaves the
changes uncommitted. Report the checks you ran and which behavior remains untested.

When the fix repairs a defect a build introduced and the defective build's change spec tracks
goals, append an `onespec-fix` line with `onespec report` and use `onespec report --help` for its keys.
Charge your point estimate to the build: at least the points of the patch the defect came from, named in
`patch`, or the build's points per patch when it traces to no single patch. Add `cause=planning` when the
build's plan caused the defect; that charges planning instead.

## Live clauses

A **live clause** is a claim that only observing a real effect outside the repository can prove, such as a
published package. A patch that depends on anything the repository does not control, such as another tool's
logs or an API's responses, makes a live claim too.

- Observe the actual effect. A green suite is necessary but not sufficient, and a synthetic stand-in proves
  the handler, not the claim.
- Build fixtures from a sample captured on the path the claim covers, such as a dispatched session or a
  project in a repository subdirectory.
- Quote in the evidence the output line of the command the clause names, not a count made beside it.
- Judge against the claim as planned or confirmed with the author, not a narrowed post-hoc claim.
- Reuse live evidence while the checked inputs are unchanged.
- An effect that cannot be observed as true (never attempted, inconclusive, denied, unavailable or not
  authorized) is a block, even with a green suite. Report it to the author verbatim and stop: do not commit or
  deliver the work it belongs to. That report is the deliverable. Don't route around it: no silent continue, no
  "pending" or "skipped" status, no marking the work done, no synthetic proof. The author decides next.

## Patch checks

Apply these checks to everything landed here:

2. **Verify** the patch's invariant. Run its focused tests and the project's required gates before delivery.
   For testable behavior, use an existing test that fails before the patch and passes after. Add a case
   when coverage is missing. A live claim also needs the observation [Live clauses](#live-clauses) describes.
3. **Pre-commit checks**:
   - Confirm the worktree contains only the intended patch scope.
   - Every changed line traces to the patch's stated invariant or to machinery that invariant requires (imports, type plumbing, test setup). A line that traces to neither belongs to another patch: move it out, or report it to the author before committing.
   - Stop for blocking problems or unspecified UI/interaction surfaced by a dependency.
   - Check the change against the engineering rules in the agent instructions. For user-facing work, treat library defaults as implementation details, verify new limits at the limit, and map tests across affected workflows and failure paths.


## Working-tree delivery

Leave the tree uncommitted and propose a commit message instead. The message accounts for every changed file:

- one bullet per feature, not per file;
- product impact over mechanics;
- no file names and no test report, unless the author asked;
- a split across commits is listed by file;
- never stage or commit unless the author asks.
