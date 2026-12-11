"""A product repo declares where its web app and design images live (DRE-10128).

The review's design comparison (the visual stage of `qa-review.yml`) only
worked in a repo laid out like the console: it read `**Design:**` paths under
`console/design/images/screens/`, counted only `console/web/src/` as UI, read
its screen map from `console/web/scripts/visual-qa/screens.mjs`, ran the
harness in `console/web` and looked for renders under
`console/design/images/_renders/`. DeltaSolv keeps its web app in `web/` and
its designs under `design/mobile/images/screens/`, so every one of its screen
reviews printed "no **Design:** ref … visual stage skipped".

`.github/bureau/visual-qa.json` lets a repo say so in one file. The file is the
product repo's, so it is untrusted: anything that is not five plain relative
paths makes the stage SKIP, naming the key, and never blocks a merge. With no
file the five values are the console's, unchanged.

Pinned here:

  * the layout script — defaults, DeltaSolv's declaration, every skip reason;
  * the whole path for DeltaSolv — layout → plan → `"run": true` on `login`;
  * the real "Plan visual QA" step, run with a stubbed `gh`: a bad declaration
    turns into the plan's `"run": false` with the layout's reason;
  * the workflow: no `console/` path in the visual stage, every declared value
    reaching its shell line through `env:`, and the review prompt naming no
    `console/` design directory.
"""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import visual_qa_layout as vql  # noqa: E402

LAYOUT = ROOT / "scripts" / "visual_qa_layout.py"
PLAN = ROOT / "scripts" / "visual_qa_plan.py"
QA_REVIEW = ROOT / ".github" / "workflows" / "qa-review.yml"

CONSOLE = {
    "web_dir": "console/web",
    "ui_prefix": "console/web/src/",
    "screens_dir": "console/design/images/screens",
    "screen_map": "console/web/scripts/visual-qa/screens.mjs",
    "renders_dir": "console/design/images/_renders",
}

# DeltaSolv's declaration, word for word from the card's contract.
DELTASOLV_JSON = (
    '{"web_dir": "web", "ui_prefix": "web/src/", '
    '"screens_dir": "design/mobile/images/screens", '
    '"screen_map": "web/scripts/visual-qa/screens.mjs", '
    '"renders_dir": "web/visual-qa/renders"}'
)
DELTASOLV = json.loads(DELTASOLV_JSON)

DELTASOLV_MAP = """
export const SCREENS = [
  {key: 'login', design: 'web/login.png', route: '/sign-in', sources: ['web/src/signin/SignInPage.tsx']},
]
"""
LOGIN_DESIGN = "design/mobile/images/screens/web/login.png"
LOGIN_SOURCE = "web/src/signin/SignInPage.tsx"


def _repo(declaration=None, files=None):
    """A throwaway product repo, optionally carrying a declaration."""
    td = tempfile.mkdtemp()
    if declaration is not None:
        path = Path(td) / ".github" / "bureau" / "visual-qa.json"
        path.parent.mkdir(parents=True)
        path.write_text(declaration, encoding="utf-8")
    for rel, body in (files or {}).items():
        p = Path(td) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    return td


def _run_layout(root):
    proc = subprocess.run(
        [sys.executable, str(LAYOUT), "--root", root],
        capture_output=True, text=True,
    )
    out = {}
    for line in proc.stdout.splitlines():
        k, _, v = line.partition("=")
        out[k] = v
    return proc, out


def _with(**overrides):
    body = dict(DELTASOLV)
    for k, v in overrides.items():
        if v is None:
            body.pop(k)
        else:
            body[k] = v
    return json.dumps(body)


class DefaultsTest(unittest.TestCase):
    """No declaration file: the console's five values, unchanged."""

    def test_no_file_prints_the_five_console_values(self):
        proc, out = _run_layout(_repo())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out, CONSOLE)

    def test_one_key_value_line_per_key_and_nothing_else(self):
        proc, _ = _run_layout(_repo())
        lines = proc.stdout.strip().splitlines()
        self.assertEqual([l.split("=", 1)[0] for l in lines], list(vql.KEYS))

    def test_the_defaults_are_the_console_layout(self):
        self.assertEqual(vql.DEFAULTS, CONSOLE)

    def test_the_file_is_read_from_github_bureau(self):
        self.assertEqual(vql.DECLARATION, ".github/bureau/visual-qa.json")


