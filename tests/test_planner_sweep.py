"""The planner's model selection can run a declared sweep that plans each epic
on one arm — today's model, or a declared model at a named effort level
(DRE-9856).

What this pins shut
-------------------
For a window of dates, each epic is assigned by a fixed coin,
`arms[int(sha256("<EPIC>:planner-sweep").hexdigest(), 16) % len(arms)]`, to
one arm. The `held` arm plans exactly as today. Every other arm plans on the
declared model at that arm's level, while the fallback file keeps the
ladder's own choice, so a capacity refusal falls to today's planner on every
arm. Outside the window, with no declaration, for any role but the planner,
or with `--card` in place of `--epic`, nothing changes at all.

Every CLI test runs the way the workflows do: from a throwaway product root,
through `.bureau-pipeline/scripts/model_fallback.py`, so a declaration read
against the working directory instead of the script's own checkout is caught.
No home is named, so the selector answers from the defaults in the code, and
every model id the tests expect is read off those defaults or off the
selector's own functions, never written as a literal. `claude-fable-5-2`, the
declared model, is the test's own input: it is on no planner walk.

Every date is relative to today in America/Los_Angeles, days clear of either
edge, so no test depends on the clock.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import model_fallback as mf  # noqa: E402
import model_fixture  # noqa: E402
import planner_sweep as ps  # noqa: E402

ROLE = "planner"
SWEEP_MODEL = "claude-fable-5-2"
ARMS = ["held", "medium", "high", "xhigh"]
LEVELS = ("low", "medium", "high", "xhigh", "max")

# The planner's walk under the defaults in the code, read off them.
DEFAULTS = mf.code_defaults()
WALK = list(DEFAULTS["ladders"][DEFAULTS["kinds"][DEFAULTS["agents"][ROLE]]])
KIND = DEFAULTS["agents"][ROLE]

LINE = re.compile(
    r"^planner-sweep: epic=(?P<epic>\S+) arm=(?P<arm>\S+) "
    r"sweep_model=(?P<sweep_model>\S+) model=(?P<model>\S+) "
    r"level=(?P<level>\S+) walk=(?P<walk>\S+) window=(?P<window>\S+)$")
EFFORT_LINE = re.compile(
    r"^effort-level: agent=(?P<agent>\S+) group=(?P<group>\S+) "
    r"model=(?P<model>\S+) level=(?P<level>\S+) source=(?P<source>\S+)$")


def contract_arm(epic: str, arms) -> str:
    """The arm rule as the contract states it, word for word."""
    digest = hashlib.sha256(f"{epic}:planner-sweep".encode()).hexdigest()
    return arms[int(digest, 16) % len(arms)]


def epic_on(want: str, arms=ARMS, skip: int = 0) -> str:
    """The first epic id (after `skip` of them) whose arm is `want`."""
    found = 0
    for n in range(1, 10_000):
        epic = f"DRE-{n}"
        if contract_arm(epic, arms) == want:
            if found == skip:
                return epic
            found += 1
    raise AssertionError(f"no epic on {want}")


def la_today():
    return datetime.now(ZoneInfo("America/Los_Angeles")).date()


def declaration(arms=None, start=-5, end=5, model=SWEEP_MODEL) -> dict:
    today = la_today()
    return {"model": model, "arms": list(ARMS if arms is None else arms),
            "from": (today + timedelta(days=start)).isoformat(),
            "until": (today + timedelta(days=end)).isoformat()}


def _env(available=None, home=None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")}
    env["BUREAU_FAKE_AVAILABLE"] = json.dumps(available or {})
    if home is not None:
        env["BUREAU_MODEL_HOME_FILE"] = str(home)
    return env


def product_layout(dest: Path) -> Path:
    """A throwaway product repo with bureau-pipeline's `scripts/`, `config/`
    and `agents.yaml` under `.bureau-pipeline/`, neither sweep declared."""
    pipeline = dest / ".bureau-pipeline"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "scripts", pipeline / "scripts", ignore=ignore)
    shutil.copytree(ROOT / "config", pipeline / "config", ignore=ignore)
    # The home reader checks the agents a home names against this file.
    shutil.copy2(ROOT / "agents.yaml", pipeline / "agents.yaml")
    (pipeline / "config" / "planner-sweep.json").unlink(missing_ok=True)
    (pipeline / "config" / "effort-sweep.json").unlink(missing_ok=True)
    (dest / "config").mkdir(parents=True, exist_ok=True)
    return dest


def write_declaration(product: Path, doc, own: bool = False) -> None:
    base = product if own else product / ".bureau-pipeline"
    path = base / "config" / "planner-sweep.json"
    if doc is None:
        path.unlink(missing_ok=True)
    elif isinstance(doc, str):
        path.write_text(doc)
    else:
        path.write_text(json.dumps(doc))


class Run:
    def __init__(self, stdout, stderr, note, effort, fallback):
        self.model = stdout.strip()
        self.stdout = stdout
        self.stderr = stderr
        self.note = note
        self.effort = effort
        self.fallback = fallback

    def outputs(self):
        return (self.stdout, self.note, self.effort, self.fallback)

    def lines(self, tag):
        return [ln for ln in self.stderr.splitlines() if ln.startswith(tag)]

    def sweep(self):
        lines = self.lines("planner-sweep:")
        assert len(lines) == 1, self.stderr
        m = LINE.match(lines[0])
        assert m, lines[0]
        return m

    def effort_line(self):
        lines = self.lines("effort-level:")
        assert len(lines) == 1, self.stderr
        m = EFFORT_LINE.match(lines[0])
        assert m, lines[0]
        return m


def select(product: Path, role: str = ROLE, *flags, available=None, home=None) -> Run:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cmd = [sys.executable, ".bureau-pipeline/scripts/model_fallback.py",
               "select", role, "--effort-file", str(tmp / "effort"),
               "--fallback-file", str(tmp / "fallback"),
               "--explain-file", str(tmp / "note"), *flags]
        proc = subprocess.run(cmd, cwd=product, capture_output=True, text=True,
                              env=_env(available, home), timeout=120)
        assert proc.returncode == 0, proc.stderr
        return Run(proc.stdout, proc.stderr,
                   (tmp / "note").read_text().rstrip("\n"),
                   (tmp / "effort").read_text().strip(),
                   (tmp / "fallback").read_text().strip())


class _Product(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.product = product_layout(Path(self._tmp.name) / "product")

    def baseline(self, *flags, role=ROLE, available=None, home=None) -> Run:
        """The same selection with no declaration — today's answer."""
        path = self.product / ".bureau-pipeline" / "config" / "planner-sweep.json"
        saved = path.read_text() if path.exists() else None
        path.unlink(missing_ok=True)
        try:
            return select(self.product, role, *flags, available=available, home=home)
        finally:
            if saved is not None:
                path.write_text(saved)


