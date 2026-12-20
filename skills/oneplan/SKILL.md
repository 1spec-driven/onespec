---
name: oneplan
description: Run one planning turn — review the previous build, plan the next build and its atomic patches, and present both for author approval in one turn.
---

Before any other step, run `onespec --version` and compare its major and minor numbers with the adjacent
`VERSION` file. If the command is missing or fails, or those numbers differ, stop and name `onespec --version`.
Give the commands `uv tool install 'onespec[telemetry]==<version>'` and then `onespec skills install`, using
the full version from `VERSION`. The Git alternative is
`uv tool install "git+https://github.com/1spec-driven/onespec@v<version>"`, followed by
`onespec skills install`.


# Build

Builds are steps in the implementation of a change spec. Builds work well together with OneSpec skills but don't require them.

A **build** is a unit of work from the change spec's backlog. Its core is a statement of **what materially improved over the current state** — user-inspectable change in product, or (rarely) an internal outcome expressed as a significant change in codebase metrics (all warnings eliminated, a module removed, …). Build should include a one-sentence title that summarizes the build statement.

Builds have names: <TAG><Build-number> where TAG is one to four capital letters matching the name of the change spec.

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

- `Status: planned, awaiting author checkpoint` — keep the proposed record uncommitted and revise it in place
- `Status: planned, approved <date>` — the Planner or OneBuild commits the record with the author's answers at approval, before dispatch or execution
- `Status: executed, pending author verification` — every patch is committed, but acceptance has a clause only the author can discharge
- `Status: implemented <date> (commits <TAG><n>.*)`

Each build record contains these parts in order:

1. `Status:`
2. Improvement
3. Acceptance
4. Author actions at completion
5. Patches
6. Builder log — only the path to the Builder log file outside the checkout. The file itself
   holds the logfmt lines.
7. Review

Goal tracking applies only to a change spec whose goals carry points. A spec without goals, or
whose goals have no points, is planned and reviewed as before: no goal tags, no goal, delivery or
fix lines, and no report of work tied to no goal. A goal without points is not tracked.

At the start of a spec the author gives each goal points for its importance relative to the other
goals, generously, around 100 each, written `(G<n>=<points>)` after the goal ID. Each backlog item
adds points to the goal it serves, written `(G<n>+<points>)`; an item serving two goals carries
both in one tag, `(G1+3,G2+2)`. The author assigns item points; the Planner may propose them,
flagged as proposed. When a goal falls behind its intended balance, the author gives it dated
adjustment points with a reason; a goal's progress is its delivered item points over its item
points, and overall progress weights each goal's progress by its item points plus its adjustment
points, so adjustment points need no delivery of their own. An item or patch without a tag is
work tied to no goal. A backlog item an agent proposed is marked `(agent-proposed)`.

A patch is one coherent, verified change; inside a build it lands as exactly one commit named `<TAG><n>.<k>`, the same string as its commit subject. A plan breaks an item's points onto the patches that deliver them: each patch line carries its tag after its ID, `GT1.3 (G1+20,G2+30): <title>`, the tag stays in its commit subject, and the build's promise is the sum of its patch tags. Patch numbers restart at 1 for each build.

A finished change spec is a record of what was built, not a plan: plan from this layout, never from a finished spec. Retiring a change spec keeps its `Status:` lines.


# Build Cycle

One cycle turn covers Steps 1–3 below and ends at the author checkpoint. Execution (`onebuild`) runs between checkpoints, possibly by a different agent, so both the build record and the approved plan must be self-contained in the change spec.

## OneSpec settings

Resolve each key independently: invocation > project agent instructions > system config > default.
Read a `## OneSpec settings` section in the project's `AGENTS.md` or `CLAUDE.md`, one key per
line, for example `- review: always` and `- builder: muse`. Conflicting project declarations
are a visible configuration error; do not silently choose one.

- `review: always | on-demand | never`, default `on-demand`: run the maintainability checklist
  on every review, only when requested, or never by default. An explicit `/oneplan review`
  forces it once regardless of the other settings.
- `builder: self | <Builder name>`, default `self`: select who executes `onebuild`.
  OnePlan reads settings but does not dispatch a Builder.

A project can also declare `unit tests: <command>`, `integration tests: <command>`, and
`integration tests run: end of build | every patch | never` in its agent instructions. Each key is
optional. Dispatch reports the resolved test policy for self execution and passes it to a delegated
Builder. Integration tests default to `end of build`.

The retired `build_logs` setting is an error. Builder logs live in the OneSpec log directory.

Use `builder: <name>` as the invocation override. OneBuild passes it as `onespec dispatch --builder <name>`.

