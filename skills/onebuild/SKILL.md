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


# Build Execute

Input: a planned build with ordered atomic patches (see `oneplan`). For each patch, in sequence:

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

Dispatch uses `onespec gate <change-spec> --dispatch <ID>`.
It excludes only build `<ID>`'s `**Author actions at completion.**` section, from that heading to
its next bold section heading or build heading; every other open item blocks dispatch. `onespec dispatch`
runs this gate before resolving a Builder. OneBuild runs the same gate before its first patch
when it builds as `self`; an error or open item stops execution.

## Plan approval

The author approves the plan at the checkpoint or by invoking
`/onebuild` on the named plan. At approval, the Planner or the agent running OneBuild sets
`Status: planned, approved <date>` and commits the build record and the author's answers together before
dispatch or the first patch. The commit subject is `<TAG><n>: <build title>`, copied from the build heading, and
the body summarizes the improvement and lists the patches, so the history says what was approved.
When that approval is already committed, preserve it without an empty commit. Preserve an already-approved build's grants and answer conditions.

## Builder log

The Builder runs `onespec log write <ID> [--redo <n>] key=value…` from the project for each verification,
dependency check, attempt, blockage, resumption, acceptance and hand-off. Pass a value with spaces as one
shell argument. The command creates the log folder, orders fields and stamps `time`. Use eight hex digits for
commit and tree SHAs. The build record's `**Builder log.**` section holds the log path the Planner chose.
Keep command output, Python and uv versions, host, platform and the script hash in the evidence file named
by the log record. Keep the acceptance command, head, tree, verdict, counts and evidence path in the log.

A stuck Builder reports to the Planner in chat when watched or with an `event=stuck` line, then stops.
Before performing a capped operation, record its attempt in the Builder log so an early failure still
counts. Check outside dependencies first as described in Live checks and capped attempts.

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

## Live checks and capped attempts

A live check records the output line of the command its acceptance clause names, not a count made beside it.
Quote the checked output in the evidence so the result can be compared to the clause.

Before a capped operation, check its outside dependencies and record the observed result.
If a dependency check fails, stop before starting the operation; spend no attempt.
Count an attempt when the operation starts, including an operation that fails, and account
for it before a retry. Apply this rule with both author-item and checkpoint-command grants.


0. **Resolve and dispatch** before implementing any patch. Apply Plan approval before dispatch or self execution.

   Run `onespec dispatch <change-spec> --skill-dir <absolute-skill-directory>` with the directory of this
   `SKILL.md`. This gives a delegated Builder the path of the calling skill.
   Pass an invocation's `builder: <name>` as `--builder <name>` (including `self`), and
   otherwise let the helper resolve project and system settings. For example:
   `onespec dispatch "<spec path>" --skill-dir "<absolute skill directory>" --builder muse`.
   Unknown builder or missing launcher is a visible error and starts nothing. Report any
   helper error and stop; never fall back to self after a failed dispatch.

   If the result says `builder: self`, use the task's `log: <path>` when present and
   the helper's `build_log` otherwise. Read the resolved `test_policy` from dispatch. Pass `--redo <n>`
   to the helper for a redo.
   Otherwise the helper starts the
   selected Builder through the configured launcher with a task naming this `onebuild`
   by absolute path, the change spec, build ID, log path and `builder: self` to prevent a loop.
   After reporting the terminal name, follow Terminal hand-off. **Stop this invocation** if
   background resumption is unavailable, after saying you are not watching. Do not implement the
   delegated build; the Planner reads its log file and commits, then relaunches on progress or
   raises the issue with the author. Projects with checkpoint commands keep their existing channel.

   The launcher is an argument template, not a shell expression. Each of `{name}`, `{cwd}`,
   `{builder_command}` and `{task}` must occur once as a separate argument. The Builder
   command expands to program arguments; the task stays one literal argument. Use a wrapper
   script for shell logic. Launcher output is visible. A failed or timed-out launcher can
   leave a terminal behind: inspect its reported name and output before retrying; a cleanup
   error must not replace the original error.

1. **Implement** the patch. Stay within its planned scope.
2. **Verify** the patch's invariant. Run its focused tests and the project's required gates before delivery.
   For testable behavior, use an existing test that fails before the patch and passes after. Add a case
   when coverage is missing. Green is necessary but not sufficient: a live claim needs an observation of the
   actual external effect, and a synthetic stand-in proves the handler, not the claim. This holds equally when
   the patch depends on anything the repository does not control, such as another tool's logs or an API's
   responses. Build fixtures from a sample captured on the path the claim covers, such as a dispatched session
   or a project in a repository subdirectory. Reuse live evidence while the checked inputs are unchanged. Judge
   against the claim as planned or confirmed with the author, not a narrowed post-hoc claim. If the real effect cannot be observed as true
   (never attempted, inconclusive, or denied), stop before commit: missing proof is a block, not a skip.