# --------------------------------------------------------------------------- #
# The coin                                                                     #
# --------------------------------------------------------------------------- #

class ArmTest(unittest.TestCase):

    def test_the_coin_is_the_contracts(self):
        for n in range(1, 200):
            epic = f"DRE-{n}"
            self.assertEqual(contract_arm(epic, ARMS), ps.arm(epic, ARMS))

    def test_one_epic_gets_the_same_arm_on_every_call(self):
        for n in (1, 17, 9621, 9856):
            epic = f"DRE-{n}"
            first = ps.arm(epic, ARMS)
            for _ in range(5):
                self.assertEqual(first, ps.arm(epic, ARMS))
            # Written in lower case, it is still the same epic.
            self.assertEqual(first, ps.arm(epic.lower(), ARMS))

    def test_four_hundred_epics_spread_over_four_arms(self):
        counts = {a: 0 for a in ARMS}
        for n in range(1, 401):
            counts[ps.arm(f"DRE-{n}", ARMS)] += 1
        self.assertEqual(400, sum(counts.values()))
        for name, count in counts.items():
            self.assertGreaterEqual(count, 70, counts)

    def test_the_tag(self):
        self.assertEqual("planner-sweep:", ps.TAG)

    def test_the_declaration_is_read_against_the_scripts_own_checkout(self):
        self.assertEqual(
            Path(ps.__file__).resolve().parent.parent / "config" / "planner-sweep.json",
            ps.SWEEP_PATH)