Configuration is optional. Read overrides from `$ONESPEC_CONFIG` when set. Otherwise read `onespec/config.toml` under the
platform's standard user config directory: macOS `~/Library/Application Support`, Linux
`$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`. Settings live in `[settings]`.
The built-in Builders are `claude`, `codex`, `muse`, `grok` and `cursor`. Use `onespec builders`
to see every Builder's source and installation status, including the executable path when found.
A same-named `[builders.<name>]` table replaces the whole built-in Builder. Each table names its
`agent`. Omit `model` or `effort` to use the agent's defaults. Cursor requires a model when setting effort.
Use an `args` array for additional arguments and an `env` table for Builder environment variables.
The Builder's `command` field is retired.
Dispatch starts Claude, Codex, Grok and Muse without approval prompts or an agent sandbox.
It reports `permissions: unrestricted (no prompts, no sandbox)` for those Builders. Cursor
runs with its own permissions. Existing Codex Builder tables may keep `permissions = "codex"`
for compatibility. Dispatch uses the same arguments for Codex with or without that setting.
Optional `[review] command` selects one fixed reviewer agent for maintainability checks, as a
template with `{prompt}` once as a separate argument, for example
`claude -p --model claude-sonnet-5-5 {prompt}`. It runs as that agent normally runs, with its own
instructions, skills and permissions. The retired `model` setting is a visible error naming
`command`. Setup and dispatch validate the template before starting work. The reviewer has a
30-minute timeout and a 1 MiB output limit, which its prompt states; a failed command is a visible
error. The reviewer ends with `onespec-review result=complete` or
`onespec-review result=incomplete note=<what was not checked>`. Record `checklist=ran` with counts
only for a review the helper reports as `review=complete`; otherwise record `checklist=skipped`.
Each `[launcher]` entry replaces its own template. The defaults use programs on `PATH`.

- `command` uses `onespec launch hc --name {name} --cwd {cwd} {builder_command} {task}`.
- `wait` uses `hc wait {name}`.
- `close` uses `hc kill {name}`.
- `which` uses `hc exec which {program}`. With no `hc` program and no `which` override, check the current `PATH`.

The default launch requires `hc ls` to succeed within ten seconds. If it fails, install `hc`,
configure `[launcher]`, or use `builder: self`. Dispatch requires the selected Builder to be installed.
Templates name a program first and run without a shell. Invalid templates fail before any command starts.
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected Builder is a visible error.
Read and validate the needed configuration before starting any Builder.

The package ships model prices with a source and date for each entry. A `[prices."<model>"]`
table replaces that model's entire entry.


## Author checkpoint

In every project, one author checkpoint separates builds. Present the previous build's review and the next
build's plan together in one sitting. Collect all author answers there, outside execution.

Projects whose agent instructions declare an authorize or review checkpoint command keep using those commands
unchanged until explicitly migrated. The accept command asks nothing. Every other project uses author items
in the change spec; there is no separate status log.

Only the Planner writes author items. Each action is followed by a line starting `AUTHOR:` after indentation
and an optional list marker. Nothing after the colon means open; any text means answered. Accept synonyms
and misspellings in free-text answers; ask when the intent is unclear. The Planner writes `AUTHOR:observed <evidence>` when it has observed an item's effect (an installed version,
a tag or a file); approvals and grants stay the author's. Preserve
existing grants, their scope, attempt caps and answer conditions. Author actions are batched at the checkpoint
between builds; plans contain no mid-build author actions. Each item asks one action answerable in
one word; give a second step its own item. Write an open item as `AUTHOR: ` with a trailing space;
whitespace-only answers remain open.

The Planner leaves the new build record uncommitted with `Status: planned, awaiting author checkpoint`.
Revise an early replan in place.

## Author gate

Run `onespec gate <change-spec>`. It lists open actions with source lines and
exits 1; no open items prints nothing and exits 0. An unreadable file or unterminated code fence exits 2 and
names the source. A failed gate is a visible error, never proof that no items remain. Fenced examples do not count.
OnePlan runs it at the start of review, then reviews and plans even with open items. Present the
previous build's open completion items and the new plan's grants together at the checkpoint.
A gate error still stops.

## Plan approval

The author approves the plan at the checkpoint or by invoking
`/onebuild` on the named plan. At approval, the Planner or the agent running OneBuild sets
`Status: planned, approved <date>` and commits the build record and the author's answers together as
`<TAG><n>: Approve the plan` before dispatch or the first patch.
When that approval is already committed, preserve it without an empty commit. Preserve an already-approved build's grants and answer conditions.

## Relaunching a Builder

