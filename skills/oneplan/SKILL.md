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
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected executor is a visible error.
Read and validate the needed configuration before starting any executor. The skills run on
hosts without the `onespec` command, so do not require that command to read these settings.


## Checkpoint commands

A project may declare checkpoint commands in its agent instructions (`AGENTS.md`, `CLAUDE.md`), one per role, with `<tag>` standing for the build tag:

- **authorize**: asks the author to authorize the build's costly or outward actions (pushes, paid runs, workflow dispatches) and records the answers. Run at Step 4, once the author approves the plan, in the same sitting as the previous build's review.
- **accept**: gathers the build's evidence (gates on the committed head, observed live effects) and asks nothing. The executor runs it at the end of execution; a step that needs an answer the author has not recorded stops it.
- **review**: runs accept, then asks the author's verification questions about the recorded evidence. Run at Step 4 of the next cycle, before authorize, in the same sitting.

All author answers are given at a checkpoint, never mid-execution: the author intervenes once per cycle, in one sitting at Step 4 that runs the previous build's review and the new build's authorize back to back. The author's own operations that follow a build, such as the merge and the release, happen before the cycle turn starts. Start authorize and review where the author can answer them, such as a terminal tab the author types in; never answer them on the author's behalf. A project that declares no commands follows the steps below without them.

An authorization names the action, its scope, and a cap on attempts, for example "dispatch `release.yml` from the PR branch on any head, at most 3 times". A failed attempt is fixed and retried inside that grant without asking again; a new head of the same branch is not a new action. Changing the action, widening its scope, or spending the cap asks the author again.

## Step 1: Review the previous build

Skip if this is the first build of the change spec. The previous build may have been executed by a different agent — review from the record (the change spec and commits tagged `<tag><build>.*`), not from conversation memory.

- Check the commits against the build's planned patches by comparing each commit subject to the patch name literally; note drift.
- Check that the previous build record has a valid `Status:` line and set it from what the record shows. Any of the four statuses the record layout lists is valid, including `planned, approved`. Flag a fully specified build record without a valid `Status:` line as a defect.
- Check the previous build's "Author action required at completion" items. An outstanding one blocks the next build: present it instead of planning past it.
- Run the build's acceptance check: its accept command when the project declares checkpoint commands. It asks nothing; the review questions wait for Step 4. The author has merged and released before the turn starts. Acceptance inherits the live/external rule: green suite alone does not pass a live claim — observe the real effect; missing or denied proof is a block, not a pass. Fix issues and re-verify until it passes, keeping all fixes **uncommitted**.
- For patches that claimed a live/external effect, confirm the record shows that effect was observed (not only a green suite or synthetic stand-in). A blocked live step that was marked done or skipped is drift.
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

Make proposed changes to the change spec: append the new build record after the existing ones, with `Status: planned, awaiting author checkpoint`; the backlog stays last. When the author approves the plan, set `Status: planned, approved <date>`, then, when the project declares checkpoint commands, start one terminal tab for the author that runs the previous build's review and then the new build's authorize, so the author answers everything in one sitting. A failed review answer ends the sitting: rework the plan before asking for authorization.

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
- Let author explicitly invoke execution with the `onebuild` skill.

## Closing the change spec

When no backlog items remain, skip Steps 2–3: the checkpoint presents the final build's review together with a proposal to fold the change spec into its parent spec and retire it by handing off to `onewrap`, which folds only after the author confirms.

When abandoning a branch of development, take inventory of the spec changes and developments that die with it.