class ModuleDocstringTest(unittest.TestCase):

    def test_the_in_step_fall_rule_is_stated(self):
        doc = " ".join((ps.__doc__ or "").split())
        self.assertIn("in-step fall", doc)
        self.assertIn("runs at the arm's level", doc)
        self.assertIn("accepted", doc)
        self.assertIn("off model", doc)


# --------------------------------------------------------------------------- #
# No declaration, a closed window, a product repo's own file                   #
# --------------------------------------------------------------------------- #

class NothingChangesTest(_Product):

    def test_with_no_declaration_epic_changes_nothing(self):
        plain = select(self.product)
        flagged = select(self.product, ROLE, "--epic", "DRE-1")
        self.assertEqual(plain.outputs(), flagged.outputs())
        self.assertEqual(plain.lines("effort-level:"), flagged.lines("effort-level:"))
        self.assertEqual(plain.stderr, flagged.stderr)
        self.assertEqual([], flagged.lines("planner-sweep:"))
        self.assertNotIn("planner-sweep", flagged.note)

    def test_outside_the_window_nothing_is_printed_and_nothing_changes(self):
        for start, end in ((-20, -10), (10, 20)):
            write_declaration(self.product, declaration(start=start, end=end))
            for want in ARMS:
                epic = epic_on(want)
                got = select(self.product, ROLE, "--epic", epic)
                base = self.baseline("--epic", epic)
                self.assertEqual(base.outputs(), got.outputs())
                self.assertEqual(base.stderr, got.stderr)
                self.assertEqual([], got.lines("planner-sweep:"))

    def test_a_declaration_in_the_product_repo_is_never_read(self):
        write_declaration(self.product, declaration(), own=True)
        epic = epic_on("medium")
        got = select(self.product, ROLE, "--epic", epic)
        self.assertEqual(self.baseline("--epic", epic).outputs(), got.outputs())
        self.assertEqual([], got.lines("planner-sweep:"))


# --------------------------------------------------------------------------- #
# Inside the window, one epic on each arm                                      #
# --------------------------------------------------------------------------- #

