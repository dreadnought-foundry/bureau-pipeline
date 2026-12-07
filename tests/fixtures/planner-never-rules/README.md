# Planner `never` rules a rewrite moved (DRE-9682)

Epic DRE-9620 rewrites the planner's brief and the `Plan epic` prompt so each
rule is stated once. A rewrite may move a `never` rule, merge two copies of it
or reword it, but it must not drop it. Each rewrite card proves that by ADDING
one JSON file to this directory — one file per card, so no two cards ever edit
the same file.

Each `*.json` file here is a JSON list of records:

```json
[
  {
    "rule": "<the never sentence as it stood before the rewrite>",
    "now_in": "<repo path>",
    "phrase": "<an exact substring of now_in>"
  }
]
```

- `rule` is the sentence as it stood before the rewrite, kept for the reader.
- `now_in` is the repository path that carries the rule now: `briefs/planner.md`,
  `.github/workflows/plan.yml`, or `standards/<name>` for a `<name>` that
  `assemble_context.standards_for("planner")` returns. Write the repository
  path (`standards/card-quality.md`), never the bare file name
  (`card-quality.md`).
- `phrase` is an exact substring of the `now_in` file, and it contains the
  word `never` in any case.

A record is **held** when its `phrase` is in its `now_in` file and contains
`never`. `tests/test_planner_never_rules.py` fails on any record that is not
held, and `python3 scripts/planner_rules_once.py check` exits 1 on one. Only
`*.json` files are read; this README is not.