When a Builder gets stuck and only the author can act, the Planner writes the author item for the
unplanned checkpoint.
The Planner reads the Builder log file and new commits when it stops, relaunches when it made progress,
and raises the issue with the author when it did not. Before starting a replacement, dispatch reads that
build's log and closes each terminal named by an `event=start` line through `launcher.close`. If the close
command is missing or fails, dispatch warns and continues. Relaunch as often as progress needs, with no
limit; an operation's attempt cap still applies across relaunches.

The Planner records plan and review reports around the build, the Builder commits and records execution,
and the author writes answers at the checkpoint.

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

## Review evidence

Plan a clause that observes the reviewing OnePlan's own report lines as the next review's
evidence, outside this build's acceptance. Observe it after the Planner writes those lines to the build log.

Acceptance evidence remains valid when every later commit changes only files the acceptance command does not read:
the build record, other change specs and docs, or a release's version. Pin the original evidence head and tree,
and inspect every later diff before reusing that evidence; record which commits qualify and the files they change.
Any other change requires re-verification.

## Live checks and capped attempts

A live check records the output line of the command its acceptance clause names, not a count made beside it.
Quote the checked output in the evidence so the result can be compared to the clause.

Before a capped operation, check its outside dependencies and record the observed result.
If a dependency check fails, stop before starting the operation; spend no attempt.
Count an attempt when the operation starts, including an operation that fails, and account
for it before a retry. Apply this rule with both author-item and checkpoint-command grants.


## Checkpoint commands

Only for projects using checkpoint commands: a project may declare checkpoint commands in its agent instructions (`AGENTS.md`, `CLAUDE.md`), one per role, with `<tag>` standing for the build tag:

- **authorize**: asks the author to authorize the build's costly or outward actions (pushes, paid runs, workflow dispatches) and records the answers. Run at Step 4, once the author approves the plan, in the same sitting as the previous build's review.
- **accept**: gathers the build's evidence (gates on the committed head, observed live effects) and asks nothing. The Builder runs it at the end of execution; a step that needs an answer the author has not recorded stops it.
- **review**: runs accept, then asks the author's verification questions about the recorded evidence. Run at Step 4 of the next cycle, before authorize, in the same sitting.

Run the previous build's review and the new build's authorize back to back in the Step 4 sitting. The author's own operations that follow a build, such as the merge and the release, happen before the cycle turn starts. Start authorize and review where the author can answer them, such as a terminal tab the author types in; never answer them on the author's behalf. For all other projects, use the shared Author checkpoint protocol.

An authorization names the action, its scope, and a cap on attempts, for example "dispatch `release.yml` from the PR branch on any head, at most 3 times". A failed attempt is fixed and retried inside that grant without asking again; a new head of the same branch is not a new action. Changing the action, widening its scope, or spending the cap asks the author again.

## Step 1: Review the previous build

Run the open-item gate on this change spec. If any author items are open,
list them and continue reviewing and planning; present them at the checkpoint with the new plan's grants.
On a gate error, report it and stop.

Skip if this is the first build of the change spec. The previous build may have been executed by a different agent — review from the record (the change spec and commits tagged `<tag><build>.*`), not from conversation memory.

