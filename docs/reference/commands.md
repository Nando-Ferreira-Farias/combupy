---
description: Every combupy command, its arguments, its output and its exit codes, generated from the command registry.
---

# Commands

`combupy` runs one command at a time: `combupy <command> [arguments]`. `combupy --help` lists the
commands, your project's own commands included, and `combupy <command> --help` describes one.

Every command accepts `--settings MODULE`, which names the [settings module](settings.md) and
overrides `COMBUPY_SETTINGS_MODULE` and `settings_module` in `[tool.combupy]`.

A command exits with:

- `0` when it succeeds;
- `1` when the data breaks the contract or the registry's rules, such as a dataset folder with a
  problem or a plan that breaks a rule;
- `2` for a usage error: bad arguments, missing or invalid settings, or a mistake in the catalog.

Errors go to the standard error, after `combupy: error:`.

A project adds its own commands with the `COMMANDS` setting.

This page is generated from the commands themselves.

```{combupy-commands}
```
