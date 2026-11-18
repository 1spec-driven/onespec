---
name: oneplan
description: Run one planning turn — review the previous build, plan the next build and its atomic patches, and present both for author approval in one turn.
---

# Build

Builds are steps in the implementation of a change spec. Builds work well together with OneSpec skills but don't require them.

A **build** is a unit of work from the change spec's backlog. Its core is a statement of **what materially improved over the current state** — user-inspectable change in product, or (rarely) an internal outcome expressed as a significant change in codebase metrics (all warnings eliminated, a module removed, …). Build should include a one-sentence title that summarizes the build statement.

Builds have names: <TAG><Build-number> where TAG is 2 (or more if necessary) letters matching the name of the change spec.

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


# Build Cycle

One cycle turn covers Steps 1–3 below and ends at the author checkpoint. Execution (`onebuild`) runs between checkpoints, possibly by a different agent, so both the build record and the approved plan must be self-contained in the change spec.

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


## Checkpoint commands

Only for projects using checkpoint commands: a project may declare checkpoint commands in its agent instructions (`AGENTS.md`, `CLAUDE.md`), one per role, with `<tag>` standing for the build tag:

- **authorize**: asks the author to authorize the build's costly or outward actions (pushes, paid runs, workflow dispatches) and records the answers. Run at Step 4, once the author approves the plan, in the same sitting as the previous build's review.
- **accept**: gathers the build's evidence (gates on the committed head, observed live effects) and asks nothing. The executor runs it at the end of execution; a step that needs an answer the author has not recorded stops it.
- **review**: runs accept, then asks the author's verification questions about the recorded evidence. Run at Step 4 of the next cycle, before authorize, in the same sitting.

For projects using checkpoint commands, all author answers are given at a checkpoint, never mid-execution: the author intervenes once per cycle, in one sitting at Step 4 that runs the previous build's review and the new build's authorize back to back. The author's own operations that follow a build, such as the merge and the release, happen before the cycle turn starts. Start authorize and review where the author can answer them, such as a terminal tab the author types in; never answer them on the author's behalf. For all other projects, read author answers from the log and follow the shared status log protocol, including mid-build author actions.

An authorization names the action, its scope, and a cap on attempts, for example "dispatch `release.yml` from the PR branch on any head, at most 3 times". A failed attempt is fixed and retried inside that grant without asking again; a new head of the same branch is not a new action. Changing the action, widening its scope, or spending the cap asks the author again.

## Step 1: Review the previous build

Skip if this is the first build of the change spec. The previous build may have been executed by a different agent — review from the record (the change spec and commits tagged `<tag><build>.*`), not from conversation memory.

- Check the commits against the build's planned patches by comparing each commit subject to the patch name literally; note drift.
- Check that the previous build record has a valid `Status:` line and set it from what the record shows. Any of the four statuses the record layout lists is valid, including `planned, approved`. Flag a fully specified build record without a valid `Status:` line as a defect.
- Check the previous build's "Author action required at completion" items. An outstanding one blocks the next build: present it instead of planning past it.
- Run the build's acceptance check: its accept command when the project declares checkpoint commands. It asks nothing; the review questions wait for Step 4. The author has merged and released before the turn starts. Acceptance inherits the live/external rule: green suite alone does not pass a live claim — observe the real effect; missing or denied proof is a block, not a pass. Fix issues and re-verify until it passes, keeping all fixes **uncommitted**.
- For patches that claimed a live/external effect, confirm the record shows that effect was observed (not only a green suite or synthetic stand-in). A blocked live step that was marked done or skipped is drift.
- For a live step added during review, apply Step 2's outside-repository assumption check
  and record what proved it before requesting authorization.
- Reflect: if the build seriously drifted from its plan, propose a process change.

### Record the previous build's assessment

Prepare one `onespec-score` line for the previous build; emit it at the checkpoint. These are model-assessed metrics;
do not copy mechanical git statistics into the line or write metrics into the project.
Read the installed OneSpec version (the adjacent `onespec/VERSION` when available) and the
reviewing model from host logs. State `unknown` when either cannot be observed; never guess
the model from memory or its own claimed identity. A required version that cannot be observed
cannot form a valid keyed report: state the missing evidence in the human summary. An unknown
host model can use `model=unknown`. Executor identity belongs to telemetry's host-log join and
is not a field in the report lines.


Run the checklist only when the resolved review setting requires it or `/oneplan review`
was requested. When it runs, load onereview through the host's normal skill mechanism when available,
keep the planning model as reviewer, and read [the maintainability checklist](maintainability.md)
and assess the entire build diff, including code the review subsequently fixed. Report core
and project severities separately. Scoring does not widen acceptance fixes: present other
findings to the author. Omit maintainability and findings when the checklist did not run.

### Canonical telemetry reports

Prepare reports while reviewing and planning, then print them once in the checkpoint message only,
inside one fenced `logfmt` block. A standalone review uses its final report message as the checkpoint.
Do not print metric lines in intermediate commentary or write them into the project.

