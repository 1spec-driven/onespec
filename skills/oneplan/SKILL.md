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
- `Status: planned, approved <date>` — the author approved the plan at the checkpoint, by saying so or by invoking `onebuild` on it; OneBuild commits the approval before dispatch or execution
- `Status: executed, pending author verification` — every patch is committed, but acceptance has a clause only the author can discharge
- `Status: implemented <date> (commits <TAG><n>.*)`

Each build record contains these parts in order:

1. `Status:`
2. Improvement
3. Acceptance
4. Author actions at completion
5. Patches
6. Builder log — only the path to the gitignored Builder log file
   (`<build_logs>/<ID>.build.log`); the file itself holds the logfmt lines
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
- `builder: self | <builder-table name>`, default `self`: select who executes `onebuild`.
  OnePlan reads settings but does not dispatch a Builder.
- `build_logs: <path>`, default `logs`: directory the Builder writes its log file to, relative to
  the root of the checkout the Builder runs in when not absolute. The Builder log file for a build
  is `<build_logs>/<ID>.build.log`, or `<build_logs>/<ID>.redo<n>.build.log` for a redo. A project
  can relocate it by setting `build_logs` in its agent instructions or system config.

Use `builder: <name>` as the invocation override; OneBuild passes it as `dispatch.py --builder <name>`.

Read TOML from `$ONESPEC_CONFIG` when set. Otherwise read `onespec/config.toml` under the
platform's standard user config directory: macOS `~/Library/Application Support`, Linux
`$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`. Settings live in `[settings]`;
`[builders.<name>]` supplies a `command`; `[launcher]` supplies its `command` template.
A Builder may set `permissions = "codex"` beside its `command`. Dispatch then sets approval
`never` and selects a profile extending `:workspace`, with the repository's git common
directory and the current build's `ALLOW: write <path>` entries writable. Paths must be
absolute after home expansion; spaces and quotes remain literal. A relative path or an
unknown permissions adapter stops dispatch before starting a Builder. Without `permissions`,
dispatch reports that the Builder runs with its own permissions.
The build's `ALLOW: network` line adds `network={enabled=true}` to the Codex profile, allowing
all hosts. Without that line, the profile inherits `:workspace`'s network denial and dispatch
reports network is off. Other `ALLOW:` directives are errors and start no Builder.
Optional `[review] command` selects one fixed reviewer agent for maintainability checks, as a
template with `{prompt}` once as a separate argument, for example
`claude -p --model claude-sonnet-5-5 {prompt}`. It runs as that agent normally runs, with its own
instructions, skills and permissions. The retired `model` setting is a visible error naming
`command`. Setup and dispatch validate the template before starting work. The reviewer has a
30-minute timeout and a 1 MiB output limit; a failed command is a visible error.
Optional `[launcher] wait` observes a dispatched terminal using `{name}` once as a separate argument.
Optional `[launcher] close` closes it after review, also using `{name}` once as a separate argument.
Optional `[launcher] which` checks Builder programs in the launcher's environment, with `{program}`
once as a separate argument (for example `hc exec which {program}`). Setup and dispatch report
that environment; a failed or empty lookup stops before starting a Builder. Without it, they
check the current `PATH` and report that fallback.
Templates name a program first and run without a shell. Invalid templates fail before any command starts.
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected Builder is a visible error.
Read and validate the needed configuration before starting any Builder. The skills run on
hosts without the `onespec` command, so do not require that command to read these settings.


## Author checkpoint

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

Use the bundled [open-item gate](authoritems.py) with Python 3.13 or later:
`python3 <absolute-skill-directory>/authoritems.py <change-spec>`. It lists open actions with source lines and
exits 1; no open items prints nothing and exits 0. An unreadable file or unterminated code fence exits 2 and
names the source. A failed gate is a visible error, never proof that no items remain. Fenced examples do not count.
OnePlan runs it before anything else, then reviews and plans even with open items. Present the
previous build's open completion items and the new plan's grants together at the checkpoint.
A gate error still stops.

Dispatch uses `python3 <absolute-skill-directory>/authoritems.py <change-spec> --dispatch <ID>`.
It excludes only build `<ID>`'s `**Author actions at completion.**` section, from that heading to
its next bold section heading or build heading; every other open item blocks dispatch. `dispatch.py`
runs this gate before resolving a Builder. OneBuild runs the same gate before its first patch
when it builds as `self`; an error or open item stops execution.

### Plan approval

The author approves the plan at the checkpoint and the Planner sets `Status: planned, approved <date>`.
The Planner commits the new build record when it writes it, as `<TAG><n>: Plan <title>`.
Running `/onebuild` also approves its named plan. The agent running OneBuild sets the approved status
and commits it with the author's answers as `<TAG><n>: Approve the plan` before dispatching or before the first patch.
When that approval is already committed, preserve it without an empty commit. Preserve an already-approved build's grants and answer conditions.

