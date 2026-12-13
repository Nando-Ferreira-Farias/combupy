---
description: Every combupy setting, its default, its value and where it can be written, generated from the settings table.
---

# Settings

combupy reads each setting from four places, each overriding the ones before it:

1. its default;
2. the `[tool.combupy]` table of the project's `pyproject.toml`, in lower case;
3. the settings module, as an upper-case module attribute;
4. a `COMBUPY_<NAME>` environment variable.

The project's root is the nearest folder, from the current one upwards, whose `pyproject.toml` has
a `[tool.combupy]` table.

This page is generated from the settings table.

```{combupy-settings}
```