class DeclarationTest(unittest.TestCase):
    def test_deltasolv_s_declaration_is_read_as_written(self):
        proc, out = _run_layout(_repo(DELTASOLV_JSON))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out, DELTASOLV)
        self.assertNotIn("skip", out)

    def test_a_ui_prefix_without_its_trailing_slash_gets_one(self):
        # `web/src` would otherwise count `web/srcgen/x.ts` as a UI change.
        _, out = _run_layout(_repo(_with(ui_prefix="web/src")))
        self.assertEqual(out["ui_prefix"], "web/src/")

    def test_a_directory_s_trailing_slash_is_dropped(self):
        # The stage joins `<renders_dir>/<key>.png`; a trailing slash would
        # double it.
        _, out = _run_layout(_repo(_with(renders_dir="web/visual-qa/renders/")))
        self.assertEqual(out["renders_dir"], "web/visual-qa/renders")


class SkipTest(unittest.TestCase):
    """The file is the product repo's — untrusted. Each bad shape skips the
    stage with a reason naming the key, and never echoes the bad value."""

    def _skip(self, declaration):
        proc, out = _run_layout(_repo(declaration))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(list(out), ["skip"], proc.stdout)
        self.assertEqual(len(proc.stdout.strip().splitlines()), 1)
        return out["skip"]

    def test_a_dotdot_segment_skips_naming_the_key(self):
        reason = self._skip(_with(renders_dir="web/../../etc"))
        self.assertIn("renders_dir", reason)
        self.assertNotIn("../", reason)
        self.assertNotIn("etc", reason)

    def test_an_absolute_path_skips_naming_the_key(self):
        reason = self._skip(_with(web_dir="/etc"))
        self.assertIn("web_dir", reason)
        self.assertNotIn("/etc", reason)

    def test_a_missing_key_skips_naming_the_key(self):
        reason = self._skip(_with(screen_map=None))
        self.assertIn("screen_map", reason)

    def test_a_body_that_is_not_a_json_object_skips_naming_the_keys(self):
        for body in ('["web"]', "not json", '"web"', "", "null"):
            with self.subTest(body=body):
                reason = self._skip(body)
                self.assertIn("visual-qa.json", reason)
                for key in vql.KEYS:
                    self.assertIn(key, reason)

    def test_an_empty_segment_skips(self):
        self.assertIn("screens_dir", self._skip(_with(screens_dir="design//screens")))

    def test_an_empty_value_skips(self):
        self.assertIn("web_dir", self._skip(_with(web_dir="")))

    def test_a_value_that_is_not_a_string_skips(self):
        self.assertIn("web_dir", self._skip(_with(web_dir=["web"])))

    def test_shell_and_output_metacharacters_skip_and_are_never_echoed(self):
        for value in ('web"; id; "', "web$(id)", "web`id`", "web\nskip=x",
                      "web dir", "web\\src", "wéb"):
            with self.subTest(value=value):
                reason = self._skip(_with(web_dir=value))
                self.assertIn("web_dir", reason)
                for char in ("$", "`", '"', ";", "\\", "é"):
                    self.assertNotIn(char, reason)

    def test_a_key_outside_the_contract_skips(self):
        # The contract is exactly five keys; a sixth is a misread contract.
        body = json.loads(DELTASOLV_JSON)
        body["render_dir"] = "web/renders"
        reason = self._skip(json.dumps(body))
        self.assertNotIn("render_dir", reason.replace("renders_dir", ""))

    def test_the_reason_says_it_is_not_a_block(self):
        self.assertIn("not a block", self._skip(_with(web_dir="/etc")))


class DeltaSolvEndToEndTest(unittest.TestCase):
    """DeltaSolv's declaration → the layout's values → the planner's flags →
    `"run": true` on `login` (acceptance criterion 2)."""

    def test_the_login_screen_is_planned_against_its_design(self):
        repo = _repo(DELTASOLV_JSON, {DELTASOLV["screen_map"]: DELTASOLV_MAP})
        proc, layout = _run_layout(repo)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with tempfile.TemporaryDirectory() as td:
            card = Path(td, "card.txt")
            card.write_text(f"**Repo:** deltasolv\n\n**Design:** {LOGIN_DESIGN}\n",
                            encoding="utf-8")
            changed = Path(td, "changed.txt")
            changed.write_text(LOGIN_SOURCE + "\n", encoding="utf-8")
            plan = subprocess.run(
                [sys.executable, str(PLAN),
                 "--card-text-file", str(card),
                 "--changed-file", str(changed),
                 "--screens-mjs", layout["screen_map"],
                 "--ui-prefix", layout["ui_prefix"],
                 "--screens-dir", layout["screens_dir"]],
                cwd=repo, capture_output=True, text=True,
            )
        self.assertEqual(plan.returncode, 0, plan.stderr)
        result = json.loads(plan.stdout)
        self.assertEqual(
            {k: result[k] for k in ("run", "screens", "designs")},
            {"run": True, "screens": ["login"], "designs": [LOGIN_DESIGN]},
        )