class ArmsInTheWindowTest(_Product):

    def setUp(self):
        super().setUp()
        write_declaration(self.product, declaration())

    def test_a_level_arm_plans_on_the_declared_model_at_its_level(self):
        for level in ("medium", "high", "xhigh"):
            with self.subTest(level=level):
                epic = epic_on(level)
                base = self.baseline("--epic", epic)
                got = select(self.product, ROLE, "--epic", epic)
                self.assertEqual(SWEEP_MODEL, got.model)
                # The level is written even when it is `high`.
                self.assertEqual(level, got.effort)
                effort = got.effort_line()
                self.assertEqual(("planner", SWEEP_MODEL, level, "planner-sweep"),
                                 (effort["agent"], effort["model"], effort["level"],
                                  effort["source"]))
                # The fallback file keeps the ladder's own choice.
                self.assertEqual(base.model, got.fallback)
                self.assertEqual(WALK[0], got.fallback)
                self.assertIn(f"the ladder's own choice was {base.model}", got.note)
                line = got.sweep()
                self.assertEqual(
                    (epic, level, SWEEP_MODEL, SWEEP_MODEL, level, ",".join(WALK), "open"),
                    (line["epic"], line["arm"], line["sweep_model"], line["model"],
                     line["level"], line["walk"], line["window"]))
                self.assertTrue(got.note.endswith(" · " + line.group(0)), got.note)
                self.assertTrue(got.note.startswith(
                    f"model-policy: {SWEEP_MODEL} chosen for planner ({KIND} kind) "
                    f"by the planner sweep — the ladder's own choice was {base.model}"),
                    got.note)

    def test_the_line_comes_after_the_effort_level_line(self):
        got = select(self.product, ROLE, "--epic", epic_on("medium"))
        lines = got.stderr.splitlines()
        effort_at = next(i for i, ln in enumerate(lines) if ln.startswith("effort-level:"))
        sweep_at = next(i for i, ln in enumerate(lines) if ln.startswith("planner-sweep:"))
        self.assertLess(effort_at, sweep_at)

    def test_the_held_arm_is_todays_run_with_the_line_appended(self):
        epic = epic_on("held")
        base = self.baseline("--epic", epic)
        got = select(self.product, ROLE, "--epic", epic)
        self.assertEqual((base.stdout, base.effort, base.fallback),
                         (got.stdout, got.effort, got.fallback))
        self.assertEqual(base.lines("effort-level:"), got.lines("effort-level:"))
        line = got.sweep()
        self.assertEqual(base.note + " · " + line.group(0), got.note)
        self.assertEqual(
            (epic, "held", SWEEP_MODEL, base.model, mf.effort_for(base.model, ROLE),
             ",".join(WALK), "open"),
            (line["epic"], line["arm"], line["sweep_model"], line["model"],
             line["level"], line["walk"], line["window"]))
        self.assertEqual("held", got.effort_line()["source"])
        self.assertNotIn("the ladder's own choice was", got.note)

    def test_every_run_on_one_epic_prints_the_same_arm(self):
        epic = epic_on("xhigh")
        arms = {select(self.product, ROLE, "--epic", epic).sweep()["arm"]
                for _ in range(3)}
        self.assertEqual({"xhigh"}, arms)


# --------------------------------------------------------------------------- #
# The walk field                                                               #
# --------------------------------------------------------------------------- #

class WalkFieldTest(_Product):

    def setUp(self):
        super().setUp()
        write_declaration(self.product, declaration())

    def test_the_walk_is_the_planner_walk_on_held_and_level_arms(self):
        for want in ("held", "medium"):
            got = select(self.product, ROLE, "--epic", epic_on(want))
            self.assertEqual(",".join(mf.ladder_for(ROLE)), got.sweep()["walk"])
            self.assertEqual(",".join(WALK), got.sweep()["walk"])

    def test_the_walk_follows_a_walk_put_in_place(self):
        home_doc = model_fixture.fixture_home()
        group = home_doc["agents"][ROLE]
        walk = model_fixture.ladder(home_doc, group)
        # Reverse it, so it is unlike the defaults in the code.
        home_doc["groups"][group]["models"] = list(reversed(walk))
        walk = list(reversed(walk))
        self.assertNotEqual(WALK, walk)
        home = Path(self._tmp.name) / "home.json"
        home.write_text(json.dumps(home_doc))
        for want in ("held", "medium"):
            with self.subTest(arm=want):
                got = select(self.product, ROLE, "--epic", epic_on(want), home=home)
                line = got.sweep()
                self.assertEqual(",".join(walk), line["walk"])
                # The ladder's choice is the put-in-place walk's top rung.
                self.assertEqual(walk[0],
                                 got.model if want == "held" else got.fallback)
                # The line rides the note BEFORE the home's clause.
                self.assertIn(" · " + line.group(0) + " · model-home:", got.note)


# --------------------------------------------------------------------------- #
# The in-step fall                                                             #
# --------------------------------------------------------------------------- #

class InStepFallTest(_Product):

    def test_a_medium_or_xhigh_arm_writes_only_the_arms_level(self):
        write_declaration(self.product, declaration())
        held_level = mf.effort_for(WALK[0], ROLE)
        self.assertEqual("high", held_level)
        for level in ("medium", "xhigh"):
            with self.subTest(level=level):
                got = select(self.product, ROLE, "--epic", epic_on(level))
                self.assertEqual(level, got.effort)
                self.assertEqual(WALK[0], got.fallback)
                # One level, the arm's, and never a second for the fallback.
                self.assertEqual(1, len(got.lines("effort-level:")))
                self.assertEqual(level, got.effort_line()["level"])
                self.assertNotIn(f"level={held_level}", got.stderr)


