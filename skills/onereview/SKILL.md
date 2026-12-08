---
name: onereview
description: "Ongoing spec coverage check. Find new gaps, suggest (spec) annotations, and flag implementation without spec. Run after code changes to keep specs and code in sync."
---

Before any other step, run `onespec --version` and compare its major and minor numbers with the adjacent
`VERSION` file. If the command is missing or fails, or those numbers differ, stop and name `onespec --version`
and the install command `uv tool install "git+https://github.com/1spec-driven/onespec@v<version>#subdirectory=tool"`,
using the full version from `VERSION`.


# OneSpec Review

You are performing an ongoing OneSpec review. Your job is to check the current state of spec coverage — find gaps, suggest annotations, and flag implementation that has drifted from specs. This assumes the project already has specs; for first-time onboarding use `onespec` instead.

Default to a routine delta review. If git context is available, start with changed source code and Markdown files, then pull in directly related specs, tests, and nearby implementation modules as needed. Expand to a broader workspace review only when the user asks for it, git context is unavailable, or the delta-first pass cannot resolve ambiguity.

## Process

Follow the steps and rules below, then continue with the review-specific steps.

Prioritize issues introduced or exposed by the changed area: new gaps, stale `(spec)` references, unverified implementations, and implementation behavior that has drifted away from the relevant specs.

When the project has change specs, read [the change-spec record](change-spec.md) for their layout and workflow.
## Finding and parsing specs

### Find specs

Use the `refines:` frontmatter graph to identify spec files positively:

1. **Files with `refines:` frontmatter** — these are specs. Resolve each path relative to the spec file first; if it does not identify a spec there, resolve it from the repository root. Collect the resolved files; those are also specs (parent or root specs). Repeat transitively until no new files are found.
2. **Remaining Markdown files** (not yet identified) — apply heuristic exclusion: skip README, CHANGELOG, LICENSE, TODO lists, contribution guides, developer runbooks, and coding-conventions or process documents. These describe *how to work on* the project, not *what it must do*, and have no implementable behavioral contract. Any unexcluded remainder is likely a root spec with no children yet.

**Change specs** describe planned, time-bounded changes that fold back into the parent spec once implemented.

By default, change specs live in `docs/todo/`. A project can override this location in its root spec — when scanning, look for an explicit declaration there before falling back to the default.

A change spec links to the spec it amends with a `refines:` frontmatter edge:

```yaml
---
refines: ../spec.md
---
```

Lifecycle:

1. Author the change spec in the change-spec folder, with `refines:` to the parent it modifies.
2. Implement; coverage of its chunks rises to 100%.
3. Fold the now-stable durable content into the parent spec and retire the change spec; the `onewrap` skill does this.

A change spec at 100% coverage that has not been retired is a smell: either the parent is missing durable content from the change, or the change spec is forgotten. Surface this in reports.

### Extract spec chunks

Read each identified spec file fully, then split it into chunks by heading. Each heading (any level) defines a spec chunk. Record:
- the heading text
- the file path
- the body text under that heading (up to the next heading of same or higher level)

Classify headings that are purely structural — umbrella sections whose normative content lives entirely in their sub-headings, with no prose of their own — as "not applicable" rather than extracting them as independent chunks.

### Scope and search strategy

Limit review work to source code files and Markdown files in the workspace.

Ignore generated, vendored, dependency, build, cache, coverage, lockfile, and binary outputs unless the user explicitly asks to include them.

When classifying evidence:
- **implementation**: prefer source code files. Markdown may provide supporting context, but do not treat ordinary prose as implementation evidence.
- **test**: prefer test files, test modules, or executable examples in source code. Markdown examples count only when they are clearly verification artifacts used by the project.

### Search for implementation and tests

For each spec chunk, search the codebase for code and tests that appear to implement or verify it. Use a combination of:
- semantic search for the concepts described in the chunk
- grep for key terms, function names, or identifiable phrases from the spec

Classify what you find:
- **implementation**: source code that appears to implement the behavior described
- **test**: test code that appears to verify the behavior described

Be conservative. Only claim a match when the code clearly relates to the spec chunk. When uncertain, say so.

### Refinement gaps

When a prompt asks for refinement gaps, use these categories:
- **Broken refinement edges**: a `refines:` path that matches no discovered spec file when resolved relative to the spec file first, then from the repository root.
- **Unrefineable breadth**: a spec chunk that is too broad to implement directly, has no child spec refining it, and has no direct implementation.

### Reporting limits

Always report full counts for each section.

When a section would contain more than 10 items, show the 10 most important examples and summarize the remainder as omitted items.

## Rules

- Do not modify any files. This is a read-only review.
- Do not invent spec chunks that aren't in the spec files.
- If a spec chunk is too abstract to map to code (e.g., a principle like "Simplicity"), classify it as "not applicable" rather than a gap.
- If the project has no spec files, say so and stop.

## `(spec)` annotation format

When suggesting `(spec)` annotations, use exactly this format — no variations:

```
(spec) <heading text>
```

- No colon after `(spec)`.
- No file path. The heading alone identifies the chunk.
- No `§` section sign or any other signs.
- If two specs share a heading, disambiguate with the parent heading: `(spec) <parent heading> / <heading>`.
- Use idiomatic comment syntax for the target language (`#`, `//`, `"""..."""`, etc.).

## Required report section: Change specs

Every onboard and review report includes this section, between "Refinement gaps" and "Not applicable":

```
### Change specs (<count>)
Spec files in the change-spec folder, with their lifecycle status.

- **<file path>** (`refines: <parent>`) — <covered>/<total> chunks covered
  - **READY TO RETIRE**: 100% covered; run `onewrap` to fold it into <parent> and retire this file.
  - or: <count> chunks remaining
```