# ── the workflow ─────────────────────────────────────────────────────────────

STAGE_IDS = ("vqplan", "vqnode", "vqsetup", "vqshots", "visual")
DECLARED = ("web_dir", "ui_prefix", "screens_dir", "screen_map", "renders_dir")


def _review_steps():
    with open(QA_REVIEW, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    return doc["jobs"]["review"]["steps"]


def _stage():
    by_id = {s.get("id"): s for s in _review_steps() if s.get("id")}
    return {i: by_id[i] for i in STAGE_IDS}


def _code_lines(run):
    return [l for l in (run or "").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def _output_ref(key):
    return "${{ steps.vqplan.outputs.%s }}" % key


class WorkflowStageTest(unittest.TestCase):
    """Acceptance criterion 5: no `console/` path in the stage; every declared
    value reaches its shell line through `env:`."""

    def setUp(self):
        self.stage = _stage()

    def test_no_step_of_the_visual_stage_names_a_console_path(self):
        for sid, step in self.stage.items():
            text = yaml.safe_dump({k: v for k, v in step.items() if k != "name"})
            # Comments are gone after the YAML load; what is left is code.
            self.assertNotIn("console/", text, f"step {sid} names a console/ path")

    def test_the_plan_step_reads_the_layout_before_it_plans(self):
        run = self.stage["vqplan"]["run"]
        self.assertIn("visual_qa_layout.py", run)
        self.assertLess(run.index("visual_qa_layout.py"), run.index("visual_qa_plan.py"))

    def test_the_plan_step_passes_the_declared_layout_to_the_planner(self):
        run = self.stage["vqplan"]["run"]
        plan_call = run[run.index("visual_qa_plan.py"):]
        for flag, var in (("--screens-mjs", "SCREEN_MAP"), ("--ui-prefix", "UI_PREFIX"),
                          ("--screens-dir", "SCREENS_DIR")):
            self.assertRegex(plan_call, rf'{flag} "\${var}"')

    def test_the_plan_step_publishes_only_the_declared_keys(self):
        run = self.stage["vqplan"]["run"]
        self.assertIn("^(web_dir|ui_prefix|screens_dir|screen_map|renders_dir)=", run)

    def test_no_shell_line_interpolates_a_declared_value(self):
        for sid, step in self.stage.items():
            for line in _code_lines(step.get("run")):
                for key in DECLARED:
                    self.assertNotIn(f"outputs.{key}", line,
                                     f"step {sid} interpolates {key} into its shell line")

    def test_the_node_resolver_reads_web_dir_through_env(self):
        step = self.stage["vqnode"]
        self.assertEqual(step["env"]["WEB_DIR"], _output_ref("web_dir"))
        self.assertIn('consumer_node.py "$WEB_DIR"', step["run"])

    def test_the_node_setup_hands_web_dir_to_the_shared_action(self):
        # A `uses:` step has no shell line: the input is the hand-off, and the
        # shared action carries it into its own shell through `env:`.
        step = self.stage["vqsetup"]
        self.assertEqual(step["with"]["working-directory"], _output_ref("web_dir"))
        action = (ROOT / ".github" / "actions" / "setup-node-cached" / "action.yml").read_text()
        self.assertIn("WORKING_DIRECTORY: ${{ inputs.working-directory }}", action)

    def test_the_render_step_reads_web_dir_and_renders_dir_through_env(self):
        step = self.stage["vqshots"]
        self.assertEqual(step["env"]["WEB_DIR"], _output_ref("web_dir"))
        self.assertEqual(step["env"]["RENDERS_DIR"], _output_ref("renders_dir"))
        run = step["run"]
        self.assertIn('cd "$WEB_DIR"', run)
        self.assertIn("npx playwright install --with-deps chromium", run)
        self.assertIn('npm run shots -- "$SCREENS"', run)
        self.assertIn('"$RENDERS_DIR/$k.png"', run)

    def test_the_context_step_reads_the_dirs_through_env(self):
        step = self.stage["visual"]
        self.assertEqual(step["env"]["RENDERS_DIR"], _output_ref("renders_dir"))
        self.assertEqual(step["env"]["SCREENS_DIR"], _output_ref("screens_dir"))
        self.assertIn('--renders-dir "$RENDERS_DIR"', step["run"])
        self.assertIn('--screens-dir "$SCREENS_DIR"', step["run"])

    def test_the_context_step_interpolates_no_step_output(self):
        # The render note carries screen keys out of the consumer's map.
        for line in _code_lines(self.stage["visual"]["run"]):
            self.assertNotIn("${{", line)


class ReviewPromptTest(unittest.TestCase):
    """Acceptance criterion 6: the prompt names no `console/` design path."""

    def setUp(self):
        self.src = QA_REVIEW.read_text(encoding="utf-8")

    def test_the_console_screens_dir_is_nowhere_in_the_workflow(self):
        self.assertNotIn("console/design/images/screens", self.src)

    def test_both_design_passages_point_at_the_design_line_s_paths(self):
        passages = re.findall(
            r"These design files are\s+normal-sized exported screen PNGs(.*?)safe to Read",
            self.src, re.S,
        )
        self.assertEqual(len(passages), 2, "the review prompt carries two design passages")
        for p in passages:
            flat = " ".join(p.split())
            self.assertIn("at the paths the card's `**Design:**` line names", flat)
            self.assertNotIn("console/", flat)


# ── the real "Plan visual QA" step, run with a stubbed gh ────────────────────

_FAKE_GH = textwrap.dedent("""\
    #!{python}
    import os, sys
    args = sys.argv[1:]
    if args[:2] == ["pr", "view"]:
        sys.stdout.write(open(os.environ["FAKE_PR_BODY"]).read())
    elif args[:2] == ["pr", "diff"]:
        sys.stdout.write(open(os.environ["FAKE_CHANGED"]).read())
    else:
        sys.exit(1)
""")


class PlanStepTest(unittest.TestCase):
    """The step's own shell, run in a throwaway repo: a `skip=` answer becomes
    the plan's `"run": false` with that reason (acceptance criterion 3)."""

    def _run_step(self, declaration, files=None):
        repo = _repo(declaration, files)
        work = tempfile.mkdtemp()
        vqa = os.path.join(work, "vqa")
        bindir = os.path.join(work, "bin")
        os.makedirs(bindir)
        gh = os.path.join(bindir, "gh")
        with open(gh, "w") as f:
            f.write(_FAKE_GH.format(python=sys.executable))
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
        body = os.path.join(work, "body.txt")
        Path(body).write_text(f"**Design:** {LOGIN_DESIGN}\n", encoding="utf-8")
        changed = os.path.join(work, "changed.txt")
        Path(changed).write_text(LOGIN_SOURCE + "\n", encoding="utf-8")
        output = os.path.join(work, "output")
        Path(output).write_text("", encoding="utf-8")
        script = _stage()["vqplan"]["run"].replace("/tmp/vqa", vqa)
        env = dict(os.environ)
        env.update({
            "PATH": bindir + os.pathsep + env.get("PATH", ""),
            "PIPELINE_DIR": str(ROOT), "PR": "1", "CARD": "",
            "GITHUB_OUTPUT": output, "RUNNER_TEMP": work,
            "FAKE_PR_BODY": body, "FAKE_CHANGED": changed,
        })
        proc = subprocess.run(["bash", "-c", script], cwd=repo, env=env,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plan = json.loads(Path(vqa, "plan.json").read_text())
        outputs = dict(l.split("=", 1) for l in Path(output).read_text().splitlines() if "=" in l)
        return plan, outputs

    def test_deltasolv_s_declaration_plans_the_login_screen(self):
        plan, outputs = self._run_step(DELTASOLV_JSON, {DELTASOLV["screen_map"]: DELTASOLV_MAP})
        self.assertTrue(plan["run"], plan)
        self.assertEqual(plan["screens"], ["login"])
        self.assertEqual(plan["designs"], [LOGIN_DESIGN])
        self.assertEqual(outputs["run"], "True")
        for key in DECLARED:
            self.assertEqual(outputs[key], DELTASOLV[key])

    def test_no_declaration_keeps_the_console_layout(self):
        plan, outputs = self._run_step(None)
        # DeltaSolv's paths are not UI under the console layout.
        self.assertFalse(plan["run"])
        for key in DECLARED:
            self.assertEqual(outputs[key], CONSOLE[key])

    def test_each_bad_declaration_turns_into_run_false_with_its_reason(self):
        cases = {
            "renders_dir": _with(renders_dir="web/../../etc"),
            "web_dir": _with(web_dir="/etc"),
            "screen_map": _with(screen_map=None),
            "visual-qa.json": '["not", "an", "object"]',
        }
        for named, declaration in cases.items():
            with self.subTest(named=named):
                plan, outputs = self._run_step(
                    declaration, {DELTASOLV["screen_map"]: DELTASOLV_MAP})
                self.assertIs(plan["run"], False)
                self.assertIn(named, plan["reason"])
                self.assertEqual(plan["screens"], [])
                self.assertEqual(outputs["run"], "False")
                # A refused declaration publishes none of its values.
                for key in DECLARED:
                    self.assertNotIn(key, outputs)


if __name__ == "__main__":
    unittest.main()
