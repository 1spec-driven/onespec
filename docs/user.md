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

OneSpec ships as six agent skills: instructions your coding agent loads when
you invoke one. They run in Claude Code and Codex, and in any host that reads
a standard skills directory. Your specs are ordinary Markdown files in your
repository.

## Install

Install the command and its matching skills with uv.

```sh
uv tool install --upgrade onespec
onespec skills install
```

To also get telemetry (`onespec tele`: usage, cost and comparisons across Builders), install the `telemetry` extra instead. [Local telemetry setup](#local-telemetry-setup) explains the rest.

```sh
uv tool install --upgrade 'onespec[telemetry]'
onespec skills install
```

To upgrade later, run the same two commands again. Without `--upgrade`, uv keeps the version you have.

You can also install the command from Git and use its packaged skills. The repository's `main` branch is always the latest release.

```sh
uv tool install "git+https://github.com/1spec-driven/onespec"
onespec skills install
```

In Claude Code you can get the skills from the repository's plugin marketplace instead of `onespec skills install`. The plugin holds only the skills, which stop unless the `onespec` command of a matching version is installed too:

```
/plugin marketplace add 1spec-driven/onespec
/plugin install onespec@onespec
```

The command copies all six skills to `~/.agents/skills` for Codex, Muse and
Grok. If your Claude configuration directory already exists, it links the
same skills there. Set `CLAUDE_CONFIG_DIR` for a custom Claude location.
The installer replaces matching OneSpec skills and reports any unrelated
file or directory blocking an install. To use the npm installer on the
packaged skills, run `onespec skills install --npx`. Invoke a skill by name,
such as `/oneplan` in Claude Code.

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

### Answer at the author checkpoint

The Planner writes your actions in the change spec you review, each followed by `AUTHOR:`.
Leave the answer empty while open; enter any text to answer, such as `done`, `skip` or a description
of what failed. Synonyms and misspellings are accepted; unclear intent prompts a question.
OnePlan reviews and plans with open items, then presents them with the new plan's grants in one sitting.
It stops on a gate error. Dispatch blocks on open items outside the build's own completion section, including
when building as `self`. Plans contain no mid-build actions. Each item asks one action answerable in one word.
The Planner can record `AUTHOR:observed <evidence>` for an effect it has observed; approvals and grants stay yours.
Approve a plan at the checkpoint or invoke `/onebuild`; its status becomes `planned, approved`.
The plan stays uncommitted until you approve it; the Planner or the agent running OneBuild then commits it with your
answers before dispatch or execution. Existing authorizations keep their scope, attempt limits and answer conditions.

The Builder commits patches and records verification, attempts and problems in its log outside the checkout. If
stuck it reports and stops. The Planner reads the log and the commits and relaunches on progress; if you must act it
adds an item at an unplanned checkpoint. The Planner owns plan and review, the Builder owns commits and its log, and
you own your answers.

Projects already declaring authorize or review commands keep using them unchanged until explicitly migrated.
The accept command continues collecting evidence without questions.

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

OneSpec records an assessment of every build so that you can compare Builder models: the plan's complexity before
execution, then one score, its findings and, for goals with points, what was delivered. OnePlan appends these lines
to the build's log with `onespec report` and presents the review in prose. `onespec tele compare` reads them.

The score includes maintainability findings only when the checklist ran. Set `review: always`,
`review: on-demand` (the default), or `review: never` under `## OneSpec settings` in the project's
agent instructions. Use `always` while comparing models. `/oneplan review` requests the checklist once. Its
findings stay separate from acceptance fixes, so scoring does not widen the build's scope.

Invocation settings override project instructions, then the system TOML config, then defaults.
The config is `$ONESPEC_CONFIG`, or `onespec/config.toml` in the platform user-config directory:
macOS `~/Library/Application Support`, Linux `$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`.
A missing default config uses the defaults. `builder` defaults to `self`; Builder dispatch is
part of `onebuild`.

OneReview applies the same checklist when you ask it for a build's maintainability. It stays read-only and reports
its findings to you without recording a score, so it does not affect the comparison.

## Builder dispatch

OneBuild prints `OneSpec build: <ID>` at startup. Use `builder: self` to execute here (the
default), or a Builder name to open a terminal through `onespec dispatch`. The launched
task receives the installed OneBuild path, change spec and build ID, with `builder: self`
so it executes rather than dispatching again. The dispatching invocation reports the terminal
name and starts a bounded background watch when supported. It says when it cannot watch;
the next OnePlan reviews the result.

The built-in Builders are `claude`, `codex`, `muse`, `grok` and `cursor`. Run `onespec builders`
to see which are installed. Claude, Codex, Grok and Muse run without approval prompts or an agent
sandbox. Run dispatched Builders on a machine that serves as the sandbox, such as a development VM.
Add a Builder table to the optional system config to
select an agent, model or effort for a named Builder.

```toml
[builders.codex-medium]
agent = "codex"
effort = "medium"
```

The default launcher uses `onespec` and `hc` from `PATH`:

| Key in `[launcher]` | Default template |
|---|---|
| `command` | `onespec launch hc --name {name} --cwd {cwd} {builder_command} {task}` |
| `wait` | `hc wait {name}` |
| `close` | `hc kill {name}` |
| `which` | `hc exec which {program}` |

Before using the default `command`, dispatch requires `hc ls` to succeed within ten seconds. If it fails, install
`hc`, configure `[launcher]`, or use `builder: self`. With no `hc` program and no `which` override, the program check
uses the current `PATH`.

Override launcher templates individually in `[launcher]`. In the `command` template, pass
`{name}`, `{cwd}`, `{builder_command}` and `{task}` once each as separate arguments. Commands
run without a shell and the task stays one literal argument. Quote paths with spaces. An
unknown Builder, invalid config or unavailable launcher reports an error before dispatch.
If the launcher fails or times out, inspect its output and reported terminal name before retrying.
It may have started a terminal before failing.

`onespec dispatch --wait <terminal> --seconds <n>` accepts 0–3600 seconds and uses `hc wait`
by default. A `launcher.wait` override takes `{name}` once as a separate argument. It exits zero
when the terminal stops and nonzero on failure. Background resumption must be available before
a watch starts. A timeout leaves the Builder running. When the Builder stops, the Planner reads
its log and commits, relaunches after progress, and raises a lack of progress with you. Operation
caps apply across relaunches.

The `onespec launch hc` wrapper adds `--no-daemon` to Codex when absent and answers known
Muse, Codex, Grok, Cursor and Claude Code trust dialogs once in the checkout you dispatched. For Claude Code's
Bypass Permissions warning it selects `Yes, I accept`. It confirms
delivery when the task's first 64 whitespace-normalized characters are visible or hc reports
`working`. The startup deadline is 20 seconds, within OneBuild's launcher deadline. It waits
on hc output/status events and never resends the task. Unknown blocking screens and startup
failures name the terminal and leave it available for inspection with `hc read <name>`.



## Local telemetry setup

Install `onespec[telemetry]` to use telemetry commands. In the OneSpec checkout, `uv sync`
installs the telemetry extra into the workspace environment.

Run `onespec tele setup` to validate the system config, check the selected Builder and configure
Claude Code's quota status line. Settings use `$CLAUDE_CONFIG_DIR/settings.json` or
`~/.claude/settings.json`. Setup preserves other keys and an existing telemetry command. It
refuses a different status line or invalid settings before changing them. The command uses an
absolute OneSpec executable path.

Setup schedules telemetry collection at 09:00 local time and quota collection every 30 minutes.
macOS uses LaunchAgents and also runs collection at login. Linux uses systemd user timers and
catches up a missed daily collection when the user manager starts. If scheduling fails, the
status line remains configured. Correct the reported error and retry setup. `onespec tele remove`
removes the telemetry status line and both jobs. Archives remain in the platform log directory.