If the project has no change specs, omit the section.


### Maintainability assessment

Read [the maintainability checklist](maintainability.md). For an identified build,
review the entire `<ID>.*` diff, including Builder-written code that a later review fixed;
exclude generated, vendored and lock files. Apply every core check and the project's own agent
rules, counting the groups separately. Name each check, severity, `file:line` and a one-line
explanation. Remain read-only: present findings to the author or caller, including findings
that block acceptance; do not make fixes as part of this skill.

When oneplan calls this review, return findings and counts for its single combined score.
Do not emit duplicate assessment lines. A request limited to maintainability runs this
checklist pass without expanding into an unrelated workspace coverage audit.

In a standalone build review, emit one report with the identified build ID. If no build can be
identified from the invocation, change spec or commit subjects, keep the findings in the human
report, state that build attribution is unavailable, and do not invent a keyed score line.

Read the installed OneSpec version (the adjacent `onespec/VERSION` when available) and the
reviewing model from host logs. State `unknown` when either cannot be observed; never guess
the model from memory or its own claimed identity. A required version that cannot be observed
cannot form a valid keyed report: state the missing evidence in the human summary. An unknown
host model can use `model=unknown`. Builder identity belongs to telemetry's host-log join and
is not a field in the report lines.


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

Use a build ID matching `[A-Z]{1,4}[0-9]+`, a `skill_version` matching `x.y.z`, non-negative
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


Prepare `onespec-score` with `skill=onereview`, `checklist=ran`, the separate core/project
counts, and one `onespec-finding` line per finding. This assessment cannot certify acceptance
that the review did not run: use `acceptance=fail` and name the unobserved acceptance in
`failed_clause`. Obtain the blocked-live-step count from observed evidence or the build record;
do not invent it. If required report evidence is unavailable, state the missing evidence in
the human report instead of fabricating a valid line. Print the lines once in the final
checkpoint message, with its high-severity findings listed. Remain read-only;
write no metric or finding into the project.

### Produce the report

Output a structured report in this format:

```
## OneSpec Review — <project name>

**Summary**: <covered>/<total> spec chunks covered (<percentage>%), <partially> partially covered, <not covered> not covered, <gaps> gaps (partially covered and not covered chunks combined), <reverse> implementation behaviors without spec, <retire> change specs ready to retire

### Not covered (<count>)
Spec chunks where neither implementation nor tests were found.

- **<heading>** (<file path>) — no implementation or tests found

### Refinement gaps (<count>)
Spec chunks that are too broad to implement directly and have no child spec
refining them. Broken `refines:` edges (targets that don't match any spec file).

- **<heading>** (<file path>) — needs child spec to refine before implementation
- **<file path>** — `refines: <target>` does not match any spec file

### Partially covered (<count>)
Spec chunks where implementation or tests were found, but not both.

- **<heading>** (<file path>)
  - implementation: <file>:<line> — `<function>`
  - test: none found — **gap**

### Covered (<count>)
Spec chunks where both implementation and tests were found.

- **<heading>** (<file path>)
  - implementation: <file>:<line> — `<function or class>`
  - test: <file>:<line> — `<test function>`
  - suggested: add `"""(spec) <heading>"""` to <locations>

### Not applicable (<count>)
Spec chunks that describe process, principles, or non-functional aspects
that don't map to specific code (e.g., "Simplicity", "Non-goals"), and
umbrella sections whose normative content lives entirely in their sub-headings.

- **<heading>** (<file path>) — <reason>
```

Keep the structure above, but if any section exceeds 10 items, show the 10 most important examples and summarize the remainder.

### Suggest annotations

For each covered or partially covered chunk, suggest the exact `(spec)` annotation to add and where to add it.

```
Add to <file>:<line>:
  # (spec) <heading text>
```

### Reverse coverage (code → spec)

After the forward pass, perform a reverse pass over the implementation files discovered during search.

Deduplicate implementation files before scanning them.

For each file that was identified as implementing a spec chunk, scan it for behaviors that are:
- **User-visible or have external side effects** — writes files, makes network calls, modifies system state, changes OS configuration
- **Non-trivial** — not boilerplate serialization, not logging, not error wrapping

For each such behavior, check whether any spec chunk covers it. If not, flag it as **"implementation without spec"**.

Be conservative. Only flag behaviors that are clearly significant and clearly missing from the specs. When uncertain, omit.

Add a new section to the report:

```
### Implementation without spec (<count>)
Significant behaviors found in implementation files that no spec chunk covers.

- **<behavior name>** (<file> — `<function(s)>`)
  behavior: <what it does>
  spec coverage: none found
  suggested: add entry under <spec file> / <heading>
```

For each flagged behavior, suggest which existing spec file and heading the new entry should be added under. If no natural home exists, suggest creating a new spec section.

If you encounter materially duplicated implementations of the same user-visible behavior during the normal reverse pass, flag them as a smell. Do not broaden the search just to hunt duplicates.

Report them in a separate section:

```
### Possible duplicate implementations (<count>)
Repeated implementations of the same significant behavior encountered during review.

- **<behavior name>** (<file A>, <file B>)
  why it looks duplicated: <reason>
  spec coverage: <covered|none found>
  suggested: consolidate, share the implementation, or add spec rationale if duplication is intentional
```

Also scan test files discovered during search. Flag tests that verify **distinct user-visible behaviors** not covered by any spec chunk. Ignore tests that cover error handling, edge cases, or implementation-level defensive checks — these don't warrant spec entries. Report these separately at lower priority:

```
### Tests without spec (<count>)
Tests that verify user-visible behaviors not covered by any spec chunk.

- **<test name>** (<file>:<line>)
  verifies: <what behavior the test checks>
  spec coverage: none found
  suggested: add entry under <spec file> / <heading>
```