### Builder log file and relaunching

The Builder writes its log to `<build_logs>/<ID>.build.log`, or `<build_logs>/<ID>.redo<n>.build.log`
for a redo, where `build_logs` is a OneSpec setting (default `logs` relative to the root of the checkout
the Builder runs in). On its first write the Builder creates that directory with a `.gitignore` holding
`*`, so the logs stay out of git without editing the project's ignore file. The build record's
`**Builder log.**` section holds only that path, which the Planner writes when it plans the build.
The Builder writes one logfmt line per outcome — a patch's verification, a dependency check, an attempt,
being stuck, resuming, the final acceptance or the hand-off. Quoted command output goes to the evidence
file the line names. Order a line's keys by importance to the author: `event` first,
then `message` with free text saying what was checked, attempted or blocked, then the outcome (`result` or
`verdict`, then `error`, counts or the attempt), then the remaining details, and end with `time`. Leave out keys
the section already implies, such as `build`; put context the author rarely needs after the details.
A line over 120 characters wraps between pairs, with continuation lines indented two spaces.
The initial `event=start terminal=<name>` stays on one line. Commit and tree SHAs use 8 hex digits.
Keep the acceptance command, head, tree, verdict, counts and evidence path in the log; put
`python`, `uv`, `host`, `platform` and the script hash in the evidence file it names. For example:

```logfmt
event=verify message="farewell.txt reads goodbye" result=pass time=2026-11-18T15:10
event=attempt message="live provider check" attempt=1/2 time=2026-11-18T15:11
event=stuck message="needs the token file in the temporary directory" time=2026-11-18T15:12
event=accept message="final acceptance" verdict=pass passed=42 failed=0 skipped=0
  command="uv run pytest -q -rs" evidence="/tmp/onespec-sc2/accept.txt" head=1234abcd tree=5678abcd
  time=2026-11-18T15:13
```

A stuck Builder reports to the Planner in chat when watched or with an `event=stuck` line, then stops.
This makes an unplanned checkpoint: if the author must act, only the Planner writes the author item.
The Planner reads the Builder log file and new commits when it stops, relaunches when it made progress,
and raises the issue with the author when it did not. Relaunch as often as progress needs, with no limit;
an operation's attempt cap still applies across relaunches.

Before performing a capped operation, record its attempt in the Builder log so an early failure still
counts. Check outside dependencies first as described in Build evidence and capped attempts.

One writer at a time: the Planner writes the plan and review, the Builder commits and writes its log file,
and the author writes answers at the checkpoint. No locks or restore logic are needed.

### Terminal hand-off

For a dispatched build, use `python3 <absolute-skill-directory>/dispatch.py --wait <terminal> --seconds <n>`.
The helper accepts 0–3600 seconds and uses optional `launcher.wait`, with `{name}` exactly once as a separate
argument. It waits for actual terminal completion with a timeout; timeout is not completion. A nonzero wait
exit or startup failure is a visible error. It terminates and reaps only its own wait process on timeout or
failure, leaving the Builder alone. Use a wait-only command, never one that launches work.

First check that the host can run a background command and resume this agent on completion. When supported,
start a bounded wait and report its duration; on a limit, re-arm while the Builder is active. Without that host
facility or without `launcher.wait`, say "I am not watching" and report the terminal name. Do not claim a
watch started when it did not. Do not watch the author's answers. Review the delivered build at the next OnePlan.


## Build evidence and capped attempts

Plan a clause that observes the reviewing OnePlan's own report lines as the next review's
evidence, outside this build's acceptance. Observe it after the checkpoint that emits those
lines.

Acceptance evidence remains valid when every later commit changes only files the acceptance command does not read:
the build record, other change specs and docs, or a release's version. Pin the original evidence head and tree,
and inspect every later diff before reusing that evidence; record which commits qualify and the files they change.
Any other change requires re-verification.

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

For projects using checkpoint commands, all author answers are given at a checkpoint, never mid-execution: the author intervenes once per cycle, in one sitting at Step 4 that runs the previous build's review and the new build's authorize back to back. The author's own operations that follow a build, such as the merge and the release, happen before the cycle turn starts. Start authorize and review where the author can answer them, such as a terminal tab the author types in; never answer them on the author's behalf. For all other projects, use the shared Author checkpoint protocol.

An authorization names the action, its scope, and a cap on attempts, for example "dispatch `release.yml` from the PR branch on any head, at most 3 times". A failed attempt is fixed and retried inside that grant without asking again; a new head of the same branch is not a new action. Changing the action, widening its scope, or spending the cap asks the author again.

