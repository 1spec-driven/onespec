---
name: onepatch
description: Take an unplanned fix or change from report to delivery — diagnose, confirm with the author, run test-fail-fix-reflect, and deliver to the working tree or as a PR.
---

Before any other step, run `onespec --version` and compare its major and minor numbers with the adjacent
`VERSION` file. If the command is missing or fails, or those numbers differ, stop and name `onespec --version`.
Give the commands `uv tool install 'onespec[telemetry]==<version>'` and then `onespec skills install`, using
the full version from `VERSION`. The Git alternative is
`uv tool install "git+https://github.com/1spec-driven/onespec@v<version>#subdirectory=tool"`, followed by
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
Charge the fixer's point estimate to the build and include `patch` when the defect came from one patch.
Add `cause=planning` when the build's plan caused the defect; that fix is charged to planning.
Charge at least the points of that patch, or the build's points per patch when the defect
traces to no single patch.

## Patch checks

The same patch checks as `onebuild` apply to everything landed here:

2. **Verify** the patch's invariant. Run its focused tests and the project's required gates before delivery.
   For testable behavior, use an existing test that fails before the patch and passes after. Add a case
   when coverage is missing. Green is necessary but not sufficient: a live claim needs an observation of the
   actual external effect, and a synthetic stand-in proves the handler, not the claim. This holds equally when
   the patch depends on anything the repository does not control, such as another tool's logs or an API's
   responses. Build fixtures from a sample captured on the path the claim covers, such as a dispatched session
   or a project in a repository subdirectory. Reuse live evidence while the checked inputs are unchanged. Judge
   against the planned claim, not a narrowed post-hoc claim. If the real effect cannot be observed as true
   (never attempted, inconclusive, or denied), stop before commit: missing proof is a block, not a skip.
3. **Pre-commit checks**:
   - Confirm the worktree contains only the intended patch scope.
   - Every changed line traces to the patch's stated invariant or to machinery that invariant requires (imports, type plumbing, test setup). A line that traces to neither belongs to another patch: move it out, or report it to the author before committing.
   - Stop for blocking problems or unspecified UI/interaction surfaced by a dependency.
   - A live/external step that comes back denied, unavailable, or not-authorized — or whose claimed effect cannot be observed — is a blocker even with a green suite. Report it to the author verbatim and stop: do not commit this patch, do not start later patches — that report is the deliverable. Don't route around it: no silent continue, no "pending"/"skipped" status, no marking the patch done, no synthetic proof. Blocked ≠ done; the author decides next.
   - For user-facing work: check against mature desktop software quality, treat library defaults as implementation details, verify new limits at the limit, map tests across affected workflows and failure paths, and document non-default product choices in the change spec.


## Working-tree delivery

Leave the tree uncommitted and propose a commit message instead. The message accounts for every changed file:

- one bullet per feature, not per file;
- product impact over mechanics;
- no file names and no test report, unless the author asked;
- a split across commits is listed by file;
- never stage or commit unless the author asks.
