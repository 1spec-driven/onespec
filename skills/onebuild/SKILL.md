---
name: onebuild
description: Execute a planned build's patches in order — implement, verify, run pre-commit checks, commit each patch as exactly one atomic commit.
---

Before any other step, run `onespec --version` and compare its major and minor numbers with the adjacent
`VERSION` file. If the command is missing or fails, or those numbers differ, stop and name `onespec --version`.
Give the commands `uv tool install 'onespec[telemetry]==<version>'` and then `onespec skills install`, using
the full version from `VERSION`. The Git alternative is
`uv tool install "git+https://github.com/1spec-driven/onespec@v<version>"`, followed by
`onespec skills install`.


# OneBuild

Execute a planned build with ordered atomic patches (see `oneplan`):

1. Pass the dispatch gate and record the approval.
2. Dispatch the build to its Builder, or continue here as `self`.
3. Implement, verify and commit each patch in order.
4. Run acceptance once on the final tree, and hand the build back.

## Start

Read the planned build ID from the change spec and print `OneSpec build: <ID>` as a visible
assistant line at the start of this invocation. Do not invent an ID. When the task supplies `redo: <n>`, print
`OneSpec build: <ID> redo=<n>` instead; keep this identity across restarts.
A redo repeats code work only. Skip every live step in the original plan, write only to its
worktree, temporary directories and its Builder log. Log each skipped live step with
`onespec log write <ID> --redo <n> event=skip 'message=live step skipped in redo'`.

When the task supplies `terminal: <name>`, write the first Builder log line with
`onespec log write <ID> event=start terminal=<name>` and include `--redo <n>` for a redo.
This records the terminal for the reviewing OnePlan to close.

## Dispatch gate

`onespec gate <change-spec> --dispatch <ID>` excludes only build `<ID>`'s `**Author actions at completion.**`
section, from that heading to its next bold section heading or build heading. Every other open item blocks the
build. `onespec dispatch` runs this gate before resolving a Builder. OneBuild runs it before its first patch
when it builds as `self`; an error or open item stops execution.

## Plan approval

The author approves the plan at the checkpoint or by invoking `/onebuild` on the named plan. At approval, the
Planner or the agent running OneBuild sets `Status: planned, approved <date>` and commits the build record and
the author's answers together before dispatch or the first patch. The commit subject is `<TAG><n>: <build title>`,
copied from the build heading, and the body summarizes the improvement and lists the patches, so the history
says what was approved. When that approval is already committed, preserve it without an empty commit.

## Dispatch

Run `onespec dispatch <change-spec> --skill-dir <absolute-skill-directory>` with the directory of this
`SKILL.md`, before implementing any patch. Pass an invocation's `builder: <name>` as `--builder <name>`
(including `self`), and otherwise let the helper resolve project and system settings. Pass `--redo <n>` for a
redo. For example:
`onespec dispatch "<spec path>" --skill-dir "<absolute skill directory>" --builder muse`.

Report any error from the helper and stop; never fall back to `self` after a failed dispatch. A failed or
timed-out launcher can leave a terminal behind: inspect its reported name and output before retrying.

- **`builder: self`**: execute the build here. Use the task's `log: <path>` when present and the helper's
  `build_log` otherwise, and the `test_policy` the helper reports.
- **Another Builder**: the helper starts it with a task naming this skill, the change spec, build ID, log path and
  `builder: self`. Report the terminal name, follow Terminal hand-off, and do not implement the delegated build.
  If background resumption is unavailable, say you are not watching and **stop this invocation**.

## Terminal hand-off

For a dispatched build, use `onespec dispatch --wait <terminal> --seconds <n>`.
The helper accepts 0–3600 seconds and uses optional `launcher.wait`, with `{name}` exactly once as a separate
argument. It waits for actual terminal completion with a timeout; timeout is not completion. A nonzero wait
exit or startup failure is a visible error. It terminates and reaps only its own wait process on timeout or
failure, leaving the Builder alone. Use a wait-only command, never one that launches work.

First check that the host can run a background command and resume this agent on completion. When supported,
start a bounded wait and report its duration; on a limit, re-arm while the Builder is active. Without that host
facility or without `launcher.wait`, say "I am not watching" and report the terminal name. Do not claim a
watch started when it did not. Do not watch the author's answers. When you observe a watched Builder finish,
continue directly into OnePlan's review and next-build planning in the same turn. End that turn at the author
checkpoint. For an unwatched build, review the delivery at the next OnePlan invocation.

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

## Grants

A **grant** is the author's recorded permission for a named action, with its scope and a cap on attempts. A
retry within the cap needs no new grant. Changing the action, widening its scope or spending the cap does.
Keep existing grants and the conditions in their answers unchanged when a plan or status changes.