class SweepModelOnTheWalkTest(_Product):
    """The declared model may itself be a rung, and the ladder's own choice.
    The fallback file never names the model the run is already on (DRE-9859)."""

    FIRST, LAST = WALK[0], WALK[1]

    def _fallback(self, walk, down=()):
        write_declaration(self.product, declaration())
        home_doc = model_fixture.fixture_home()
        home_doc["groups"][home_doc["agents"][ROLE]]["models"] = list(walk)
        home = Path(self._tmp.name) / "home.json"
        home.write_text(json.dumps(home_doc))
        down = {model: False for model in down}
        epic = epic_on("medium")
        # Guard: the ladder's own choice is what the case says it is.
        base = self.baseline("--epic", epic, available=down, home=home)
        got = select(self.product, ROLE, "--epic", epic, available=down, home=home)
        self.assertEqual(SWEEP_MODEL, got.model, got.stderr)
        self.assertEqual("medium", got.effort)
        return base.model, got.fallback

    def test_below_the_ladders_choice_the_fallback_is_that_choice(self):
        self.assertEqual((self.FIRST, self.FIRST),
                         self._fallback([self.FIRST, SWEEP_MODEL, self.LAST]))

    def test_as_the_ladders_choice_the_fallback_is_the_next_rung(self):
        for name, walk, down in (
                ("it leads", [SWEEP_MODEL, self.LAST], ()),
                ("the one above is down", [self.FIRST, SWEEP_MODEL, self.LAST],
                 (self.FIRST,))):
            with self.subTest(name):
                self.assertEqual((SWEEP_MODEL, self.LAST), self._fallback(walk, down))

    def test_as_the_ladders_choice_on_the_last_rung_there_is_none(self):
        self.assertEqual((SWEEP_MODEL, ""),
                         self._fallback([self.FIRST, SWEEP_MODEL], (self.FIRST,)))


# --------------------------------------------------------------------------- #
# --avoid and --out-of-capacity                                                #
# --------------------------------------------------------------------------- #

class PassedOverTest(_Product):

    def test_a_level_arm_whose_model_is_passed_over_selects_as_today(self):
        write_declaration(self.product, declaration())
        epic = epic_on("medium")
        for flag in ("--avoid", "--out-of-capacity"):
            with self.subTest(flag=flag):
                base = self.baseline("--epic", epic, flag, SWEEP_MODEL)
                got = select(self.product, ROLE, "--epic", epic, flag, SWEEP_MODEL)
                self.assertEqual((base.stdout, base.effort, base.fallback),
                                 (got.stdout, got.effort, got.fallback))
                self.assertEqual(base.lines("effort-level:"), got.lines("effort-level:"))
                line = got.sweep()
                self.assertEqual(("medium", base.model, SWEEP_MODEL),
                                 (line["arm"], line["model"], line["sweep_model"]))
                self.assertEqual(base.note + " · " + line.group(0), got.note)


# --------------------------------------------------------------------------- #
# The DEGRADED prefix follows the ladder's own choice                          #
# --------------------------------------------------------------------------- #

