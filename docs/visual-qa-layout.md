# Where a product repo keeps its web app and designs — `.github/bureau/visual-qa.json`

The review's design comparison — the visual stage of `.github/workflows/qa-review.yml`
(DRE-1481) — renders the screens a pull request changed and hands the critic each
render beside the design it was built to. To do that it needs five paths out of the
product repo. A repo declares them in one file, `.github/bureau/visual-qa.json`
(DRE-10128). A repo with no file gets the console's layout, exactly as before.

## The file

One JSON object with exactly these five keys, each a path relative to the repo's root:

| Key | What the stage does with it | Default (no file) |
| --- | --- | --- |
| `web_dir` | Reads the node version there, installs, and runs `npx playwright install --with-deps chromium` then `npm run shots -- <key>,<key>` in it | `console/web` |
| `ui_prefix` | A changed file under it is a UI change; with none the stage skips | `console/web/src/` |
| `screens_dir` | A `**Design:**` path under it is a design to compare against | `console/design/images/screens` |
| `screen_map` | The harness's screen map, parsed for each screen's `key`, `design` and `sources` | `console/web/scripts/visual-qa/screens.mjs` |
| `renders_dir` | Where the harness writes `<key>.png`; the stage checks each one is there | `console/design/images/_renders` |

DeltaSolv's, for example:

```json
{"web_dir": "web", "ui_prefix": "web/src/", "screens_dir": "design/mobile/images/screens", "screen_map": "web/scripts/visual-qa/screens.mjs", "renders_dir": "web/visual-qa/renders"}
```

`ui_prefix` is a directory, so `web/src` is read as `web/src/`. A trailing `/` on any
other key is dropped.

## The screen map

The file `screen_map` names holds `export const SCREENS = [ … ]`. Each object carries
`key: '<key>'`, `design: '<path under screens_dir>'` and `sources: ['…']`, single-quoted.
Other keys in an object are allowed and ignored. A card whose `**Design:**` line names
`<screens_dir>/<design>` selects that screen, when the pull request also changed a file
under `ui_prefix`.

## When the stage skips

The file belongs to the product repo, so it is untrusted. Each of these makes the stage
skip, with a reason naming the key, and never blocks a merge:

- **A value that isn't a plain relative path** — only ASCII letters, digits, `.`, `_`,
  `-` and `/`, with no leading `/`, no `..` segment and no empty segment.
  The reason reads `.github/bureau/visual-qa.json: <key> is not a plain relative path …`.
- **A missing key** — `.github/bureau/visual-qa.json has no <key> key …`.
- **A key other than the five** — `… carries a key other than web_dir, ui_prefix,
  screens_dir, screen_map and renders_dir …`. The stray key is never repeated.
- **A file that isn't one JSON object** (unreadable, not JSON, a list, a string) —
  `.github/bureau/visual-qa.json is not one JSON object with the keys web_dir,
  ui_prefix, screens_dir, screen_map and renders_dir …`.

A reason never quotes a value from the file. It becomes the plan's `"run": false`
reason, and the critic is told the stage was skipped and that this is not a defect.

## How it is wired

- `scripts/visual_qa_layout.py --root .` reads and checks the file. It prints the five
  values as `key=value` lines, or one `skip=<reason>` line, and always exits 0.
- "Plan visual QA" runs it first. A `skip=` answer becomes the plan's `"run": false`.
  Otherwise it publishes the five values as the step's outputs and passes
  `--screens-mjs`, `--ui-prefix` and `--screens-dir` to `scripts/visual_qa_plan.py`.
- "Resolve the consumer's node version", "Set up the consumer's node", "Render affected
  screens" and "Build critic visual context" read `web_dir`, `screens_dir` and
  `renders_dir` from those outputs through `env:`, never straight in a shell line.
  `scripts/visual_qa_context.py` takes `--screens-dir` and `--renders-dir`.
- The review prompt tells the critic the design files are at the paths the card's
  `**Design:**` line names, which is true in every repo.

Tests: `tests/test_visual_qa_layout.py`, `tests/test_visual_qa_plan.py`,
`tests/test_visual_qa_context.py`.
