# OneSpec user guide

OneSpec is a lightweight spec-driven development toolkit for a developer
working with coding agents. Plain-prose specs state what the product should
do, and OneSpec keeps them current as the product changes:

- **Specs that stay true.** Each change is written up while it is built, and
  its lasting rules are folded back into the product's specs when it is
  implemented.
- **Light by design.** One prose file per change; a bug fix is a single
  patch.
- **One step at a time.** Only the next increment is planned in detail, and
  each plan starts from a review of the one before.
- **Not done until proven.** Every build records the evidence that it
  delivered what it set out to.

OneSpec ships as seven agent skills: instructions your coding agent loads when
you invoke one. They run in Claude Code and Codex, and in any host that reads
a standard skills directory. Your specs are ordinary Markdown files in your
repository.

## Install

```sh
npx skills add 1spec-driven/onespec
```

In Claude Code you can instead add the repository as a plugin marketplace:

```
/plugin marketplace add 1spec-driven/onespec
/plugin install onespec@onespec
```

Either route installs the same seven skills. Update and remove them with the
tool you installed them with. Invoke a skill by name; in Claude Code that is
`/oneplan` and so on.

## Work at different levels

OneSpec gives each level of work its own path, from a small fix to a feature or milestone:

| Work | Path |
|---|---|
| A bug, a failing test, a red CI job, a small change | `onepatch`: one verified patch |
| A planned change | a change spec and the build loop: `oneplan`, `onebuild` |
| Product milestone | durable specs, coverage review, folding: `onespec`, `onereview`, `onewrap` |


<picture>
  <source media="(prefers-color-scheme: dark)" srcset="levels-dark.svg">
  <img src="levels.svg" alt="OneSpec skills at three levels: onespec maps the product's specs once; onepatch handles a standalone update and repeats for the next report; oneplan hands an approved plan to onebuild, which repeats for each patch and returns to oneplan for the next build; oneplan sends a coverage check to onereview and a finished backlog to onewrap.">
</picture>

Start with **onepatch**. It works in any repository, with no spec. 
As more changes accumulate, you may want to combine them into a change spec and start the **oneplan - onebuild** loop. Durable specs are what the
loop grows into.


## Fix or change something now: `onepatch`

Run `onepatch` with a description of the problem, a failing test, or a failed
GitHub Actions job.

1. **Diagnose.** It reproduces the problem where it can and presents the root
   cause (or, for a change, the design), the evidence for it, what it does
   and does not affect, and the remedy.
2. **Confirm.** When the remedy is small and obvious it goes ahead. Otherwise
   it asks you first, offering the full cycle, a quick fix, or another
   direction.
3. **Fix.** It writes a test that fails, makes it pass, and runs the whole
   suite. For a defect it then names the spec or process change that would
   have caught it. A quick fix skips the new test and that last step.
4. **Deliver.** A failed CI job is delivered as a pull request, driven until
   every blocking check is green. Anything else stays uncommitted in your
   working tree with a proposed commit message. You can choose the other
   delivery either way.

## Build a planned change

### The change spec

A **change spec** describes one change while it is built. It is a single
Markdown file in `docs/todo/`, in this order:

1. **Goal and design**: what the change is and how it works.
2. **Facts**: what was verified, with dates.
3. **Builds**: one record per build, oldest first.
4. **Backlog**: one-line items, unordered, always last.

Write the goal, the design and a backlog of one-liners. That is all the
change spec needs before the first planning turn.

### Builds and patches

A **build** delivers one improvement you can inspect. It consists of
**patches**: a patch is one coherent, verified change, and inside a build it
lands as exactly one commit.

Builds are numbered when they are planned, never earlier, under a short tag
for the change spec. The first build of a spec tagged `LC` is `LC1`; its
patches are `LC1.1`, `LC1.2` and so on, and each commit subject starts with
that name, so the plan and the history read the same. Backlog items carry no
numbers.

Every build record starts with its status:

- `Status: planned, awaiting author checkpoint`
- `Status: planned, approved <date>`
- `Status: executed, pending author verification`
- `Status: implemented <date> (commits LC1.*)`

### The loop