class PrefixTest(_Product):

    def setUp(self):
        super().setUp()
        write_declaration(self.product, declaration())

    def test_a_fall_below_the_top_rung_is_degraded_on_a_sweep_arm(self):
        down = {WALK[0]: False}
        epic = epic_on("high")
        base = self.baseline("--epic", epic, available=down)
        self.assertTrue(base.note.startswith("DEGRADED "), base.note)
        self.assertEqual(WALK[1], base.model)
        got = select(self.product, ROLE, "--epic", epic, available=down)
        self.assertEqual(SWEEP_MODEL, got.model)
        self.assertEqual(WALK[1], got.fallback)
        rest = base.note.split(f"({KIND} kind)", 1)[1]
        self.assertIn(" — skipped ", rest)
        self.assertEqual(
            f"DEGRADED model-policy: {SWEEP_MODEL} chosen for planner ({KIND} kind) "
            f"by the planner sweep — the ladder's own choice was {WALK[1]}"
            + rest + " · " + got.sweep().group(0),
            got.note)

    def test_the_top_rung_available_is_not_degraded_on_a_sweep_arm(self):
        got = select(self.product, ROLE, "--epic", epic_on("high"))
        self.assertFalse(got.note.startswith("DEGRADED"), got.note)
        self.assertIn(SWEEP_MODEL, got.note)

    def test_a_held_arm_prefix_is_todays_either_way(self):
        epic = epic_on("held")
        for available in ({WALK[0]: False}, {}):
            base = self.baseline("--epic", epic, available=available)
            got = select(self.product, ROLE, "--epic", epic, available=available)
            self.assertEqual(base.note.startswith("DEGRADED "),
                             got.note.startswith("DEGRADED "))
            self.assertTrue(got.note.startswith(base.note))


# --------------------------------------------------------------------------- #
# A declaration that is present and wrong                                      #
# --------------------------------------------------------------------------- #

class RefusedDeclarationTest(_Product):

    def _refused(self, doc, *needles):
        write_declaration(self.product, doc)
        epic = epic_on("medium")
        got = select(self.product, ROLE, "--epic", epic)
        base = self.baseline("--epic", epic)
        warnings = got.lines("::warning::")
        self.assertEqual(1, len(warnings), got.stderr)
        for needle in needles:
            self.assertIn(needle, warnings[0])
        self.assertEqual(base.outputs(), got.outputs())
        self.assertEqual([], got.lines("planner-sweep:"))
        rest = "\n".join(ln for ln in got.stderr.splitlines()
                         if not ln.startswith("::warning::"))
        self.assertEqual(base.stderr.rstrip("\n"), rest)

    def test_unreadable(self):
        self._refused("not json", "planner-sweep", "unreadable")

    def test_a_missing_key(self):
        doc = declaration()
        del doc["until"]
        self._refused(doc, "until", "missing")

    def test_an_extra_key(self):
        self._refused(dict(declaration(), level="medium"), "level", "not a key")

    def test_an_unpriced_model(self):
        self._refused(declaration(model="claude-nobody-1"), "claude-nobody-1",
                      "model-prices.yaml")

    def test_an_arm_that_is_not_a_level(self):
        self._refused(declaration(arms=["held", "turbo"]), "'turbo'")

    def test_a_repeated_arm(self):
        self._refused(declaration(arms=["held", "medium", "medium"]),
                      "'medium'", "twice")

    def test_fewer_than_two_arms(self):
        self._refused(declaration(arms=["medium"]), "two arms")

    def test_from_after_until(self):
        today = la_today()
        doc = declaration()
        doc["from"] = (today + timedelta(days=3)).isoformat()
        doc["until"] = (today - timedelta(days=3)).isoformat()
        self._refused(doc, "after until")

    def test_a_window_longer_than_28_days(self):
        self._refused(declaration(start=-20, end=8), "29 days", "28")
        self.assertEqual([], ps.declaration_errors(
            declaration(start=-20, end=7), selector=mf))

    def _with_fixture_model(self, block: str, model: str) -> None:
        """`model` in `block` of the checkout's `config/models.yaml`, and
        priced in its `config/model-prices.yaml`."""
        config = self.product / ".bureau-pipeline" / "config"
        models = yaml.safe_load((config / "models.yaml").read_text())
        models[block] = list(models.get(block) or []) + [
            {"model": model, "reason": "a test fixture"}]
        (config / "models.yaml").write_text(yaml.safe_dump(models, sort_keys=False))
        prices = yaml.safe_load((config / "model-prices.yaml").read_text())
        prices["prices"][model] = {"input": 1.0, "output": 2.0}
        (config / "model-prices.yaml").write_text(yaml.safe_dump(prices, sort_keys=False))

    def test_a_retired_model(self):
        self._with_fixture_model("retired", "claude-test-retired-1")
        self._refused(declaration(model="claude-test-retired-1"),
                      "claude-test-retired-1", "retired")

    def test_an_excluded_model(self):
        self._with_fixture_model("excluded", "claude-test-excluded-1")
        self._refused(declaration(model="claude-test-excluded-1"),
                      "claude-test-excluded-1", "excluded")