Each report is one canonical logfmt line: a label followed by single-space-separated `key=value`
pairs. Quote a value containing a space, `=` or `"` with double quotes. Inside quotes, use only
`\"` and `\\` escapes. Keys are exact; missing or extra keys make a report malformed.

| Label | Required keys | Conditional keys |
|-------|---------------|------------------|
| `onespec-plan` | `build`, `volume`, `algorithmic`, `architectural`, `external_systems` | None |
| `onespec-score` | `build`, `skill`, `skill_version`, `model`, `acceptance`, `blocked_live_steps`, `planned_patches`, `checklist` | `failed_clause` only with acceptance fail; `core_high`, `core_medium`, `core_low`, `project_high`, `project_medium`, `project_low` only when the checklist ran |
| `onespec-finding` | `build`, `check`, `severity`, `location`, `note` | `rule` only for a project check |
| `onespec-checkpoint` | `build`, `failed_review_answers` | None |

Use a build ID matching `[A-Z]{2,}[0-9]+`, a `skill_version` matching `x.y.z`, non-negative
integer counts, complexity scores from 1 to 10, and an external-systems count. `planned_patches`
may instead be `unknown`. Acceptance is exactly `pass` or `fail`; checklist is `ran` or `skipped`.
Findings use a core check ID or `project`, severity `high`, `medium` or `low`, and a `file:line`
location; a project finding includes the rule's text. Omit conditional keys when inapplicable.
Telemetry derives the blocked-step percentage; do not print it as a report key.

Prepare the score and one line per finding at review time, the plan before execution, and the
checkpoint count only after observing the author's review answers. A revised plan before
execution prints a new plan line; the latest one before the start line or first patch commit
wins. Differing plans after execution starts make complexity unknown. Do not invent answers
or count unanswered questions as passed.

The bare labels are format version 1. A changed format gets a versioned label such as
`onespec-score/2`; do not improvise keys. Telemetry keeps reading the 0.5.0 fenced reports,
archives malformed or unsupported reports raw with a warning, and validates archived reports
again before joining them. Any value containing `<` or `>` is a placeholder and never joins.
Use placeholders in documentation examples, including these intentionally invalid examples:

```logfmt
onespec-score build=<ID> skill=oneplan skill_version=<x.y.z> model=<model> acceptance=fail failed_clause="<unobserved clause>" blocked_live_steps=<n> planned_patches=<n> checklist=skipped
onespec-finding build=<ID> check=<check> severity=<severity> location=<file:line> note="<one-line finding>"
onespec-plan build=<ID> volume=<n> algorithmic=<n> architectural=<n> external_systems=<n>
onespec-checkpoint build=<ID> failed_review_answers=<n>
```


Use actual acceptance evidence: an unobserved live clause cannot become `pass`. Record it as
`acceptance=fail` with the unobserved clause in `failed_clause`. Count planned patches blocked
by live steps; preserve an unavailable planned-patch denominator as `unknown`. Prepare the
assessment now and print it with the plan and observed answer count at the checkpoint.

## Step 2: Plan the next build

- State the title and material improvement.
- Verify every assumption the plan makes about anything outside the repo before
  the checkpoint, and record what proved it. The test: if learning the true
  answer would change the plan, check it now. Unchecked, it surfaces
  mid-execution, when the plan is already committed.
- Declare an **acceptance check**: how the improvement is verified. It asserts
  exactly what the build changes — no stricter. If the improvement is a live or
  external effect, the check must observe that effect (not only a suite or
  synthetic stand-in). Do not extend the build's scope without explicit
  approval.
- Script every clause a script can reproduce, and put it where something
  already runs it — a gate or tier the harness composes, not a bespoke check
  beside it. The per-build delta carries only what no tier reaches; an empty
  delta is a good result, a duplicated one is not.
- Name the clauses a script cannot reproduce — live and external effects — in
  the harness itself, so the executor records them rather than discovers them.
  A script never substitutes for observing a live effect; Step 1's rule is not
  relaxed by this one.
- Place each check of an external contract on the patch that introduces it;
  final acceptance re-checks it, it does not discover it.
- Edit the acceptance harness during this turn. The per-build delta is part of
  the plan the checkpoint presents, not something execution improvises. With
  checkpoint commands, the harness defines the build's authorize, accept and
  review: each authorization covers its action, scope and attempt cap, so
  changing the action or the scope asks again but a retry within the cap does
  not, and each review question takes the evidence it is about. Size the cap
  from the clause's cost (a paid or slow run gets a small one) and state it in
  the question.