1. **Plan**: run `oneplan`. It reviews the previous build against its record
   and reruns its acceptance check, then plans the next build from the
   backlog: the improvement, how it will be verified, and its patches. It
   writes the scriptable part of that check into your tests before anything
   is built, and stops for you.
2. **Approve**: read the plan; ask for changes, or approve it.
3. **Build**: run `onebuild`. For each patch it implements the change,
   checks that the whole suite is green and, where a test can show the
   change, that the patch's test failed before and passes after. It checks
   that every changed line serves the patch's stated purpose, then commits.
   When the last patch is in, it runs the acceptance check once over the
   final tree and records the result in the change spec.
4. **Repeat** until the backlog holds nothing you want to build.

### Answer and follow progress in the status log

For projects without declared authorize or review checkpoint commands, `oneplan` writes the
build's authorizations, your actions, execution and acceptance steps to `docs/todo/status.log.yaml`.
Each item is one sentence owned by `author` or `agent`. Detailed plans stay in the change spec.
Your pending, blocked and in-progress items sit at the bottom in their original order; each says
what to do and where, and what accepting or declining it means.

Run `/oneact edit` to open the log. Change only the status and optional note of author items,
then save; leave the action sentence and time alone. Empty status means pending. Set an
authorization to `done` to approve its stated action, scope and attempt cap; a note may narrow
that grant. You may also use `approved` on an author item whose sentence starts with `approve `;
it means the same as `done` and stays as you wrote it. Mark your own operation `done` after it
succeeds, or use `declined` to refuse it. The other statuses are `in progress` and `blocked`.
Keep YAML flat: no comments or nested fields.

To approve a plan and start it, answer its "approve build … plan … and start it" item with
`done` or `approved`. It names the change spec and executor; a clear note can choose another
executor. An unclear note stops the action for clarification, and `declined` returns the plan
for revision. A watching planner starts the build from your saved answer. Without a watch,
run `/oneact` in that planner's session or invoke `/onebuild`. Running `/onebuild` on a plan
awaiting approval records `done` with the note "approved by running /onebuild" before starting.
It preserves grants and note conditions on a build already approved.

The agent checks an answer's effect where it can, such as checking the installed version,
and records a failed check as `blocked` with what it observed. What only you can see remains
your verification. At a mid-build block, the executor adds your action, reports it in chat,
and waits in bounded chunks; after your answer and a successful check, it continues itself.
You do not need to relay the answer between agents.

A planner handing work off watches when its host can resume it after a background wait. It
reports log changes in chat and can also watch the executor's terminal when configured. If
the host cannot watch, it says so; run `/oneact` to check and act on answers now. There are no
desktop notifications. A stale editor save that loses an agent item is detected and repaired,
with a report in chat. A changed sentence is reported as an unfamiliar item, not treated as
approval of the old sentence. Opening `/oneact edit` while a watch runs leaves its unread
changes intact. Saving during a poll makes the watch retry within its deadline; read, add and
set still report conflicts for retry. A read with nothing to save leaves the log unchanged.
Commit log changes with the next patch or build record.

Reader copies and the agent-written record stay in `docs/todo/.status-log/`. The helper
creates its own `.gitignore`, so these files stay out of commits and normal log updates work
in Codex's sandbox without permission to write under `.git`. Old copies migrate on first use;
retiring a reader with `forget` removes both its old and new copies.

To choose your editor, add this to the system TOML config described under Review settings:

```toml
[settings]
editor = "code {path}"
```

`{path}` must appear once as a separate argument. Otherwise `/oneact edit` uses the platform's
text opener: `open -t` on macOS, `xdg-open` on Linux or Windows `start`. An invalid template or
failed editor launch is reported; correct the command or file association and try again.
If a missing log was created before launch failed, the empty file may remain.

Projects already declaring authorize or review commands continue using those commands until
they explicitly migrate. The accept command continues collecting evidence without questions.

### Evidence

A build's **acceptance check** says how you can tell its improvement is
real, and its record keeps the evidence once it runs: what was run, on which
tree, with what result.

