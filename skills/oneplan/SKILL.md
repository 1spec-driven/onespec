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


# OnePlan

Run one planning turn on a change spec:

1. Review the previous build and record its assessment.
2. Plan the next build.
3. Break it into atomic patches.
4. Present the review and the plan together at the author checkpoint, and stop.

`onebuild` executes the plan between checkpoints, possibly with a different agent, so keep the build record
self-contained in the change spec. When no backlog items remain, go from Step 1 to
[Closing the change spec](#closing-the-change-spec). Other OneSpec skills help but are not required.

Load guidance when the turn calls for it:

- [OneSpec settings](settings.md) for an invocation override, settings in project instructions or
  system configuration, or a `/oneplan review` request. Otherwise use `review: on-demand` and `builder: self`.
- [Terminal hand-off](terminal-hand-off.md) when watching a delegated Builder. When resuming a watch,
  start there.
- [Relaunching a Builder](relaunch.md) when the Builder stopped with unfinished work.
- [Checkpoint commands](checkpoint-commands.md) when the project's agent instructions declare them. They replace
  author items as described there.

A **build** delivers one **material improvement over the current state**: a change in the product the user can
inspect or, rarely, an internal outcome expressed as a significant change in codebase metrics (all warnings
eliminated, a module removed). A one-sentence title summarizes it. Its name is `<TAG><n>`, where TAG is the
change spec's one to four capital letters.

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

Goal tracking applies only to a change spec whose goals carry points. A spec without them has
no goal tags, no delivery or fix lines, and no report of work tied to no goal.

At the start of a spec the author gives each goal points for its importance relative to the other
goals, generously, around 100 each, written `(G<n>=<points>)` after the goal ID. Each backlog item
adds points to the goal it serves, written `(G<n>+<points>)`; an item serving two goals carries
both in one tag, `(G1+3,G2+2)`. The author assigns item points; the Planner may propose them,
flagged as proposed. When a goal falls behind its intended balance, the author gives it dated
adjustment points with a reason; a goal's progress is its delivered item points over its item
points, and overall progress weights each goal's progress by its item points plus its adjustment
points, so adjustment points need no delivery of their own. Write them as a list line in the Goals section,
`(G2+10) 2026-12-26: <reason>`. An item or patch without a tag is
work tied to no goal. A backlog item an agent proposed is marked `(agent-proposed)`.

A patch is one coherent, verified change; inside a build it lands as exactly one commit named `<TAG><n>.<k>`, the same string as its commit subject. A plan breaks an item's points onto the patches that deliver them: each patch line carries its tag after its ID, `GT1.3 (G1+20,G2+30): <title>`, the tag stays in its commit subject, and the build's promise is the sum of its patch tags. Patch numbers restart at 1 for each build.

A finished change spec is a record of what was built, not a plan: plan from this layout, never from a finished spec. Retiring a change spec keeps its `Status:` lines.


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


## Author items

An author item asks the author for one action, answerable in one word; a second step is its own item. Only
the Planner writes items, in the change spec beside the build they concern. The line after the action is the
answer line, written `AUTHOR: ` with a trailing space:

- Only whitespace after the colon means open; any text means answered. Accept synonyms and misspellings, and
  ask when the intent is unclear.
- The Planner writes `AUTHOR:observed <evidence>` when it has observed an item's effect, such as an installed
  version, a tag or a file. Approvals and grants stay the author's.
- The author answers every item at the checkpoint between builds, so a plan contains no mid-build author actions.

`onespec gate <change-spec>` lists the open items with source lines and exits 1, or prints nothing and exits
0. Exit 2 names an unreadable file or unterminated code fence: that is an error, never proof that no items
remain. Fenced examples do not count.

## Step 1: Review the previous build

Run the gate on the change spec. On a gate error, report it and stop. Open items do not stop the turn: carry
them to the checkpoint.

Skip the rest of this step for the change spec's first build. A different agent may have executed the build, so
review from the record (the change spec and commits tagged `<TAG><n>.*`), not from conversation memory.

1. **Compare the commits with the plan.** Run `onespec inspect <spec> <ID> [--redo <n>]` and review missing
   patches, subject drift and extra commits. A fully specified build record without a valid `Status:` line is a
   defect. A blocked live step marked done or skipped is drift.
2. **Establish acceptance.** Reuse the recorded acceptance when every later commit `inspect` lists changes only
   files the acceptance command does not read: the build record, other change specs and docs, or a release's
   version. Inspect those diffs, and record the original head and tree, the commits and the files they change.
   Otherwise re-run acceptance. Check that the record shows the observed effect of each live clause, including
   those on patches. Before requesting a grant for a live step added during review, check its outside assumptions
   as in Step 2. Fix issues and re-verify until acceptance passes, keeping all fixes **uncommitted**.
3. **Check the "Author actions at completion" items.** An unanswered item is open, never passed.
4. **Set the build's status** before planning. When every patch is committed, acceptance passed and every
   completion item is resolved, set `Status: implemented <date> (commits <TAG><n>.*)`. When only author
   verification remains, set `Status: executed, pending author verification`. Once the patches are committed,
   `planned, approved` is no longer valid. Keep a failed or unobserved clause open in the review.
5. **Reflect.** If the build seriously drifted from its plan, propose a process change.
6. **Close its terminals** as described in the [terminal cleanup guidance](terminal-hand-off.md) when
   `inspect` lists any or reports a missing log. Otherwise say that it lists none.

### Record the assessment

Report lines compare Builder models across builds, so record them for every build. Prepare each line from
observed evidence, using `onespec report --help` for its labels and keys, and append it with
`onespec report '<line>'`, adding `--redo <n>` for a redo. Leave out what `onespec` derives itself, such as git
statistics and the Builder's identity. When evidence is missing, say so in the review instead of guessing. Keep
the lines out of the checkpoint message and the change spec.

**Run the maintainability checklist** when the `review` setting requires it or `/oneplan review` requested it.

- With `[review] command` in system config, run
  `onespec dispatch --review <spec> <ID> --skill-dir <absolute-skill-directory>` with this skill's directory. It
  gives the reviewer the build's diff and [the checklist](maintainability.md), and ends with a
  `review=<complete|incomplete|unknown> core=h/m/l project=h/m/l` line. Weigh its warnings. A nonzero exit or
  timeout stops the review with a visible error.
- Otherwise say that the planning model is reviewing, and load `onereview` for the build's maintainability when
  available. Include code the review then fixed.

Only a complete review counts as `checklist=ran`, with its core and project counts. For `incomplete` or
`unknown`, record `checklist=skipped` without counts, name what was left unchecked, and still present the
findings. Scoring does not widen the acceptance fixes: other findings go to the author.

**Append the lines** in this order:

1. `onespec-score`. Use `acceptance=pass` only when every live clause was observed. Otherwise use
   `acceptance=fail` and name the clause in `failed_clause`. Count the planned patches blocked by live steps, and
   use `planned_patches=unknown` when the plan is unavailable. Take `skill_version` from the `VERSION` beside this
   file; without it, record no score and say why. Take `model` from the host's logs, or use `model=unknown`;
   never guess it from memory or the model's own claim.
2. One `onespec-finding` per finding. A defect the plan caused has `check=planning`, which counts toward the
   planning impact and never the Builder's.
3. For a change spec that tracks goals, one `onespec-delivery` line per goal the build promised. Judge patch by
   patch on the real product and sum the points of the patches whose promised outcome works. Award nothing for a
   missing, placeholder or `unknown` result or a check that could not run, and give the reason in the note.
4. For a change spec that tracks goals, one `onespec-fix` line per defect the review fixes, charged to the build
   that introduced it. Add `patch=` when it came from one patch, and `cause=planning` when the plan caused it, which
   charges planning instead of the Builder. Fix lines add up; to correct one, append it again with the same patch
   and note.

For a change spec that tracks goals, also carry each unmet patch into the backlog with its tags, and report
every untagged backlog item and patch as work tied to no goal.

## Step 2: Plan the next build

- State the title and material improvement. Do not extend the build's scope without explicit approval.
- Assign the next sequential build number under the change spec's tag, e.g. `LC1`. The number stays with the build.
- Verify every assumption the plan makes about anything outside the repo before
  the checkpoint, and record what proved it. The test: if learning the true
  answer would change the plan, check it now. Unchecked, it surfaces
  mid-execution, when the plan is already committed.
- When Facts record changed outside state that an acceptance command reads (a deleted directory
  or a new sandbox), run that command once at planning and record the result.
- Declare an **acceptance check**: how the improvement is verified. It asserts exactly what the build changes,
  no stricter. For a live clause it observes the effect.
- Script every clause a script can reproduce, and put it where something already runs it: a gate or tier the
  harness composes, not a bespoke check beside it. Edit the harness during this turn, so the checkpoint presents
  it with the plan. The per-build delta carries only what no tier reaches; an empty delta is a good result, a
  duplicated one is not.
- Name the live clauses in the harness itself, so the Builder records them rather than discovers them.
- Place each check of an external contract on the patch that introduces it; acceptance does not repeat it on
  the same code.
- Plan a clause that observes this skill's own report lines as the next review's evidence, outside the build's
  acceptance.
- For each acceptance clause, ask who can execute it. A clause only the author can discharge (a write to a
  personal account, a production change, a physical observation, a paid call, a credential the agent does not
  hold) goes in the build's "Author actions at completion" section, not in the acceptance prose. Name each action,
  who does it, and the clause it discharges. Shape it for a human: one reviewable file beats many interactive
  prompts.
- Write each grant the build needs as an author item in the build record. Size its attempt cap from the action's
  cost (a paid or slow run gets a small one) and state it in the item.
- From the project, run `onespec log path <ID>` and write the returned path in the build record's
  `**Builder log.**` section.

## Step 3: Plan the patches

Break the build into ordered atomic patches. Re-plan until every patch is atomic and verifiable:

- A patch is coherent: it changes one invariant and does not combine multiple
  change streams. Exception: it may bundle several changes of the same nature
  when each is too small to call out independently.
- A patch definition carries its own verification, if any; acceptance does not restate it. Prefer durable tests or
  drills over one-time verification.
- One-off mutations of live state (such as a statement run by hand against production, or a DNS or provider
  change made outside code) are declared when planned, kept separate from the code change motivating them, and
  approved at the checkpoint. Migrations and maintenance routines are exempt: they are code the author reviews
  in the patch, replayed identically in every environment and exercised by the gate.
- Within a build, an executed patch freezes its number; unexecuted patches may be renumbered until the checkpoint
  approves the plan. After renumbering, check that every grant still names the right patches.
- When the change spec tracks goals, break each taken-up backlog item's tag down onto the patches that deliver
  it. Flag points the Planner proposed until the author approves them.

### Record complexity before execution

Append one `onespec-plan` line for the final plan before execution starts: a later estimate cannot be used to
compare builds. A redo keeps the original estimate. Use integer scores with these fixed anchors; external systems
mutated is a non-negative count. State uncertainty about external systems rather than inventing facts.

- Volume: 1 one patch in one module; 3 three to five patches in two or three modules; 5 about
  eight patches across several modules; 7 twelve or more patches or six or more modules;
  10 most of the codebase.
- Algorithmic: 1 wiring, plumbing or configuration; 3 straightforward parsing or mapping;
  5 non-trivial logic with several cases, merging, caching or a state machine; 7 concurrency,
  consistency, failure recovery or a non-obvious algorithm; 10 research-grade.
- Architectural: 1 within the existing structure; 3 a new function or class in an existing
  module; 5 a new component or interface; 7 changed contracts across modules or a migration;
  10 a re-architecture.

## Step 4: Author checkpoint

Append the proposed build record after the existing builds and before the backlog, with
`Status: planned, awaiting author checkpoint`. Leave it uncommitted, and revise it in place if the plan changes.

Present in one message, then stop:

- the previous build's review: acceptance result, any uncommitted fix diff with its verification and a proposed
  commit message, reflection, and high-severity findings when the checklist ran;
- the open author items and the new plan's grants, together;
- the next build's plan: improvement, acceptance check and patch list;
- when the spec tracks goals, the output of `onespec progress <change-spec>`, which counts the proposed build's
  tags as unearned, and a question naming each `(agent-proposed)` item the plan takes up.

When the author answers:

- Resolve unclear intent with the author.
- Append `onespec-checkpoint` for the previous build with the observed `failed_review_answers` count, never before
  observing the answers.
- Commit the fixes if the author asks, as `<TAG><n>: <description>` with the previous build's ID.
- After approval, start `onebuild` or let the author invoke it.

## Plan approval

The author approves the plan at the checkpoint or by invoking `/onebuild` on the named plan. At approval, the
Planner or the agent running OneBuild sets `Status: planned, approved <date>` and commits the build record and
the author's answers together before dispatch or the first patch. The commit subject is `<TAG><n>: <build title>`,
copied from the build heading, and the body summarizes the improvement and lists the patches, so the history
says what was approved. When that approval is already committed, preserve it without an empty commit.

## Closing the change spec

Present the final build's review with a proposal to fold the change spec into its parent spec and retire it by
handing off to `onewrap`, which folds only after the author confirms.

When abandoning a branch of development, take inventory of the spec changes and developments that die with it.