- For each acceptance clause, ask who can execute it. A clause only the author can discharge (a write to a personal account, a production change, a physical observation, a paid call, a credential the agent does not hold) goes in an "Author action required at completion" section of the build, beside the patches rather than inside the acceptance prose. Name each action, who does it, and the clause it discharges. Shape it for a human: one reviewable file beats many interactive prompts. With checkpoint commands, an authorization is an authorize question and a verification is a review question; the section lists them.
- Assign the next sequential build number under the change spec's tag, e.g. `LC1`, at planning time only; backlog items carry no numbers. The number stays with the build.

For projects using the log: Add the build’s log items during Step 2, with the shared protocol's
sentences, scope and caps, including `approve build <ID>'s plan in <spec path> and start it with <executor>`
with the resolved executor (`self` means in the planner's session). Preserve existing author answers
when a plan stays within their grants.
Read author answers from the log at the checkpoint; report pending, blocked or declined items and
check the effects of `done` or `approved` items before treating them as satisfied. Do not approve an item on the
author's behalf or execute a grant whose conditions remain unclear.

## Step 3: Plan the patches

Break the build into ordered atomic patches named `<TAG><n>.1…`, the same string their commit subjects carry. Re-plan until every patch is atomic and verifiable:

- A patch is coherent: it changes one invariant and does not combine multiple
  change streams. Exception: it may bundle several changes of the same nature
  when each is too small to call out independently.
- One-off mutations of live state (such as statement run by hand against
  production, a DNS or provider change made outside code) — are declared when
  planned, kept separate from the code change motivating them, and approved at
  the checkpoint rather than mid-execution. 
    - Migrations and maintenance routines are exempt: they are code the author
  reviews in the patch, replayed identically in every environment and exercised
  by the gate. 
- Patch numbers restart at 1 for each build. Within a build, an executed patch
  freezes its number; unexecuted patches may be renumbered until the checkpoint
  approves the plan.


### Record complexity before execution

Estimate complexity from the final plan just written, before execution. Prepare one
`onespec-plan` line with the keys in Canonical telemetry reports; print it at the checkpoint.

Use integer scores with these fixed anchors; external systems mutated is a non-negative count:

- Volume: 1 one patch in one module; 3 three to five patches in two or three modules; 5 about
  eight patches across several modules; 7 twelve or more patches or six or more modules;
  10 most of the codebase.
- Algorithmic: 1 wiring, plumbing or configuration; 3 straightforward parsing or mapping;
  5 non-trivial logic with several cases, merging, caching or a state machine; 7 concurrency,
  consistency, failure recovery or a non-obvious algorithm; 10 research-grade.
- Architectural: 1 within the existing structure; 3 a new function or class in an existing
  module; 5 a new component or interface; 7 changed contracts across modules or a migration;
  10 a re-architecture.

A redo uses the same plan and complexity estimate. Preserve uncertainty rather than inventing
facts about external systems. Do not put the executor's identity into this line.

## Step 4: Author checkpoint

Make proposed changes to the change spec: append the new build record after the existing ones, with `Status: planned, awaiting author checkpoint`; the backlog stays last. When the author approves the plan, set `Status: planned, approved <date>`, then, when the project declares checkpoint commands, start one terminal tab for the author that runs the previous build's review and then the new build's authorize, so the author answers everything in one sitting. A failed review answer ends the sitting: rework the plan before asking for authorization. For projects using the log, read author answers from the log, check their effects and point the author to `/oneact edit` for outstanding items. Keep the proposed plan reviewable in the change spec and chat; the log carries its one-sentence actions.

At this checkpoint, start the hand-off watch for log projects through the host’s background
facility when it can resume this agent; report that it started or explicitly say you are not
watching. When resumed, report the changes and act on planner-owned items. On a plan approval
marked `done` or `approved`, run `onebuild` with the named build and executor, including a clear
executor override in the note, as described in Plan approval. An unclear note stops the action;
`declined` returns the plan for revision. Re-arm only while planner-owned work remains.

Present in one message: 
- the previous-build review (acceptance result, any uncommitted fix diff with its verification and a proposed commit message, reflection)
- the summary of the next-build plan (improvement, acceptance check, patch list). The plan will be either committed manually, or by `onebuild`.

Show a one-line cost/quality summary at the checkpoint, naming unknown cost or evidence.
When the checklist ran, include high-severity findings with that summary. After the author has
answered the existing review questions, prepare the `onespec-checkpoint` line for the previous
build with its observed `failed_review_answers` count. Print it with the prepared review,
findings and plan in the checkpoint's single logfmt block. The checkpoint line does not repeat
the assessment. Never emit a completed count before observing the checkpoint result.

- Let author request commit of the fixes. If requested, tag commit with the build tag (e.g. `LC1: <description>`).
- Start `onebuild` on the recorded plan approval, or let the author invoke it directly; both follow Plan approval.

## Closing the change spec

When no backlog items remain, skip Steps 2–3: the checkpoint presents the final build's review together with a proposal to fold the change spec into its parent spec and retire it by handing off to `onewrap`, which folds only after the author confirms.

When abandoning a branch of development, take inventory of the spec changes and developments that die with it.
