# PROOF record — DRE-10129: PROOF: the review's design comparison reads a repo's declared layout, and stable carries it (epic DRE-10127)

**Status: FAIL.**

Four of five rows are met. DRE-10128 merged as #1742, and `proof_release.py check` printed the card's `ready` line, exit 0. `stable` points at #1742's merge commit, `6dda0ab4`. At that commit, `scripts/visual_qa_layout.py` exists, the "Plan visual QA" step runs it, and the workflow never names `console/design/images/screens`. The "Pipeline Tests" run on the merge commit concluded `success` on its `scripts unit tests` job.

The fifth row is wording-only. The test the card describes exists at `stable` and asserts the exact plan. It reads a layout file whose design folder is `design/mobile/images/screens` and uses the design path `design/mobile/images/screens/web/login.png`. It lives in `tests/test_visual_qa_layout.py`, though, not in `tests/test_visual_qa_plan.py`. DRE-10128's test in `tests/test_visual_qa_plan.py` uses the same folder, design path and asserted plan, but it passes the folder as an argument and reads no layout file. The row is written `Not met. wording-only:` for the record's critic to judge.

## How this was recorded

- Run: proof run 48847174667 — https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/48847174667, started 2026-12-11 10:25 PT on `main` at `6dda0ab4`, dispatched with the reason `first proof run`.
- Released commit: the `stable` tag, `6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`, read at 2026-12-11 10:27 PT. The `pipeline-channel` deployments list records it as deployment 8479189124 `stable@6dda0ab`, created 2026-12-11 10:07 PT. The deployment before it was `stable@f58b238`. The run's own checkout of `main` is that same commit.
- Release of the epic: DRE-10128's pull request #1742 merged 2026-12-11 09:33:18 PT as `6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`. Its parents are `f58b2389` (main) and `f0be5dcc` (the branch head).
- Files at `stable` were read through the contents API (`gh api repos/dreadnought-foundry/bureau-pipeline/contents/<path>?ref=6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`) at 2026-12-11 10:27 PT. Each was decoded into a scratch directory outside the checkout and read there, never from the run's own checkout.
- Linear reads: none beyond this card's own context. Nothing was written to any card but this card's own heartbeats and actor marker, and no card was moved.
- proof local run: none — `PROOF_LOCAL_STATUS` is `none`, and the card has no `Local screen:` row.
- proof-stage: the card carries no `proof-stage` block, and `$RUNNER_TEMP/proof-stage.json` does not exist in this run.

## Identities

- **GitHub, observed: `GH_READ_TOKEN`.** The step summary's line: `proof identity: github read — app agent-bureau-bot-4, owner dreadnought-foundry, permissions contents:read actions:read pull-requests:read metadata:read (variables:read not granted to this installation)`. Every GitHub read in this record was made as this token: the merged pull request search, `proof_release.py check`, the `stable` ref, the deployments, the commit, the pull request's files, the file contents, and the workflow runs and jobs. The one refused write:

      GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs \
        -f ref=refs/heads/proof-write-probe-48847174667 -f sha=6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7

  GitHub's answer, at 2026-12-11 10:27 PT: `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}` — `gh: Resource not accessible by integration (HTTP 403)`, exit 1. A read of `git/ref/heads/proof-write-probe-48847174667` afterwards answered `404 Not Found`, so no ref was created.
- **GitHub, written: `GH_TOKEN`.** Used once: to push this record's branch, `agent/DRE-10129-proof-record`. No pull request was opened, closed or reopened.
- **The staging identity:** not used. The card has no `proof-stage` block.
- **Linear: `LINEAR_API_KEY`, the fleet key.** Writes: this card's heartbeats and its actor marker, nothing else. Reads: none of other cards. linear requests: 8 of 40, summed over the `linear-calls:` lines my invocations printed, one per process token: five heartbeats, the actor marker, and two Linear users reads that `name_redact.py guard` made for its name roster, once when I checked this record and once in the branch's pre-push guard.
- **aws: none** — `proof identity: aws — none, PROOF_ROLE_ARN not provided`. No row needs it.
- **Console proof-reader:** not held in this repository's run, and the card has no `Sandbox press:` row. No press was made.

