---
name: onebuild
description: Execute a planned build's patches in order — implement, verify, run pre-commit checks, commit each patch as exactly one atomic commit.
---

# Build Execute

Input: a planned build with ordered atomic patches (see `oneplan`). For each patch, in sequence:

Read the planned build ID from the change spec and print `OneSpec build: <ID>` as a visible
assistant line at the start of this invocation. Do not invent an ID.

## OneSpec settings

Resolve each key independently: invocation > project agent instructions > system config > default.
Read a `## OneSpec settings` section in the project's `AGENTS.md` or `CLAUDE.md`, one key per
line, for example `- review: always` and `- executor: muse`. Conflicting project declarations
are a visible configuration error; do not silently choose one.

- `review: always | on-demand | never`, default `on-demand`: run the maintainability checklist
  on every review, only when requested, or never by default. An explicit `/oneplan review`
  forces it once regardless of the other settings.
- `executor: self | <executor-table name>`, default `self`: select who executes `onebuild`.
  OnePlan reads settings but does not dispatch an executor.

Read TOML from `$ONESPEC_CONFIG` when set. Otherwise read `onespec/config.toml` under the
platform's standard user config directory: macOS `~/Library/Application Support`, Linux
`$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`. Settings live in `[settings]`;
`[executors.<name>]` supplies a `command`; `[launcher]` supplies its `command` template.
Optional `[settings] editor` opens the status log using `{path}` once as a separate argument;
optional `[launcher] wait` observes a dispatched terminal using `{name}` once as a separate
argument. Both templates name a program first and run without a shell. Invalid templates
fail before any command starts.
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected executor is a visible error.
Read and validate the needed configuration before starting any executor. The skills run on
hosts without the `onespec` command, so do not require that command to read these settings.


## Status log

### Choose the checkpoint channel

Read the project's agent instructions first. If it declares an authorize or review checkpoint command,
keep using those commands for author answers until the project explicitly migrates to the log. Do not
create a competing log for those questions. The accept command is unchanged and asks nothing. Every
other project uses the status log, including projects with only an accept command. The instructions
below apply to projects using the log.

### Log and writers

Use one committed file, `docs/todo/status.log.yaml`, for the project. Commit its changes only with a
patch or build record that would be committed anyway; a status change alone must not move the head
whose acceptance evidence is being checked. Keep detailed descriptions in the change spec or chat.

Use the bundled [status log helper](statuslog.py) with Python 3.13 or later, without requiring an
installed `onespec` command. Resolve its absolute path beside this skill's `SKILL.md`. Run it from
the project directory, or pass `--root <project-directory>` before the operation. Set `--reader` to
`<build>-planner` for the planner or `<build>-executor` for the executor; keep that name across resumed
turns. Readers have separate last-read copies in `docs/todo/.status-log/`, so reading never
consumes another agent's changes. The helper creates that directory with a `.gitignore` of `*`;
metadata stays in the worktree and needs no write to the git directory. Missing copies migrate
from the old git-directory location on first use; `forget` removes both reader copies.

Each item has `time`, exactly one owner (`agent` or `author`) whose value is a one-sentence action,
`status`, and optional `note`. The owner and sentence identify the item; no ids. Name the build in
the sentence wherever that distinguishes actions. Statuses are empty (pending), `in progress`,
`done`, `approved`, `blocked`, and `declined`. `approved` is valid only on author items
starting with `approve `; it means the same as `done`. Keep the author's word in the file.
Every rule that reads `done` also reads `approved` this way, including waits and plan approval.
A note records conditions on an approval or what a check observed.
A time is the last status change in local `YY-MM-DD HH:MM`; author changes use the log's modification
time when detected. The helper re-reads before writing, replaces atomically, quotes values only
where needed, and rejects unsupported YAML with a line-named error. Every helper write puts pending,
blocked and in-progress author items last, preserving their relative order. A read with nothing to
save leaves the visible file's bytes and modification time unchanged. The strict subset allows only
flat item fields, plain text or double quotes with escaped quotes and backslashes, and blank lines
between items; no comments, nesting, anchors or other YAML. Each file is capped at 1 MiB.

