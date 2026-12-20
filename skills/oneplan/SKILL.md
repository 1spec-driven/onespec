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

One planning turn reviews the previous build, plans the next build when work remains, and ends at
the author checkpoint in Step 4. Execution (`onebuild`) runs between checkpoints, possibly by a different
agent. Keep the build record and approved plan self-contained in the change spec.

Load the guidance that applies to the current turn.

- Read [OneSpec settings](settings.md) when resolving an invocation override, settings in
  project instructions or system configuration, or a `/oneplan review` request. Otherwise use
  `review: on-demand` and `builder: self`.
- Follow [Terminal hand-off](terminal-hand-off.md) when watching a delegated Builder or
  resuming an existing watch. Start with this guidance when resuming a watch.
- Read [Relaunching a Builder](relaunch.md) when the Builder stopped with unfinished work.
- Read [Checkpoint commands](checkpoint-commands.md) when the project's agent instructions declare
  role-specific checkpoint commands.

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
`Status: planned, approved <date>` and commits the build record and the author's answers together before
dispatch or the first patch. The commit subject is `<TAG><n>: <build title>`, copied from the build heading, and
the body summarizes the improvement and lists the patches, so the history says what was approved.
When that approval is already committed, preserve it without an empty commit. Preserve an already-approved build's grants and answer conditions.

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
  re-run only otherwise. Use the build's accept command when the project declares checkpoint commands. It asks nothing; the review questions wait for Step 4. Acceptance inherits the live/external rule: green suite alone does not pass a live claim — observe the real effect; missing or denied proof is a block, not a pass. Fix issues and re-verify until it passes, keeping all fixes **uncommitted**.
- Update the previous build's status before planning or presenting the checkpoint. When all patches are
  committed and acceptance passed with every completion item resolved, set
  `Status: implemented <date> (commits <TAG><n>.*)`. When only author verification remains, set
  `Status: executed, pending author verification`. Replace `planned, approved` when the patches have
  been committed. Keep any failed or unobserved acceptance clause open in the review.
- For patches that claimed a live/external effect, confirm the record shows that effect was observed (not only a green suite or synthetic stand-in). A blocked live step that was marked done or skipped is drift.
- For a live step added during review, apply Step 2's outside-repository assumption check
  and record what proved it before requesting authorization.
- Reflect: if the build seriously drifted from its plan, propose a process change.
- If inspect lists a terminal or reports a missing log, follow the
  [terminal cleanup guidance](terminal-hand-off.md).
  If inspect lists no terminal, say so without guessing.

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

Append the proposed build record after the existing builds and before the backlog. Follow Plan approval and keep the proposal uncommitted at the checkpoint. For a project with checkpoint commands, run the author sitting as described in [Checkpoint commands](checkpoint-commands.md). For other projects, read the change spec's author answers at this checkpoint, resolve unclear
intent with the author and preserve their conditions. Do not write a separate log or watch the author.
Keep the plan reviewable in the change spec and chat. After approval, start the named Builder through
OneBuild or let the author invoke it directly; follow [Terminal hand-off](terminal-hand-off.md) when delegated.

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