## Criteria

| Criterion | Result |
| -- | -- |
| DRE-10128, the build card of this epic, has one merged pull request on `dreadnought-foundry/bureau-pipeline` whose title names the card. The record quotes its number, title, merge commit and merge time in PT. | Met. `gh pr list -R dreadnought-foundry/bureau-pipeline --state merged --search "DRE-10128 in:title" --json number,title,mergeCommit,mergedAt,headRefName`, read at 2026-12-11 10:27 PT, returned exactly one pull request: #1742, title “feat(DRE-10128): the review compares a screen with its design in a repo that declares its layout”, branch `agent/DRE-10128-visual-qa-layout`, merge commit `6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`, merged 2026-12-11 09:33:18 PT (`2026-12-11T17:33:18Z`). |
| `python3 scripts/proof_release.py check --repo dreadnought-foundry/bureau-pipeline --merge DRE-10128:<pr>:<merge commit>`, run as the read-only identity, printed `proof-release: ready — pipeline-channel (the whole repository): stable carries #<pr> (<merge commit, 7 characters>) for DRE-10128` and exited 0. The record quotes the line, the exit code, and the commit `stable` pointed to, read with `gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable`, with the time of each read in PT. | Met. At 2026-12-11 10:27:05 PT, `GH_TOKEN=$GH_READ_TOKEN python3 scripts/proof_release.py check --repo dreadnought-foundry/bureau-pipeline --merge DRE-10128:1742:6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7` printed `proof-release: ready — pipeline-channel (the whole repository): stable carries #1742 (6dda0ab) for DRE-10128` and exited 0. At 2026-12-11 10:27:07 PT, `GH_TOKEN=$GH_READ_TOKEN gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable` answered `"ref":"refs/tags/stable"`, `"object":{"sha":"6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7","type":"commit"}`. `stable` points at #1742's merge commit itself. |
| Through GitHub's contents API at that `stable` commit, `scripts/visual_qa_layout.py` exists, the "Plan visual QA" step of `.github/workflows/qa-review.yml` runs it, and the text `console/design/images/screens` appears nowhere in `.github/workflows/qa-review.yml`. The record quotes the step's lines with their line numbers and the search's empty result. | Met. At 2026-12-11 10:27:12 PT, `contents/scripts/visual_qa_layout.py?ref=6dda0ab4…` answered `{"path":"scripts/visual_qa_layout.py","sha":"6570819266e306cee00331f25c61df1c1ea4d49d","size":5032,"type":"file"}`. In `.github/workflows/qa-review.yml` at the same ref (3,355 lines), the step `- name: Plan visual QA` is lines 1145–1209. Line 1178 runs the script: `python3 "$PIPELINE_DIR"/scripts/visual_qa_layout.py --root . > /tmp/vqa/layout.txt 2>/dev/null`. Lines 1179–1201 then pass its `screens_dir`, `ui_prefix` and `screen_map` to `visual_qa_plan.py`. The whole step is quoted with line numbers under "Row 3: the Plan visual QA step", below. `grep -n 'console/design/images/screens' qa-review.yml` printed nothing and exited 1: the text appears nowhere in the file. |
| Through GitHub's contents API at that `stable` commit, on `dreadnought-foundry/bureau-pipeline`, this repo's own test file `tests/test_visual_qa_plan.py` holds the test DRE-10128 added for a declared layout: it reads a layout file whose design folder is `design/mobile/images/screens`, uses the design path `design/mobile/images/screens/web/login.png`, and asserts the plan `{"run": true, "screens": ["login"], "designs": ["design/mobile/images/screens/web/login.png"]}`. The record quotes the test's lines with their line numbers. | Not met. wording-only: seen “`{"run": True, "screens": ["login"], "designs": [LOGIN_DESIGN]},`” at line 241 of `tests/test_visual_qa_layout.py`, in `DeltaSolvEndToEndTest.test_the_login_screen_is_planned_against_its_design` (lines 214–242), which writes the layout file `.github/bureau/visual-qa.json` as `DELTASOLV_JSON` with `"screens_dir": "design/mobile/images/screens"` (lines 59–64, written by `_repo`, lines 76–87), runs `visual_qa_layout.py --root` on it (`_run_layout`, lines 90–99) and plans with the `screens_dir` it read, and uses `LOGIN_DESIGN = "design/mobile/images/screens/web/login.png"` (line 72) — differs: that test is in `tests/test_visual_qa_layout.py`, which #1742 added, not in `tests/test_visual_qa_plan.py`. DRE-10128's test in `tests/test_visual_qa_plan.py`, `ScreensDirTest.test_plan_runs_on_deltasolv_s_login_screen` (lines 283–291), uses `DS_SCREENS_DIR = "design/mobile/images/screens"` and `DS_LOGIN = f"{DS_SCREENS_DIR}/web/login.png"` (lines 251–252) and asserts `{"run": True, "screens": ["login"], "designs": [DS_LOGIN]}` (line 290), but it passes the folder as `screens_dir=` and reads no layout file. Both files were read at `6dda0ab4` through the contents API at 2026-12-11 10:27 PT, and both tests are quoted with line numbers under "Row 4: the declared-layout tests", below. |
| The "Pipeline Tests" workflow's `scripts unit tests` job concluded `success` on DRE-10128's merge commit, or on the first later commit of `main` that GitHub's compare API shows is ahead of it. The record quotes the run's id, the commit and the conclusion. | Met. On the merge commit itself: `actions/runs?head_sha=6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7&event=push`, read at 2026-12-11 10:27 PT, lists “Pipeline Tests” run 48837559196 (push, `main`, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/48837559196), head `6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`, `completed` `success`. Its jobs list shows job 150183441130 `scripts unit tests`, `completed` `success`, 09:56:30 to 09:57:13 PT. Its six parts, jobs 150168331493, 150168331412, 150168331195, 150168331393, 150168331691 and 150168331620, `scripts unit tests (part 1)` to `(part 6)`, are each `success`. No later commit was needed. |

