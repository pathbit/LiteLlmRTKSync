---
description: Optional example of ignore rules for the project.
---

# Custom ignore

The root `.gitignore` belongs to the project; the kit does not create or change
it. The project can adopt this example and its own patterns if it wants. The
hub `.gitignore` does not reach sibling folders through `../`. The kit preserves
the existing ignore files, the index, and `.git/info/exclude`; check visibility
with `git status` and `git check-ignore -v`, and adjust the project rules when
needed. Client folders can hold human files and private data. Files that are
already tracked stay in the index; the kit does not untrack them.
For Copilot CLI, keep `.github/copilot/settings.json` as the team configuration
and ignore the `settings.local.json` version. If `COPILOT_HOME` points inside the
project, ignore the personal directory you chose.
Ignore downloaded binaries by location, not by extension: `.bat`, `.exe`, and
other files can be scripts or fixtures you need. Do not use generic rules such
as `Release/`, `Scripts/`, or `Lib/` that hide sources and templates.
Ignore any `.playwright*` file or folder, in any combination of upper and lower
case, including `.playwright-mcp`.

```gitignore
# ---------------------------
# CUSTOM IGNORE
# ---------------------------

## Local Copilot CLI settings
/.github/copilot/settings.local.json

## Local agent tests and artifacts
/.[Aa][Gg][Ee][Nn][Tt]-[Tt][Ee][Ss][Tt][Ss]/

## Test results and reports
[Tt][Ee][Ss][Tt][Rr][Ee][Ss][Uu][Ll][Tt][Ss]/
[Tt][Ee][Ss][Tt]-[Rr][Ee][Ss][Uu][Ll][Tt][Ss]/
.[Pp][Ll][Aa][Yy][Ww][Rr][Ii][Gg][Hh][Tt]*
[Pp][Ll][Aa][Yy][Ww][Rr][Ii][Gg][Hh][Tt]*/
[Bb][Ll][Oo][Bb]-[Rr][Ee][Pp][Oo][Rr][Tt]/

## Temporary folder and files
**/[Tt][Mm][Pp]
**/[Tt][Ee][Mm][Pp]
```
