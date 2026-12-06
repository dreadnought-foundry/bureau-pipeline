# planner_rules_once fixtures (DRE-9682)

A throwaway repository's planner instructions, built so that
`scripts/planner_rules_once.py report` gives exactly `expected-report.txt`.
`tests/test_planner_rules_once.py` copies them into place: `brief.md` to
`briefs/planner.md` (with `@@PROMPT_HEADING@@` replaced by
`planning_classify.PROMPT_HEADING`), `plan.yml` to `.github/workflows/plan.yml`,
`standards/*` to `standards/`, and `never-rules.json` into
`tests/fixtures/planner-never-rules/`.

What each passage is for:

| Passage | Where | Reported? |
| --- | --- | --- |
| "The planner writes every acceptance criterion …" | brief and prompt | yes, brief–prompt |
| "Escalation choices are written …" | brief, twice | yes, brief–brief |
| "A card names every file it edits …" | brief and `standards/card-quality.md` | yes, brief–standard |
| "Every epic closes with a proof card …" | brief with emphasis and backticks, prompt plain | yes |
| "Shared standard prose about the voice …" | `comms.md` and `engineering.md` | no, standard–standard |
| "The classifier reads the card …" | twice inside the classification section, once in the prompt | no |
| "Orange violin quietly measures …" | brief and prompt, 11 words only | no |