## Row 3: the Plan visual QA step

`.github/workflows/qa-review.yml` at `6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`, lines 1145–1209, as the contents API returned them:

```
1145        - name: Plan visual QA
1146          id: vqplan
1147          # DRE-2466: nothing downstream of an oversized PR runs, and this
1148          # stage can pull an npm install + a browser download behind it. A
1149          # fast failure that first spends five minutes rendering screens is
1150          # not a fast failure.
1151          if: steps.decide.outputs.review == 'true' && steps.size.outputs.strategy != 'oversized'
1152          continue-on-error: true
1153          env:
1154            # Reads — the pool-selected token (DRE-4282).
1155            GH_TOKEN: ${{ steps.reader.outputs.token }}
1156            PR: ${{ steps.pr.outputs.number }}
1157            CARD: ${{ steps.pr.outputs.card }}
1158          run: |
1159            set +e
1160            mkdir -p /tmp/vqa
1161            # The card description is the AUTHORITATIVE **Design:** source. The PR
1162            # body is agent-authored and not guaranteed to quote the ref verbatim,
1163            # so we read the card and also scan the PR body as a backstop. The
1164            # card comes from the job's one snapshot (Stage 2 fix #14); no
1165            # snapshot reads as no Design line, as a failed read always did.
1166            gh pr view "$PR" --json body --jq .body > /tmp/vqa/pr-body.txt 2>/dev/null || true
1167            : > /tmp/vqa/card.txt
1168            if [ -n "$CARD" ]; then
1169              python3 "$PIPELINE_DIR"/scripts/card_snapshot.py description \
1170                "${RUNNER_TEMP:-/tmp}/card-snapshot.json" > /tmp/vqa/card.txt 2>/dev/null || : > /tmp/vqa/card.txt
1171            fi
1172            # Changed files vs the PR base, repo-root-relative — read once for
1173            # the job (fix #21); the repair context below takes the same list.
1174            python3 "$PIPELINE_DIR"/scripts/read_once.py once "diff-names-$PR" -- gh pr diff "$PR" --name-only > /tmp/vqa/changed.txt 2>/dev/null || : > /tmp/vqa/changed.txt
1175            # The repo's layout (DRE-10128): its own declaration, checked, or the
1176            # console's. A refused declaration answers `skip=<reason>`, and that
1177            # reason becomes the plan's — run:false, never a block.
1178            python3 "$PIPELINE_DIR"/scripts/visual_qa_layout.py --root . > /tmp/vqa/layout.txt 2>/dev/null
1179            layout() { sed -n "s/^$1=//p" /tmp/vqa/layout.txt | head -n 1; }
1180            LAYOUT_SKIP=$(layout skip)
1181            WEB_DIR=$(layout web_dir)
1182            UI_PREFIX=$(layout ui_prefix)
1183            SCREENS_DIR=$(layout screens_dir)
1184            SCREEN_MAP=$(layout screen_map)
1185            RENDERS_DIR=$(layout renders_dir)
1186            if [ -n "$LAYOUT_SKIP" ]; then
1187              LAYOUT_SKIP="$LAYOUT_SKIP" python3 -c "import json,os;print(json.dumps({'run': False, 'reason': os.environ['LAYOUT_SKIP'], 'screens': [], 'designs': []}))" > /tmp/vqa/plan.json
1188            elif [ -z "$WEB_DIR" ] || [ -z "$UI_PREFIX" ] || [ -z "$SCREENS_DIR" ] || [ -z "$SCREEN_MAP" ] || [ -z "$RENDERS_DIR" ]; then
1189              echo '{"run": false, "reason": "visual-QA layout unavailable — stage skipped (degrade, no block)", "screens": [], "designs": []}' > /tmp/vqa/plan.json
1190            else
1191              # Only the five declared keys reach the step outputs, one line
1192              # each; the script refuses any value outside a plain relative path.
1193              grep -E '^(web_dir|ui_prefix|screens_dir|screen_map|renders_dir)=' /tmp/vqa/layout.txt >> "$GITHUB_OUTPUT"
1194              # The screen map is the harness's own contract (single source of truth).
1195              python3 "$PIPELINE_DIR"/scripts/visual_qa_plan.py \
1196                --card-text-file /tmp/vqa/card.txt \
1197                --pr-body-file /tmp/vqa/pr-body.txt \
1198                --changed-file /tmp/vqa/changed.txt \
1199                --screens-mjs "$SCREEN_MAP" \
1200                --ui-prefix "$UI_PREFIX" \
1201                --screens-dir "$SCREENS_DIR" > /tmp/vqa/plan.json 2>/dev/null
1202            fi
1203            # Any failure above → emit a safe skip plan so the gate degrades, never blocks.
1204            if [ ! -s /tmp/vqa/plan.json ] || ! python3 -c "import json;json.load(open('/tmp/vqa/plan.json'))" 2>/dev/null; then
1205              echo '{"run": false, "reason": "visual-QA planner unavailable — stage skipped (degrade, no block)"}' > /tmp/vqa/plan.json
1206            fi
1207            RUN=$(python3 -c "import json;print(json.load(open('/tmp/vqa/plan.json')).get('run') is True)")
1208            echo "run=$RUN" >> "$GITHUB_OUTPUT"
1209            echo "plan: $(cat /tmp/vqa/plan.json)"
```