Before a capped action, check its outside dependencies and record the result. If a check fails, stop without
spending an attempt. Record each attempt in the Builder log before the action starts: an action that fails
still counts, and the cap holds across relaunches.


## Builder log

The Builder runs `onespec log write <ID> [--redo <n>] key=value…` from the project for each verification,
dependency check, attempt, blockage, resumption, acceptance and hand-off. Pass a value with spaces as one
shell argument. The command creates the log folder, orders fields and stamps `time`. Use eight hex digits for
commit and tree SHAs. The build record's `**Builder log.**` section holds the log path the Planner chose.

Name an evidence file in the record, outside the repository, and keep in it the quoted command output, Python
and uv versions, host, platform and script hash. Keep the acceptance command, head, tree, verdict, counts and
evidence path in the log.

A stuck Builder reports to the Planner in chat when watched or with an `event=stuck` line, then stops.

## Execute each patch

Never batch multiple patches into one commit, and never let a patch span commits. When a blocker stops a patch, do
not start later patches.

1. **Implement** the patch. Stay within its planned scope, and document non-default product choices in the change
   spec.
2. **Verify** the patch's invariant. Run its focused tests and the project's required gates before delivery.
   For testable behavior, use an existing test that fails before the patch and passes after. Add a case
   when coverage is missing. A live claim also needs the observation [Live clauses](#live-clauses) describes.
3. **Pre-commit checks**:
   - Confirm the worktree contains only the intended patch scope.
   - Every changed line traces to the patch's stated invariant or to machinery that invariant requires (imports, type plumbing, test setup). A line that traces to neither belongs to another patch: move it out, or report it to the author before committing.
   - Stop for blocking problems or unspecified UI/interaction surfaced by a dependency.
   - Check the change against the engineering rules in the agent instructions. For user-facing work, treat library defaults as implementation details, verify new limits at the limit, and map tests across affected workflows and failure paths.

   - Run the declared unit-test command, and the declared integration-test command when the policy says
     `every patch`. For a suite without a declared command, follow the project's own test instructions. A project
     can omit the settings section or the agent instructions file.
4. **Update status**: mark the current patch checkbox `[x]` in the build plan. Leave it unchecked if blocked.
5. **Commit** in one atomic step. Copy the current patch's `<TAG><n>.<k>: <title>`
   verbatim from the change spec's build record as the commit subject, including its goal
   tag when the patch line carries one (`<TAG><n>.<k> (G1+10): <title>`); do not invent or
   paraphrase its title. Put any implementation details and the patch's verification in its commit body.
   Commit messages are the implementation record; do not duplicate them in the spec.

## Closing the build

Patches committed with this section unfinished is a build not delivered.

6. **Run the full suite and acceptance once on the final committed tree.** Run intermediate suite checks only when
   the project requires a green suite at every commit.
   - Run the declared integration-test command here unless the policy says `never`.
   - Run any additional build checks named in the plan.
   - When the project's agent instructions declare checkpoint commands, use its accept command unchanged. An
     unanswered required action stops the run; report it without answering or routing around it.
   - Reuse a result already recorded for the same check on unchanged inputs, including live checks and the last
     patch's integration tests.
7. **Record final acceptance through `onespec log write`**, together with the per-check outcomes.
8. **Name every live clause still open**, and what remains to observe it. A
   build whose live clause is unobserved is reported open, not complete.
9. **Hand off author-only clauses.** An acceptance clause only the author can
   discharge is handed back, never skipped or marked passed: list the build's
   "Author actions at completion" items for the Planner, set the build's status to
   `executed, pending author verification`, commit it as `<TAG><n>: Set the executed status`, and end with that
   stated hand-off. When no such clause remains, leave the status `planned, approved <date>`: the reviewing
   `oneplan` sets `implemented`.
   With checkpoint commands, these clauses are the build's review questions.
   This is distinct from blocked, where a patch could not be completed.

Fix acceptance failures inside the build's scope and re-verify until it
passes.

- When the failing evidence runs against the committed head (a CI job, a
  workflow dispatch), the fix must be committed to be tested: commit each as
  `<TAG><n>: Fix <details>` on the build's branch, push it within the build's
  grants, and retry the clause while its grant's attempt cap
  allows. Reproduce the failure locally first, and batch fixes into one push.
- Otherwise keep the fixes **uncommitted** and report the fix diff with its
  verification; they are committed at the `oneplan` checkpoint on author
  approval.
- Add a regression test for each fix, with a negative control that fails
  without it.
- Stop and report only when the next step is not granted, the attempt cap
  is spent, the fix would change the build's scope, or a live clause cannot be
  observed at all (denied access, a missing credential). Never ask the author
  to approve a fix list, a push, or a retry the grants already cover.