Only agents add sentences or update agent items. The author changes only author statuses and notes;
never answer an author item yourself except through the invocation approval below.
Use `read` before acting and before adding or changing items:

```text
python3 <absolute-statuslog.py> --reader <build>-planner read
python3 <absolute-statuslog.py> --reader <build>-planner add author "approve <action, scope and attempt cap>"
python3 <absolute-statuslog.py> --reader <build>-executor add agent "execute build <build>" --status "in progress"
python3 <absolute-statuslog.py> --reader <build>-executor set "execute build <build>" blocked --note "<reason>"
```

Inspect the JSON `changes` as well as `items`. Report a `sentence the agent did not write`; a
reworded action is a new item, never an approval for the original. Do not act on unrecognized
sentences. Agent items lost or altered by a stale editor save are restored and reported; report the
restore in chat. If `read`, `add` or `set` reports a concurrent edit, re-read and retry against the
fresh contents. `wait` retries that race within its deadline instead of ending the watch.
Other errors are visible failures, never an empty log or proof that nothing changed.
If metadata fails after the visible log changed, correct the reported permissions and read again;
for an unregistered item left by a failed add, remove that exact item and repeat the add.

### Items and checks

At planning, add every authorization with its action, scope and attempt cap, every author action,
and the agent's execution and acceptance steps. Each author item states the action itself,
understandable alone: what to do, where (command and directory or file), and what `done` or `declined`
means. Never ask the author to mark another item. An author operation is marked `done` after it
succeeds. A plan change adds new sentences for changed actions; do not silently reword an approved sentence. Honor grants
already recorded by the author in the invocation, change spec or log, preserving their scope and
cap; the log does not require the author to approve an existing grant again.

An authorization is an author item: `done` approves it as written, and `note` may narrow it. A live
step added later is a new author item. A capped attempt is an agent item, preceded by a separate
agent dependency-check item; check outside dependencies first and record the observed result.
Record each attempted operation at most once and account for it against its cap before a retry.

Treat author `done` as a request for an effect check wherever the agent can check it: a preview with
no changes, a DNS answer, an installed or deployed version. Check before acting on the answer.
If the check fails, record what was observed with the helper's `block-author "<sentence>" "<evidence>"`
operation, report it in chat, and wait for correction. That operation may only set an author item
to `blocked` with evidence; it cannot approve one. The author's word stands for what only the
author can do or see. Carry conditions in notes into the action; an unclear condition stops that
action rather than expanding its grant.

### Plan approval

At planning, add the author item `approve build <ID>'s plan in <spec path> and start it with <executor>`
using the resolved executor. For `self`, replace `with <executor>` with `in the planner's session`.
The sentence names the reviewable plan and execution action; `done` or `approved` authorizes that
plan and starts it, while `declined` returns it for revision. Preserve the exact sentence on reads.
A changed plan needs a new approval item rather than rewording an approved action.

On `done` or `approved`, the watching planner runs `onebuild` for the named build and spec. Pass the
executor named in the note when supplied, otherwise the one in the sentence; an unclear note stops
that action for clarification. Run self execution in the planner's session. Honor all separate
live-step scope and attempt caps. With nobody watching, nothing starts until `/oneact` or `/onebuild`
runs; `/oneact` follows this rule when it owns the planner role.

Running `/onebuild` on a build whose record still awaits the checkpoint is the author's approval.
Before dispatching or executing, read the log, add the matching approval item if missing, then run
`approve-plan "<sentence>"`. This is the only way an agent marks an author item `done`: the helper
accepts only an agent-written author sentence starting with `approve build `, and writes only the
fixed note `approved by running /onebuild`. It cannot approve other author actions or accept a
custom note. A helper failure stops the invocation before dispatch or implementation. An invocation
on an already-approved build preserves its existing authorization and note conditions.

### Blocking and resuming

Keep agent execution and acceptance items current. An executor that needs an author action adds
its author item, sets its execution item `blocked` with the reason, reports the block in its own
chat, then waits on the log in bounded chunks:

```text
python3 <absolute-statuslog.py> --reader <build>-executor wait --seconds 60
```

Read every returned change, report it in chat and check whether it concerns the blocked action.
On `done` or `approved`, perform the effect check, mark the execution item `in progress`, and
continue only when the check passes. On `declined`, stop the build and record the reason in the execution item's note.
Unrelated edits and wait limits are not answers: re-read and wait again. A helper or host failure
is reported in chat; never claim a wait is running when it is not. The planner does not relay
answers between terminals. Agents report through their existing chat and this log; no desktop
notifications or new channel. Nobody watching is acceptable, but say so: the author then learns
of a block or completion from the executor's chat. `/oneact` reads and acts on the log on demand;
`/oneact edit` opens it for the author.

When a reader is retired after its work and verification hand-off ends, use `forget` to remove its
last-read copy. Keep the bounded project-wide agent-written record needed to detect stale saves.


## Build evidence and capped attempts

Plan a clause that observes the reviewing OnePlan's own report lines as the next review's
evidence, outside this build's acceptance. Observe it after the checkpoint that emits those
lines.

Acceptance evidence remains valid when later commits change only the build record or a release's
version. Pin the original evidence head and tree, and inspect every later diff before reusing
that evidence; record which commits qualify. Any other change requires re-verification.

Before a capped operation, check its outside dependencies and record the observed result.
If a dependency check fails, stop before starting the operation; spend no attempt.
Count an attempt when the operation starts, including an operation that fails, and account
for it before a retry. Apply this rule with both status-log and checkpoint-command grants.


### Watch after a hand-off

For a project using the log, the planner that hands work off watches: after dispatching an executor,
or at the checkpoint before the author acts. First check that this host can run a background command
and resume this agent when it exits. Use that actual background facility, not an unobserved detached
process or a claim that a tool session will notify you. If the host cannot do that, say "I am not
watching; use /oneact to check the log" in chat. Do not block the hand-off indefinitely in a foreground
command or claim a watch is running. Projects using authorize or review commands keep that channel.

When the host can resume the agent, start this bounded command through its background facility,
using the same `<build>-planner` reader for the watch and subsequent reads:

```text
python3 <absolute-statuslog.py> --reader <build>-planner wait --seconds 60 --terminal <terminal-name>
```

Omit `--terminal <terminal-name>` if there is no dispatched terminal. The helper reads optional
`launcher.wait` from system config, a command template with `{name}` exactly once as a separate
argument. If absent, it watches only the log: say that executor termination is not being watched.
A wait command's successful exit means the terminal stopped; a nonzero exit or failed startup is a
visible error, never a successful executor result. Invalid templates fail before any launch. The
helper terminates and reaps its own wait process on a log change or timeout; it never terminates
the executor. Configure a wait-only launcher command, without spawning an executor as a side effect.

When the command returns, inspect its JSON reason and changes and report each change in chat.
Act on author items this planner owns, checking effects before acting; never relay an answer to the
executor or take over its patch. An approved plan is planner-owned work: on `done` or `approved`,
run `onebuild` as described in Plan approval; an unclear executor note stops that action. Then
re-arm the bounded wait with the same reader while planner-owned work remains. A time limit
is not an answer or proof that nothing will change. On terminal exit, report the stop and read the
log for its result; do not implement or review the delegated build. Stop watching that terminal,
keeping a log-only watch if planner-owned author work is still outstanding. On a helper or host
failure, report the failure and that the watch stopped; re-arm only after the problem is resolved.
End the watch when the hand-off is complete or the author declines or stops it; release the retired
reader copy with `forget`. Only the next `oneplan` reviews the executor's delivered build.

Report whether the watch actually started and its bounded duration in the hand-off chat. Do not
start duplicate watches for the same reader. Preserve returned changes: do not discard a read's
JSON and then wait, since that would hide the author's edit from this reader's next comparison.