A passing suite is not enough for a claim about the outside world. If a
build says a package is published or a provider now calls your service, the
check observes that it happened; a stand-in that only exercises your own
code does not count. When the real effect cannot be observed, the build
stops and reports it rather than marking it done.

Some checks only you can make: a write to your own account, a payment, a
look at a device. The plan lists them as **author actions**, and the build
stays `executed, pending author verification` until you report them.

## Grow into durable specs

A **durable spec** describes the product as currently intended. It is
maintained as the product evolves, and it is the source of truth for
intent: code that disagrees with it is a defect, fixed like any other bug.
When the intent itself changes, the durable spec changes, through a change
spec.

### Writing specs

A spec is Markdown prose. Each heading starts a **chunk**: the heading names
it, and the text below it, down to the next heading of the same or higher
level, is its content. There are no requirement IDs; the heading is the
name, so choose it with care.

A spec that refines another names it in front matter, by a path relative to
the spec file (a path from the repository root also works):

```yaml
---
refines: ../spec.md
---
```

These `refines:` links form the spec graph. A short root spec states the
product's goals; larger products refine it into subsystems and behaviors.

Code and tests name the chunk they implement or verify with a `(spec)`
reference in a comment or docstring:

```python
def test_expired_reset_link_is_rejected():
    """(spec) Reset token rules"""
```

When two specs share a heading, add the parent heading:
`(spec) Authentication / Reset token rules`.

### Coverage

Run `onespec` once to map the specs a project already has, and `onereview`
after changes. Neither changes any files. Both report each chunk as:

- **Covered**: implementation and tests both found;
- **Partially covered**: one of the two found;
- **Not covered**: neither found;
- **Not applicable**: a principle or umbrella section that maps to no code.

Partially covered and not covered chunks are both gaps.

Both skills also work the other way, reporting behavior in the code that no
spec describes, and they suggest the `(spec)` references to add.

### Folding a change back

When a change is done, run `onewrap` on its change spec. It reviews
everything the change touched and stops on any gap until you fix it or
accept it by name. It then shows the fold into the parent spec as a diff:
the lasting behavioral rules go in, while implementation detail and build
records stay behind. Once you confirm, it applies the fold and retires the
change spec, keeping its record readable in the project's history.

## The skills

| Skill | When | What it does |
|---|---|---|
| `onepatch` | any time | Takes one unplanned fix or change from report to delivery. |
| `oneplan` | each build | Reviews the previous build and plans the next one, then stops for your approval. |
| `onebuild` | each build | Carries out an approved plan, one verified commit per patch, and records the evidence. |
| `oneact` | when needed | Acts on status-log answers now; `oneact edit` opens the log for you. |
| `onespec` | once per project | Maps existing specs and their coverage. Changes no files. |
| `onereview` | after changes | Checks spec coverage of what changed. Changes no files. |
| `onewrap` | end of a change | Folds a finished change spec into its parent and retires it. |

## Example

A change spec at its first planning turn:

```markdown
---
refines: ../spec.md
---

# Library card renewal

## Goal

Members renew an expiring card online instead of at the desk.

## Facts

Verified 2026-10-01: the card service accepts `PATCH /cards/{id}` with an
`expires` field.

## Builds

### LC1 — A member renews their own card

Status: planned, awaiting author checkpoint

**Material improvement.** ...

**Acceptance check.** ...

**Patches.**

- [ ] **LC1.1** — ...
- [ ] **LC1.2** — ...

## Backlog

- Email a reminder two weeks before a card expires.
- Staff renew a card on a member's behalf.
```

## Glossary

- **Durable spec**: a spec that describes the product as currently intended
  and is maintained as it evolves.
- **Change spec**: a spec for one change while it is built; retired when its
  lasting content is folded into the durable specs.
- **Build**: one inspectable improvement, planned and approved before it
  runs.
- **Patch**: one coherent, verified change; inside a build, exactly one
  commit.
- **Acceptance check**: how a build's improvement is verified.
- **Evidence**: the recorded result of running the acceptance check.
- **Defect**: code or tests that disagree with the spec they reference.


## Review settings and metrics