The search, at the same ref: `grep -n 'console/design/images/screens' qa-review.yml` printed nothing, exit 1.

## Row 4: the declared-layout tests

`tests/test_visual_qa_plan.py` at `6dda0ab4991ad8abc152fc01c113f1ef8c0aa2f7`, lines 249–257 and 283–291. The test passes the folder as `screens_dir=` and reads no layout file:

```
 249  # DRE-10128: a repo that declares its own layout. DeltaSolv keeps its designs
 250  # under design/mobile/images/screens/ and its web app in web/.
 251  DS_SCREENS_DIR = "design/mobile/images/screens"
 252  DS_LOGIN = f"{DS_SCREENS_DIR}/web/login.png"
 253  DS_MJS = """
 254  export const SCREENS = [
 255    {key: 'login', design: 'web/login.png', route: '/sign-in', sources: ['web/src/signin/SignInPage.tsx']},
 256  ]
 257  """
 283      def test_plan_runs_on_deltasolv_s_login_screen(self):
 284          result = vqp.plan(
 285              f"**Design:** {DS_LOGIN}", "", ["web/src/signin/SignInPage.tsx"],
 286              vqp.parse_screen_map(DS_MJS), ui_prefix="web/src/", screens_dir=DS_SCREENS_DIR,
 287          )
 288          self.assertEqual(
 289              {k: result[k] for k in ("run", "screens", "designs")},
 290              {"run": True, "screens": ["login"], "designs": [DS_LOGIN]},
 291          )
```