0. **Resolve and dispatch** before implementing any patch. Resolve the selected executor using
   OneSpec settings without starting it. For log projects whose build record still reads
   `Status: planned, awaiting author checkpoint`, record this invocation's approval with
   `approve-plan` as described in Plan approval, before dispatching or executing. It writes the
   note `approved by running /onebuild`; do not answer other author items. Set the build record
   to `Status: planned, approved <date>` before the first patch; it lands with that patch's checkbox.
   For checkpoint-command projects, this invocation approves that same build record without
   creating a competing log item. Preserve an already-approved build's grants and note conditions.

   Run the bundled
   [dispatch helper](dispatch.py) with Python 3.13 or later, passing the change spec path.
   Resolve its path beside this `SKILL.md`; do not require an installed `onespec` command.
   Pass an invocation's `executor: <name>` as `--executor <name>` (including `self`), and
   otherwise let the helper resolve project and system settings. For example:
   `python3 "<absolute skill directory>/dispatch.py" "<spec path>" --executor muse`.
   Unknown executor or missing launcher is a visible error and starts nothing. Report any
   helper error and stop; never fall back to self after a failed dispatch.

   If the result says `executor: self`, continue below. Otherwise the helper starts the
   selected executor through the configured launcher with a task naming this `onebuild`
   by absolute path, the change spec and build ID, and `executor: self` to prevent a loop.
   After reporting the terminal name, start the hand-off watch for log projects as described
   above, when the host can resume this agent. **Stop this invocation** if background resumption
   is unavailable, after saying you are not watching. Do not implement or review the delegated
   build; the next `oneplan` reviews its result. Projects using checkpoint commands stop after
   reporting the terminal name and keep using their existing checkpoint channel.

   The launcher is an argument template, not a shell expression. Each of `{name}`, `{cwd}`,
   `{executor_command}` and `{task}` must occur once as a separate argument. The executor
   command expands to program arguments; the task stays one literal argument. Use a wrapper
   script for shell logic. Launcher output is visible. A failed or timed-out launcher can
   leave a terminal behind: inspect its reported name and output before retrying; a cleanup
   error must not replace the original error.

For projects using the log, read it as `<build>-executor` after resolving self execution. Add any
missing planned items without duplicating existing owner/sentence pairs, and set the execution
item `in progress`. Keep it current after each patch. At a block, use the shared blocking and
resuming protocol: add the author action, report it in chat, wait, check its effect and continue
or stop on a declined answer. Grants already recorded by the author remain effective.

1. **Implement** the patch. Stay within its planned scope.
2. **Verify** the patch demonstrates its planned change: where test-coverable, its test fails before the patch and passes after. The full test suite must be green — the project must be clean for a patch to commit. Green is necessary but not sufficient: if the patch claims a live or external effect (a provider calls us, a platform capability enabled, a credential provisioned), verify by observing that real effect — a synthetic stand-in proves the handler, not the claim. This holds equally when the patch depends on anything the repository does not control, for example another tool's logs or an API's responses: verify against the real thing in this patch, and build fixtures from captured real samples. Judge against the planned claim, not a narrowed post-hoc claim. If the real effect cannot be observed as true (never attempted, inconclusive, or denied), stop before commit — missing proof is a block, not a skip.
3. **Pre-commit checks**:
   - Confirm the worktree contains only the intended patch scope.
   - Every changed line traces to the patch's stated invariant or to machinery that invariant requires (imports, type plumbing, test setup). A line that traces to neither belongs to another patch: move it out, or report it to the author before committing.
   - Stop for blocking problems or unspecified UI/interaction surfaced by a dependency.
   - A live/external step that comes back denied, unavailable, or not-authorized — or whose claimed effect cannot be observed — is a blocker even with a green suite. Report it to the author verbatim and stop: do not commit this patch, do not start later patches — that report is the deliverable. Don't route around it: no silent continue, no "pending"/"skipped" status, no marking the patch done, no synthetic proof. Blocked ≠ done; the author decides next.
   - For user-facing work: check against mature desktop software quality, treat library defaults as implementation details, verify new limits at the limit, map tests across affected workflows and failure paths, and document non-default product choices in the change spec.