## Step 1: Review the previous build

Before anything else, run the open-item gate on this change spec. If any author items are open,
list them and continue reviewing and planning; present them at the checkpoint with the new plan's grants.
On a gate error, report it and stop.

Skip if this is the first build of the change spec. The previous build may have been executed by a different agent — review from the record (the change spec and commits tagged `<tag><build>.*`), not from conversation memory.

- Check the commits against the build's planned patches by comparing each commit subject to the patch name literally; note drift.
- Check that the previous build record has a valid `Status:` line and set it from what the record shows. Any of the four statuses the record layout lists is valid, including `planned, approved`. Flag a fully specified build record without a valid `Status:` line as a defect.
- Check the previous build's "Author actions at completion" items. List an outstanding item as open, never passed, and present it with the new plan's grants at the checkpoint.
- Inspect every later diff against the original evidence head and tree; reuse the recorded acceptance
  when every later commit changes only files the acceptance command does not read (the build record, other
  change specs and docs, or a release's version), and record those commits and the files they change;
  re-run only otherwise. Use the build's accept command when the project declares checkpoint commands. It asks nothing; the review questions wait for Step 4. The author has merged and released before the turn starts. Acceptance inherits the live/external rule: green suite alone does not pass a live claim — observe the real effect; missing or denied proof is a block, not a pass. Fix issues and re-verify until it passes, keeping all fixes **uncommitted**.
- For patches that claimed a live/external effect, confirm the record shows that effect was observed (not only a green suite or synthetic stand-in). A blocked live step that was marked done or skipped is drift.
- For a live step added during review, apply Step 2's outside-repository assumption check
  and record what proved it before requesting authorization.
- Reflect: if the build seriously drifted from its plan, propose a process change.
- After the review, read every `event=start` line from the reviewed build's Builder log file
  (`<build_logs>/<ID>.build.log`, and the redo file when reviewing a redo) and run
  `python3 <absolute-skill-directory>/dispatch.py --close <terminal>` for each terminal they
  name. With no `launcher.close`, name the terminals as left open. A missing log file is a
  visible error naming the path. If the log file records no terminal, say so; never guess a
  terminal name. A failed close is a visible error; report its output and the terminal to
  inspect before retrying.

### Record the previous build's assessment

Prepare one `onespec-score` line for the previous build; emit it at the checkpoint. These are model-assessed metrics;
do not copy mechanical git statistics into the line or write metrics into the project.
Read the installed OneSpec version (the adjacent `onespec/VERSION` when available) and the
reviewing model from host logs. State `unknown` when either cannot be observed; never guess
the model from memory or its own claimed identity. A required version that cannot be observed
cannot form a valid keyed report: state the missing evidence in the human summary. An unknown
host model can use `model=unknown`. Builder identity belongs to telemetry's host-log join and
is not a field in the report lines.


Run the checklist only when the resolved review setting requires it or `/oneplan review`
was requested. When it runs and system config sets `[review] command`, run
`python3 <absolute-skill-directory>/dispatch.py --review <spec> <ID>`. The helper finds the
build's commit range and includes [the maintainability checklist](maintainability.md)
in its prompt. It prints the reviewer's output, a `warning:` line for each finding it cannot
count or whose location does not exist, and a final `core=h/m/l project=h/m/l` line it counts
itself. Copy those counts into the `onespec-score` line and weigh the warnings; the reviewer's
session retains the findings under its agent's model. A nonzero exit or timeout stops the review
with a visible error. Without `[review] command`, say that the planning model is reviewing, load
onereview through the agent's normal skill mechanism when available, and assess the entire
build diff, including code the review subsequently fixed. Report core and project severities
separately. Scoring does not widen acceptance fixes: present other findings to the author.
Omit maintainability and findings when the checklist did not run.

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
| `onespec-goal` | `build`, `goal`, `points` | None |
| `onespec-delivery` | `build`, `goal`, `earned`, `result`, `note` | None |
| `onespec-fix` | `build`, `points`, `note` | `patch` only when the defect came from one patch; `cause=planning` only when the plan caused it |

Use a build ID matching `[A-Z]{2,}[0-9]+`, a `skill_version` matching `x.y.z`, non-negative
integer counts, complexity scores from 1 to 10, and an external-systems count. `planned_patches`
may instead be `unknown`. Acceptance is exactly `pass` or `fail`; checklist is `ran` or `skipped`.
Findings use a core check ID, `project` or `planning`, severity `high`, `medium` or `low`, and a `file:line`
location; a project finding includes the rule's text, and a planning finding counts toward planning
impact, never the Builder's. Omit conditional keys when inapplicable.
Telemetry derives the blocked-step percentage; do not print it as a report key.

A goal ID matches `G[0-9]+`. Goal and fix `points` are positive integers; delivery `earned` is a
non-negative integer no greater than the goal's promised points once joined. A delivery `result`
is exactly `verified`, `partial`, `failed` or `unverified`; `verified` earns all the promised
points, `partial` fewer, and `failed` and `unverified` earn none. A check that could not run or
printed `unknown` earns nothing. A fix `patch` names the patch the defect came from, `<ID>.<k>`.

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
onespec-goal build=<ID> goal=<G1> points=<n>
onespec-delivery build=<ID> goal=<G1> earned=<n> result=<verified|partial|failed|unverified> note="<evidence>"
onespec-fix build=<ID> patch=<ID>.<k> cause=planning points=<n> note="<what was fixed>"
```


Use actual acceptance evidence: an unobserved live clause cannot become `pass`. Record it as
`acceptance=fail` with the unobserved clause in `failed_clause`. Count planned patches blocked
by live steps; preserve an unavailable planned-patch denominator as `unknown`. Prepare the
assessment now and print it with the plan and observed answer count at the checkpoint.

When the change spec tracks goals, prepare one `onespec-delivery` line per goal the build promised,
judged patch by patch on the real product: sum the points of its patches whose promised outcome works. Award nothing for a
missing, placeholder or `unknown` result, or for a check that could not run, and name the reason
in the line's note. Report every untagged backlog item and patch as work tied to no goal. File a
defect the plan caused as a finding with `check=planning`, so it counts toward planning impact,
never the Builder's. For each defect the review itself fixes, prepare one `onespec-fix` line
charged to the build that introduced it, with `patch=` when the defect came from one patch and
`cause=planning` when a planning finding caused it, and print it in the checkpoint's report block.
A planning fix is charged to planning, never to the Builder's net delivery. Fix lines add up; to
correct one, print it again with the same patch and note, and the later line replaces it.

When it tracks goals, report each goal's progress across the spec beside the delivery lines: delivered item points
over item points for each goal, with adjustment points in the overall weighting. The review
carries each unmet patch into the backlog as an item with its tags, so undelivered work stays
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
- Write the build's Builder log path in its `**Builder log.**` section (for example
  `logs/<ID>.build.log`, or the resolved `build_logs` path for a redo suffix when relevant);
  the Builder creates the log directory's `.gitignore` on its first write.

For each approved live step that writes outside the checkout, write one
`ALLOW: write <absolute path>` line in its build record (home expansion is supported).
Keep these lines outside code fences. Plan approval approves those paths. Dispatch uses
them when the selected Builder declares `permissions = "codex"`; omit unneeded paths.
For approved network access, add `ALLOW: network` in the same build record. It permits all
hosts; Codex 0.169 does not enforce per-domain rules under `codex sandbox`. Without the line,
the dispatched Codex profile denies network. Other `ALLOW:` verbs are configuration errors.
Plan a live step that creates a git worktree, such as `onespec redo`, for the Planner before or after
dispatch, never for a Builder with `permissions = "codex"`: Codex keeps `.git` read-only inside writable
paths, so that Builder cannot write the new worktree's `.git`.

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
  patches, and print the lines with the plan at the checkpoint; the latest set before the
  build's start line or first patch is the promise. Flag points the Planner proposed until the
  author approves them.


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
facts about external systems. Do not put the Builder's identity into this line.

## Step 4: Author checkpoint

Make proposed changes to the change spec: append the new build record after the existing ones, with `Status: planned, awaiting author checkpoint`; the backlog stays last. Commit the new record as `<TAG><n>: Plan <title>` when it is written. When the author approves the plan, set `Status: planned, approved <date>`, then, when the project declares checkpoint commands, start one terminal tab for the author that runs the previous build's review and then the new build's authorize, so the author answers everything in one sitting. A failed review answer ends the sitting: rework the plan before asking for authorization. For other projects, read the change spec's author answers at this checkpoint, resolve unclear
intent with the author and preserve their conditions. Do not write a separate log or watch the author.
Keep the plan reviewable in the change spec and chat. After approval, start the named Builder through
OneBuild or let the author invoke it directly; follow the terminal hand-off when delegated.

Present in one message: 
- the previous-build review (acceptance result, any uncommitted fix diff with its verification and a proposed commit message, reflection)
- the previous build's open completion items and the new plan's grants, together
- the summary of the next-build plan (improvement, acceptance check, patch list). The plan is committed; its approval and the author's answers are committed by the agent running `onebuild` before dispatch or execution.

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
