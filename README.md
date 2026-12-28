# OneSpec

A lightweight spec-driven development toolkit for a developer working with coding agents.

## Skills

| Skill | Use it to |
|---|---|
| `onepatch` | take an unplanned fix or change from report to delivery, to the working tree or as a PR |
| `oneplan` | review the previous build and plan the next build and its atomic patches |
| `onebuild` | execute a planned build, one atomic commit per patch |
| `onespec` | map a project's specs and where they are not yet matched by code and tests; once per project |
| `onereview` | check spec coverage of what changed |
| `onewrap` | close a change spec: review everything it changed, fold its durable content into the parent spec, retire it |

`onepatch`, `oneplan` and `onebuild` work without a spec graph; adopt them first and grow into the rest.

The [user guide](https://github.com/1spec-driven/onespec/blob/main/docs/user.md) explains the concepts and the build loop.

## Install the skills

Install the command and its matching skills with uv.

```sh
uv tool install --upgrade onespec
onespec skills install
```

To also get telemetry (`onespec tele`: usage, cost and comparisons across Builders), install the `telemetry` extra instead. [Local telemetry setup](https://github.com/1spec-driven/onespec/blob/main/docs/user.md#local-telemetry-setup) explains the rest.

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

To manage the skills with your agent's own tooling, install them from this repository. This adds only the skills, which stop unless the `onespec` command of a matching version is installed too.

This repository is a standard skill directory: `skills/<name>/SKILL.md`.

```sh
npx skills add 1spec-driven/onespec
```

Claude Code users can alternatively add it as a plugin marketplace and install the plugin:

```
/plugin marketplace add 1spec-driven/onespec
/plugin install onespec@onespec
```