3. **Pre-commit checks**:
   - Confirm the worktree contains only the intended patch scope.
   - Every changed line traces to the patch's stated invariant or to machinery that invariant requires (imports, type plumbing, test setup). A line that traces to neither belongs to another patch: move it out, or report it to the author before committing.
   - Stop for blocking problems or unspecified UI/interaction surfaced by a dependency.
   - A live/external step that comes back denied, unavailable, or not-authorized — or whose claimed effect cannot be observed — is a blocker even with a green suite. Report it to the author verbatim and stop: do not commit or deliver this patch — that report is the deliverable. Don't route around it: no silent continue, no "pending"/"skipped" status, no marking the patch done, no synthetic proof. Blocked ≠ done; the author decides next.
   - Check the change against the engineering rules in the agent instructions. For user-facing work, treat library defaults as implementation details, verify new limits at the limit, and map tests across affected workflows and failure paths.

   - When a blocker stops the patch, do not start later patches.
   - Document non-default product choices in the change spec.

   Run the declared unit-test command before each patch commit. Run the declared integration-test command
   before each patch commit when the policy says `every patch`. For a suite without a declared command,
   follow the project's own test instructions. A project can omit the entire settings section or agent
   instructions file.

4. **Update status**  mark the current patch checkbox `[x]` in the build plan. Leave it unchecked if blocked.
5. **Commit** in one atomic step. Copy the current patch's `<TAG><n>.<k>: <title>`
   verbatim from the change spec's build record as the commit subject, including its goal
   tag when the patch line carries one (`<TAG><n>.<k> (G1+10): <title>`); do not invent or
   paraphrase its title. Put any implementation details and the patch's verification in its commit body.
   Commit messages are the implementation record; do not duplicate them in the spec. The spec gets
   no per-patch verification paragraph.

Never batch multiple patches into one commit, and never let a patch span commits.

## Closing the build

These steps complete the build. Patches committed with this section unfinished
is a build not delivered.

6. **Run the full suite and acceptance once on the final committed tree.** Run intermediate suite checks
   when the project requires a green suite at every commit. Pin command, head, tree, script sha,
   environment and host in the evidence file. When the project's agent instructions declare checkpoint commands, use
   its accept command unchanged: it asks nothing. An unanswered required action stops the run;
   report it without answering or routing around it. Run any additional build checks named in the plan. Reuse recorded results for the same
   check on unchanged inputs.

   Run the declared integration-test command at the end of the build by default. With `every patch`, reuse
   its result from the last patch when the checked inputs are unchanged. With `never`, omit that suite.
   Follow the project's test instructions for any suite without a declared command. Reuse recorded live
   exercises when the checked inputs are unchanged.
7. **Record final acceptance through `onespec log write`.** Record command, head, tree, verdict, counts
   and evidence path, together with the per-check outcomes.
   Place quoted command output in the evidence file the line names. Keep
   environment details and the script hash in the evidence file it names. Raw evidence stays
   outside the repository, and the final acceptance does not repeat a live check a patch already
   recorded on code unchanged since.
   Acceptance inherits the live/external rule: green alone does not pass a live claim.
8. **Name every live clause still open**, and what remains to observe it. A
   build whose live clause is unobserved is reported open, not complete.
9. **Hand off author-only clauses.** An acceptance clause only the author can
   discharge is handed back, never skipped or marked passed: list the build's
   "Author actions at completion" items, set the build's status to
   `executed, pending author verification`, and end with that stated hand-off.
   With checkpoint commands, these clauses are the build's review questions,
   answered at the next `oneplan` checkpoint.
   This is distinct from blocked, where a patch could not be completed. Report outstanding author
   actions to the Planner for the checkpoint; only the Planner writes author items.

Fix acceptance failures inside the build's scope and re-verify until it
passes.

- When the failing evidence runs against the committed head (a CI job, a
  workflow dispatch), the fix must be committed to be tested: commit each as
  `<TAG><n>: Fix <details>` on the build's branch, push it within the build's
  authorizations, and retry the clause while its authorization's attempt cap
  allows. Reproduce the failure locally first, and batch fixes into one push.
- Otherwise keep the fixes **uncommitted** and report the fix diff with its
  verification; they are committed at the `oneplan` checkpoint on author
  approval.
- Add a regression test for each fix, with a negative control that fails
  without it.
- Stop and report only when the next step is not authorized, the attempt cap
  is spent, the fix would change the build's scope, or a live clause cannot be
  observed at all (denied access, a missing credential). Never ask the author
  to approve a fix list, a push, or a retry the authorizations already cover.