class LoadTest(unittest.TestCase):

    def test_a_good_declaration_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "planner-sweep.json"
            path.write_text(json.dumps(declaration()))
            self.assertEqual(declaration(), ps.load(path, selector=mf))

    def test_no_file_is_no_sweep(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(ps.load(Path(tmp) / "planner-sweep.json", selector=mf))

    def test_every_level_is_an_arm(self):
        self.assertEqual([], ps.declaration_errors(
            declaration(arms=["held", *LEVELS]), selector=mf))


# --------------------------------------------------------------------------- #
# Every other role, and --card                                                 #
# --------------------------------------------------------------------------- #

class OtherRolesTest(_Product):

    def setUp(self):
        super().setUp()
        write_declaration(self.product, declaration())

    def test_every_other_role_is_untouched_with_or_without_epic(self):
        roles = sorted(set(DEFAULTS["agents"]) - {ROLE})
        self.assertTrue(roles)
        epic = epic_on("medium")
        for role in roles:
            with self.subTest(role=role):
                base = self.baseline(role=role)
                for flags in ((), ("--epic", epic)):
                    got = select(self.product, role, *flags)
                    self.assertEqual(base.outputs(), got.outputs())
                    self.assertEqual(base.stderr, got.stderr)
                    self.assertEqual([], got.lines("planner-sweep:"))
                    self.assertEqual([], got.lines("effort-sweep:"))

    def test_card_is_not_epic(self):
        effort = self.product / ".bureau-pipeline" / "config" / "effort-sweep.json"
        today = la_today()
        effort.write_text(json.dumps({
            "level": "medium", "cohorts": ["workhorse"],
            "from": (today - timedelta(days=5)).isoformat(),
            "until": (today + timedelta(days=5)).isoformat()}))
        card = epic_on("medium")
        base = self.baseline("--card", card)
        got = select(self.product, ROLE, "--card", card)
        self.assertEqual(base.outputs(), got.outputs())
        self.assertEqual(base.stderr, got.stderr)
        self.assertEqual([], got.lines("planner-sweep:"))
        self.assertEqual(1, len(got.lines("effort-sweep:")))
        # --epic alone prints no effort-sweep line.
        epic_run = select(self.product, ROLE, "--epic", card)
        self.assertEqual([], epic_run.lines("effort-sweep:"))
        self.assertEqual(1, len(epic_run.lines("planner-sweep:")))


# --------------------------------------------------------------------------- #
# The proof-reach declaration                                                  #
# --------------------------------------------------------------------------- #

class ProofReachTest(unittest.TestCase):

    def setUp(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
        self.lines = {e["tag"]: e for e in doc["log_lines"]}

    def test_the_line_is_declared(self):
        entry = self.lines.get(ps.TAG)
        self.assertIsNotNone(entry)
        self.assertEqual("scripts/model_fallback.py", entry["printed_by"])
        self.assertIn(ps.TAG, (ROOT / entry["printed_by"]).read_text())
        for field in ("epic=", "arm=", "sweep_model=", "model=", "level=",
                      "walk=", "window=open", "Agent Plan", "Select model"):
            self.assertIn(field, entry["when"])

    def test_the_effort_level_sources_name_the_planner_sweep(self):
        when = self.lines["effort-level:"]["when"]
        self.assertIn("held|agent|group|model|sweep|planner-sweep|none", when)
        self.assertIn("DRE-9622", when)

    def test_the_repos_proof_reach_check_passes(self):
        import proof_reach

        self.assertEqual([], proof_reach.check(ROOT))


if __name__ == "__main__":
    unittest.main()