- Run `onespec inspect <spec> <ID> [--redo <n>]` and review its missing patches, subject drift and extra commits.
- Flag a fully specified build record without a valid `Status:` line as a defect.
- Check the previous build's "Author actions at completion" items. List an outstanding item as open, never passed, and present it with the new plan's grants at the checkpoint.
- Use the acceptance head and tree and the files listed for each later commit by `onespec inspect`. Reuse the recorded acceptance
  when every later commit changes only files the acceptance command does not read (the build record, other
  change specs and docs, or a release's version), and record those commits and the files they change;
  re-run only otherwise. Use the build's accept command when the project declares checkpoint commands. It asks nothing; the review questions wait for Step 4. The author has merged and released before the turn starts. Acceptance inherits the live/external rule: green suite alone does not pass a live claim — observe the real effect; missing or denied proof is a block, not a pass. Fix issues and re-verify until it passes, keeping all fixes **uncommitted**.
- Update the previous build's status before planning or presenting the checkpoint. When all patches are
  committed and acceptance passed with every completion item resolved, set
  `Status: implemented <date> (commits <TAG><n>.*)`. When only author verification remains, set
  `Status: executed, pending author verification`. Replace `planned, approved` when the patches have
  been committed. Keep any failed or unobserved acceptance clause open in the review.
- For patches that claimed a live/external effect, confirm the record shows that effect was observed (not only a green suite or synthetic stand-in). A blocked live step that was marked done or skipped is drift.
- For a live step added during review, apply Step 2's outside-repository assumption check
  and record what proved it before requesting authorization.
- Reflect: if the build seriously drifted from its plan, propose a process change.
- After the review, run `onespec dispatch --close <terminal>`
  for each terminal listed by `onespec inspect`. With no `launcher.close`, name the terminals as
  left open. Report a missing log path from the inspect error. If inspect lists no terminal, say so; never guess a
  terminal name. A failed close is a visible error; report its output and the terminal to
  inspect before retrying.

### Record the previous build's assessment

Prepare one `onespec-score` line for the previous build and append it with `onespec report`. These are model-assessed metrics;
do not copy mechanical git statistics into the line or write metrics into the project.
Read the installed OneSpec version (the `VERSION` beside this skill's `SKILL.md`) and the
reviewing model from host logs. State `unknown` when either cannot be observed; never guess
the model from memory or its own claimed identity. A required version that cannot be observed
cannot form a valid keyed report: state the missing evidence in the human summary. An unknown
host model can use `model=unknown`. Builder identity belongs to telemetry's host-log join and
is not a field in the report lines.


Run the checklist only when the resolved review setting requires it or `/oneplan review`
was requested. When it runs and system config sets `[review] command`, run
`onespec dispatch --review <spec> <ID> --skill-dir <absolute-skill-directory>` with this skill's directory. The command finds the
build's commit range and includes [the maintainability checklist](maintainability.md)
in its prompt. It prints the reviewer's output, a `warning:` line for each finding it cannot
count or whose location does not exist, and a final
`review=<complete|incomplete|unknown> core=h/m/l project=h/m/l` line it counts itself. The
reviewer states `result=complete` or `result=incomplete` on its own last line; a missing or
malformed line is `unknown`. Only `review=complete` is scored: record `checklist=ran` with
the counts in the `onespec-score` line and weigh the warnings; the reviewer's session retains
the findings under its agent's model. For `incomplete` or `unknown`, record `checklist=skipped`
with no counts, name the incomplete review and what it left unchecked in the human summary, and
still present its findings to the author. A nonzero exit or timeout stops the review with a
visible error. Without `[review] command`, say that the planning model is reviewing, load
onereview through the agent's normal skill mechanism when available, and assess the entire
build diff, including code the review subsequently fixed. Report core and project severities
separately. Scoring does not widen acceptance fixes: present other findings to the author.
Omit maintainability and findings when the checklist did not run.

### Telemetry reports

From the project, run `onespec report --help` for the report labels and keys. Append each prepared line with
`onespec report '<line>'`. For a redo review pass `--redo <n>`. Append the review's score first, followed by
its findings. Keep the checkpoint message in prose and the reports in the build log.

Write complexity and goal promises before execution. Record the checkpoint count after observing the author's
review answers. Use observed evidence for the review and leave unsupported assessments out of the log. State any
missing evidence in the human review. Planning findings count toward planning impact.


Use actual acceptance evidence: an unobserved live clause cannot become `pass`. Record it as
`acceptance=fail` with the unobserved clause in `failed_clause`. Count planned patches blocked
by live steps; preserve an unavailable planned-patch denominator as `unknown`.

When the change spec tracks goals, prepare one `onespec-delivery` line per goal the build promised,
judged patch by patch on the real product: sum the points of its patches whose promised outcome works. Award nothing for a
missing, placeholder or `unknown` result, or for a check that could not run, and name the reason
in the line's note. Report every untagged backlog item and patch as work tied to no goal. File a
defect the plan caused as a finding with `check=planning`, so it counts toward planning impact,
never the Builder's. For each defect the review itself fixes, prepare one `onespec-fix` line
charged to the build that introduced it, with `patch=` when the defect came from one patch and
`cause=planning` when a planning finding caused it, and append it with `onespec report`.
A planning fix is charged to planning, never to the Builder's net delivery. Fix lines add up; to
correct one, append it again with the same patch and note, and the later line replaces it.

When it tracks goals, run `onespec progress <change-spec>` after the delivery lines are appended and quote its
output in the review: delivered item points over item points for each goal, and the overall
completeness. The command counts adjustment points as none until the specs define their written
form, and says so. The review carries each unmet patch into the backlog as an item with its tags, so undelivered work stays
visible until a later build delivers it. Mark a backlog item an agent proposed
`(agent-proposed)`; when a plan takes up such an item, the checkpoint asks about each such item
by name before approval.

## Step 2: Plan the next build

- State the title and material improvement.
- Verify every assumption the plan makes about anything outside the repo before
  the checkpoint, and record what proved it. The test: if learning the true
  answer would change the plan, check it now. Unchecked, it surfaces
  mid-execution, when the plan is already committed.
- When Facts record changed outside state that an acceptance command reads (a deleted directory
  or a new sandbox), run that command once at planning and record the result.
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
  the harness itself, so the Builder records them rather than discovers them.
  A script never substitutes for observing a live effect; Step 1's rule is not
  relaxed by this one.
- Place each check of an external contract on the patch that introduces it;
  acceptance does not repeat a check that already ran on the same code.
- Edit the acceptance harness during this turn. The per-build delta is part of
  the plan the checkpoint presents, not something execution improvises. With
  checkpoint commands, the harness defines the build's authorize, accept and
  review: each authorization covers its action, scope and attempt cap, so
  changing the action or the scope asks again but a retry within the cap does
  not, and each review question takes the evidence it is about. Size the cap
  from the clause's cost (a paid or slow run gets a small one) and state it in
  the question.
- For each acceptance clause, ask who can execute it. A clause only the author can discharge (a write to a personal account, a production change, a physical observation, a paid call, a credential the agent does not hold) goes in an "Author actions at completion" section of the build, beside the patches rather than inside the acceptance prose. Name each action, who does it, and the clause it discharges. Shape it for a human: one reviewable file beats many interactive prompts. With checkpoint commands, an authorization is an authorize question and a verification is a review question; the section lists them.
- Assign the next sequential build number under the change spec's tag, e.g. `LC1`, at planning time only; backlog items carry no numbers. The number stays with the build.
- From the project, run `onespec dispatch --log-path <ID>`
  and write the returned path in the build record's `**Builder log.**` section.

Write each author action and its `AUTHOR:` answer marker in the build record. Batch them at the
checkpoint; the plan contains no mid-build author actions. Preserve existing grants and answer conditions.

## Step 3: Plan the patches

A patch definition carries its own verification, if any; acceptance does not restate it.
Prefer durable tests or drills over one-time verification. Add build-level verification beyond
the patches only when needed.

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
- When the change spec tracks goals, break each taken-up backlog item's `(G<n>+<points>)` tags down
  onto the patches that deliver them, writing each patch's tag after its patch ID (`<TAG><n>.<k> (G1+20,G2+30): <title>`); the
  tag stays in the patch's commit subject. A patch with no tag is overhead tied to no goal.
  Prepare one `onespec-goal` line per goal the plan takes up, with the summed points of its
  patches, and append the lines with `onespec report`. The latest set before the
  build's start line or first patch is the promise. Flag points the Planner proposed until the
  author approves them.


### Record complexity before execution

Estimate complexity from the final plan just written, before execution. Prepare one
`onespec-plan` line using `onespec report --help` and append it before execution.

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
facts about external systems. Do not put the Builder's identity into this line.

## Step 4: Author checkpoint

Append the proposed build record after the existing builds and before the backlog. Follow Plan approval and keep the proposal uncommitted at the checkpoint. When the project declares checkpoint commands, start one terminal tab for the author that runs the previous build's review and then the new build's authorize, so the author answers everything in one sitting. A failed review answer ends the sitting: rework the plan before asking for authorization. For other projects, read the change spec's author answers at this checkpoint, resolve unclear
intent with the author and preserve their conditions. Do not write a separate log or watch the author.
Keep the plan reviewable in the change spec and chat. After approval, start the named Builder through
OneBuild or let the author invoke it directly; follow the terminal hand-off when delegated.

Present in one message: 
- the previous-build review (acceptance result, any uncommitted fix diff with its verification and a proposed commit message, reflection)
- when the spec tracks goals, the output of `onespec progress <change-spec>` with the proposed build's tags counted as unearned item points
- the previous build's open completion items and the new plan's grants, together
- the summary of the next-build plan (improvement, acceptance check, patch list)

When the checklist ran, list its high-severity findings at the checkpoint. After the author has
answered the existing review questions, prepare the `onespec-checkpoint` line for the previous
build with its observed `failed_review_answers` count and append it with `onespec report`. Never record a
completed count before observing the checkpoint result. Append any prepared review, findings, goal and plan
lines that have yet to be written, then send the checkpoint summary.

- Let author request commit of the fixes. If requested, tag commit with the build tag (e.g. `LC1: <description>`).
- Start `onebuild` on the recorded plan approval, or let the author invoke it directly; both follow Plan approval.

## Closing the change spec

When no backlog items remain, skip Steps 2–3: the checkpoint presents the final build's review together with a proposal to fold the change spec into its parent spec and retire it by handing off to `onewrap`, which folds only after the author confirms.

When abandoning a branch of development, take inventory of the spec changes and developments that die with it.