OnePlan prepares `onespec-score` for the previous build and `onespec-plan` complexity for the new
plan, then prints them once in the checkpoint message only, inside a single `logfmt` fence.
Findings use `onespec-finding`; observed review-answer counts use `onespec-checkpoint`.
Their typed keys are shared by OnePlan and Onereview. Quote values with spaces, equals signs
or quotes; only quote and backslash escapes are supported. Placeholder examples never join
telemetry. Malformed reports stay archived raw with a warning; 0.5.0 fences remain readable.
The latest plan before a build start line or first patch commit wins; differing plans after
that boundary make complexity unknown. Reports stay in the session rather than the change spec. Set `review: always`,
`review: on-demand` (the default), or `review: never` under `## OneSpec settings` in the project's
agent instructions. `/oneplan review` requests the maintainability checklist once. It reports
findings separately from acceptance fixes so scoring does not widen the build's scope.

Invocation settings override project instructions, then the system TOML config, then defaults.
The config is `$ONESPEC_CONFIG`, or `onespec/config.toml` in the platform user-config directory:
macOS `~/Library/Application Support`, Linux `$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`.
A missing default config uses the defaults. `executor` defaults to `self`; executor dispatch is
part of `onebuild`. Reviewers report the observed host model and shared OneSpec version, or
`unknown` when those cannot be observed.

Onereview also applies the core and project maintainability checks. Findings name a check,
severity and source location. It stays read-only. Standalone build reviews can emit a score;
when OnePlan calls it, findings feed the planner's single combined assessment. A maintainability
assessment does not certify acceptance that the review did not run.

## Executor dispatch

OneBuild prints `OneSpec build: <ID>` at startup. Use `executor: self` to execute here (the
default), or an executor name to open a terminal through the configured launcher. The launched
task receives the installed OneBuild path, change spec and build ID, with `executor: self`
so it executes rather than dispatching again. The dispatching invocation reports the terminal
name and starts a bounded background watch when supported. It says when it cannot watch;
the next OnePlan reviews the result.

For example, add this to the system TOML config:

```toml
[executors.muse]
command = "muse"

[launcher]
command = "/absolute/path/to/onespec launch hc --name {name} --cwd {cwd} {executor_command} {task}"
```

Each placeholder must be a separate argument and appear exactly once. Commands are split
into arguments without a shell; the task remains one literal argument. Quote paths with
spaces and use a wrapper script for shell expressions. The bundled `dispatch.py` helper
requires Python 3.13 but does not require the OneSpec tool to be installed. An unknown
executor, invalid config or missing launcher reports an error before starting anything.
If the launcher fails or times out, inspect its output and reported terminal name before
retrying: it may have started a terminal before failing.

To watch terminal completion as well as log changes, configure optional `[launcher] wait` as a
command template with `{name}` once as a separate argument. Use a wait-only command or wrapper:
exit zero when that terminal stops, and nonzero on failure. Without it the planner watches only
the log and says that terminal termination is not watched. Each wait is bounded; a timeout
causes another check, never an assumed answer. Failed waits are reported.

The `onespec launch hc` wrapper adds `--no-daemon` to Codex when absent and answers known
Muse, Codex, Grok and Cursor trust dialogs once in the checkout you dispatched. It confirms
delivery when the task's first 64 whitespace-normalized characters are visible or hc reports
`working`. The startup deadline is 20 seconds, within OneBuild's launcher deadline. It waits
on hc output/status events and never resends the task. Unknown blocking screens and startup
failures name the terminal and leave it available for inspection with `hc read <name>`.



## Local telemetry setup

Run `onespec tele setup` to validate the system config and each executor program on PATH,
then configure Claude Code's quota status line. Settings use `$CLAUDE_CONFIG_DIR/settings.json`
or `~/.claude/settings.json`. Setup preserves other keys and an existing telemetry command;
it refuses a different status line or invalid settings before changing them. The command uses
an absolute OneSpec executable path. On macOS, setup then registers daily collection and the
30-minute quota job. If registration fails, the status line remains configured; correct the
reported error and retry setup. `onespec tele remove` removes only the telemetry status line
and, on macOS, both jobs. Archives remain in the platform log directory.