4. **Update status**  mark the current patch checkbox `[x]` in the build plan. Leave it unchecked if blocked.
5. **Commit** in one atomic step. Copy the current patch's `<TAG><n>.<k>: <title>`
   verbatim from the change spec's build record as the commit subject; do not invent or
   paraphrase its title. Put any implementation details in the commit body.

Never batch multiple patches into one commit, and never let a patch span commits.

## Change spec record

A change spec is arranged in this order, and a new section goes where it belongs, not at the end:

1. Goal and design — what the change is and how it works.
2. Facts — what was verified, with dates.
3. `Builds` — one record per build, in order: executed builds, then the one planned build.
4. `Backlog` — always last.

An implementation line (for example, `--- Implemented / Next ---`) splits current state from planned deltas:

1. Text above the line is historical and may be inconsistent with later changes. This doesn't need fixing: the later version, and ultimately, code, wins.
2. Below the line, milestones are delta-only; they do not restate full behavior.

When reviewing a change spec:

1. Keep one canonical statement per behavior/default; later sections should reference it.
2. If duplicated rules disagree, flag drift; for current-state checks, code wins.

### Builds and numbers

The spec grows one build at a time. A build is numbered `<TAG><n>` when it is planned, never earlier, so only executed builds and the one planned build carry numbers. The backlog is a flat, unordered list of one-line items. Backlog items carry no build numbers. They have no acceptance checks, patches or ordering; anything beyond a one-line item is planned only when it becomes the next build. Outside a planning turn, add open questions and backlog items, never draft future builds.

Each build record begins with a `Status:` line:

- `Status: planned, awaiting author checkpoint`
- `Status: planned, approved <date>` — the author approved the plan at the checkpoint, by saying so or by invoking `onebuild` on it; the first patch lands it
- `Status: executed, pending author verification` — every patch is committed, but acceptance has a clause only the author can discharge
- `Status: implemented <date> (commits <TAG><n>.*)`

A patch is one coherent, verified change; inside a build it lands as exactly one commit named `<TAG><n>.<k>`, the same string as its commit subject. Patch numbers restart at 1 for each build.

A finished change spec is a record of what was built, not a plan: plan from this layout, never from a finished spec. Retiring a change spec keeps its `Status:` lines.


## Closing the build

These steps complete the build. Patches committed with this section unfinished
is a build not delivered.

6. **Run acceptance once on the final tree.** For log projects, mark execution `done` and acceptance
   `in progress` before the run, then record the observed verdict on the acceptance item. A gate that ran while verifying a
   patch is not this run: acceptance is one run over the committed head with
   provenance pinned (tree sha, script sha, environment, host). Run it even when
   every clause is covered by a gate — an empty per-build delta means the checks
   live in the gate, not that the run is redundant. When the project's agent
   instructions declare checkpoint commands (see `oneplan`), this run is the
   build's accept command. It asks nothing: a step that needs an answer the
   author has not recorded stops the run, and that stop is reported, never
   answered or worked around.
7. **Record the result in the change spec**: command, verdict, provenance,
   per-check outcome. The raw log or JSON goes to a shared location, not the
   repo; the record goes in the spec. Acceptance inherits the live/external
   rule — green alone does not pass a live claim.
8. **Name every live clause still open**, and what remains to observe it. A
   build whose live clause is unobserved is reported open, not complete.
9. **Hand off author-only clauses.** An acceptance clause only the author can
   discharge is handed back, never skipped or marked passed: list the build's
   "Author action required at completion" items, set the build's status to
   `executed, pending author verification`, and end with that stated hand-off.
   With checkpoint commands, these clauses are the build's review questions,
   answered at the next `oneplan` checkpoint.
   This is distinct from done and from blocked, where a patch could not be
   completed. In log projects, add each outstanding author action with its command and directory,
   report it in chat, and leave its answer pending; scripted acceptance does not discharge it.

Fix acceptance failures inside the build's scope and re-verify until it
passes.

- When the failing evidence runs against the committed head (a CI job, a
  workflow dispatch), the fix must be committed to be tested: commit each as
  `<TAG>: Fix <details>` on the build's branch, push it within the build's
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