`tests/test_visual_qa_layout.py` at the same ref, lines 58–72, 76–99 and 214–242. This test writes and reads the layout file `.github/bureau/visual-qa.json`:

```
  58  # DeltaSolv's declaration, word for word from the card's contract.
  59  DELTASOLV_JSON = (
  60      '{"web_dir": "web", "ui_prefix": "web/src/", '
  61      '"screens_dir": "design/mobile/images/screens", '
  62      '"screen_map": "web/scripts/visual-qa/screens.mjs", '
  63      '"renders_dir": "web/visual-qa/renders"}'
  64  )
  65  DELTASOLV = json.loads(DELTASOLV_JSON)
  66  
  67  DELTASOLV_MAP = """
  68  export const SCREENS = [
  69    {key: 'login', design: 'web/login.png', route: '/sign-in', sources: ['web/src/signin/SignInPage.tsx']},
  70  ]
  71  """
  72  LOGIN_DESIGN = "design/mobile/images/screens/web/login.png"
  76  def _repo(declaration=None, files=None):
  77      """A throwaway product repo, optionally carrying a declaration."""
  78      td = tempfile.mkdtemp()
  79      if declaration is not None:
  80          path = Path(td) / ".github" / "bureau" / "visual-qa.json"
  81          path.parent.mkdir(parents=True)
  82          path.write_text(declaration, encoding="utf-8")
  83      for rel, body in (files or {}).items():
  84          p = Path(td) / rel
  85          p.parent.mkdir(parents=True, exist_ok=True)
  86          p.write_text(body, encoding="utf-8")
  87      return td
  88  
  89  
  90  def _run_layout(root):
  91      proc = subprocess.run(
  92          [sys.executable, str(LAYOUT), "--root", root],
  93          capture_output=True, text=True,
  94      )
  95      out = {}
  96      for line in proc.stdout.splitlines():
  97          k, _, v = line.partition("=")
  98          out[k] = v
  99      return proc, out
 214  class DeltaSolvEndToEndTest(unittest.TestCase):
 215      """DeltaSolv's declaration → the layout's values → the planner's flags →
 216      `"run": true` on `login` (acceptance criterion 2)."""
 217  
 218      def test_the_login_screen_is_planned_against_its_design(self):
 219          repo = _repo(DELTASOLV_JSON, {DELTASOLV["screen_map"]: DELTASOLV_MAP})
 220          proc, layout = _run_layout(repo)
 221          self.assertEqual(proc.returncode, 0, proc.stderr)
 222          with tempfile.TemporaryDirectory() as td:
 223              card = Path(td, "card.txt")
 224              card.write_text(f"**Repo:** deltasolv\n\n**Design:** {LOGIN_DESIGN}\n",
 225                              encoding="utf-8")
 226              changed = Path(td, "changed.txt")
 227              changed.write_text(LOGIN_SOURCE + "\n", encoding="utf-8")
 228              plan = subprocess.run(
 229                  [sys.executable, str(PLAN),
 230                   "--card-text-file", str(card),
 231                   "--changed-file", str(changed),
 232                   "--screens-mjs", layout["screen_map"],
 233                   "--ui-prefix", layout["ui_prefix"],
 234                   "--screens-dir", layout["screens_dir"]],
 235                  cwd=repo, capture_output=True, text=True,
 236              )
 237          self.assertEqual(plan.returncode, 0, plan.stderr)
 238          result = json.loads(plan.stdout)
 239          self.assertEqual(
 240              {k: result[k] for k in ("run", "screens", "designs")},
 241              {"run": True, "screens": ["login"], "designs": [LOGIN_DESIGN]},
 242          )
```
