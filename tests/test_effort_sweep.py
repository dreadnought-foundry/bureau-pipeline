"""During a declared window, each swept group's level on a card is decided by
a fixed coin per card and group (DRE-9757).

What this pins shut
-------------------
The epic (DRE-9621) judges each effort level by cost per FINISHED card, never
per run: a lower level can make one build cheaper and still make the card
dearer through extra fix rounds, medic runs and continuations. So every run on
one card must run a group at the same level, and both levels must run over the
same weeks. The coin is `sha256("<CARD>:<cohort>")` — fixed per card and
cohort, about half each way — and the declaration that turns it on is
`config/effort-sweep.json` in bureau-pipeline's OWN checkout.

That last part is the trap this file holds shut. Every `Select model` step runs
from the PRODUCT repo's root with bureau-pipeline beside it at
`.bureau-pipeline/`. A path read against the working directory would look for
the declaration in the product repo, find nothing, and sweep no card outside
bureau-pipeline — or, worse, read a file a product repo happens to carry. The
CLI tests here therefore all run the way the workflows do: from a throwaway
product root, through `.bureau-pipeline/scripts/model_fallback.py`, with a
different declaration planted in the product repo's own `config/`.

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
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import effort_sweep as es  # noqa: E402
import model_fallback as mf  # noqa: E402

# The four cohorts the contract's declaration sweeps, and the level the tests'
# own declarations sweep them to. Not the committed declaration's `medium`:
# since DRE-11848 the Builders' own level is `medium` too, and a swept level
# equal to a cohort's own could not tell the swept arm from the held one.
# `low` is no cohort's own level, so every level assertion discriminates.
COHORTS = ["workhorse", "proof", "medic", "verifier"]
LEVEL = "low"

HELD_ROLES = ("planner", "critic", "plan-critic-pre", "plan-critic-post")
REFUSED = HELD_ROLES + ("judgement", "advisory")

# Which agent runs in which group is a console choice (DRE-6866), so it is read
# off the defaults in the code — what a selector with no home answers from,
# which is how every CLI test here runs — never written as a literal.
DEFAULTS = mf.code_defaults()
GROUP_OF = dict(DEFAULTS["agents"])
EFFORT_AGENT_KEYS = set(DEFAULTS["effort_agents"])
# The agents a group's own level answers for: not held, not an
# `effort_agents` key, and not a session agent (whose group selects nothing).
PLAIN = [a for a in GROUP_OF
         if a not in HELD_ROLES and a not in EFFORT_AGENT_KEYS
         and a not in DEFAULTS["session_agents"]]


def agent_of(cohort: str) -> str:
    """One agent of `cohort`: the agent itself for an `effort_agents` key,
    otherwise the first plain agent of that group."""
    if cohort in EFFORT_AGENT_KEYS:
        return cohort
    return next(a for a in PLAIN if GROUP_OF[a] == cohort)


AGENT_OF = {cohort: agent_of(cohort) for cohort in COHORTS}


def own_level(cohort: str) -> str:
    """The cohort's own level, the one its `held` arm keeps: its
    `effort_agents` entry, else its group's in `effort_groups` — read off the
    defaults in the code, which the committed config/models.yaml is held
    equal to, never written as a literal. The CEO's answer on DRE-11829 put
    the Builders at `medium` (DRE-11848), and DRE-9766 sets the rest from the
    sweep's census, so no test here assumes `high`."""
    return DEFAULTS["effort_agents"].get(cohort) or DEFAULTS["effort_groups"][cohort]


OWN = {cohort: own_level(cohort) for cohort in COHORTS}
# The builder — `engineer` in today's defaults — that most tests select for.
BUILDER = AGENT_OF["workhorse"]

SWEEP_LINE = re.compile(
    r"^effort-sweep: card=(?P<card>\S+) cohort=(?P<cohort>\S+) "
    r"arm=(?P<arm>\S+) level=(?P<level>\S+) model=(?P<model>\S+) "
    r"window=(?P<window>\S+)$")
EFFORT_LINE = re.compile(
    r"^effort-level: agent=(?P<agent>\S+) group=(?P<group>\S+) "
    r"model=(?P<model>\S+) level=(?P<level>\S+) source=(?P<source>\S+)$")


def contract_arm(card: str, cohort: str) -> str:
    """The arm rule as the contract states it, word for word."""
    card = card.upper()
    digest = hashlib.sha256(f"{card}:{cohort}".encode()).hexdigest()
    return "swept" if int(digest, 16) % 2 == 1 else "held"


def card_on(cohort: str, want: str, skip: int = 0) -> str:
    """The first card id (after `skip` of them) whose arm for `cohort` is
    `want`."""
    found = 0
    for n in range(1, 10_000):
        card = f"DRE-{n}"
        if contract_arm(card, cohort) == want:
            if found == skip:
                return card
            found += 1
    raise AssertionError(f"no {want} card for {cohort}")


def la_today() -> date:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date()


def declaration(start: int = -5, end: int = 5, cohorts=None, level=LEVEL) -> dict:
    today = la_today()
    return {"level": level, "cohorts": list(COHORTS if cohorts is None else cohorts),
            "from": (today + timedelta(days=start)).isoformat(),
            "until": (today + timedelta(days=end)).isoformat()}


def _env(available=None) -> dict:
    """No home named, so the selector answers from the defaults in the code,
    and every model up (or as `available` says) without a network call."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")}
    env["BUREAU_FAKE_AVAILABLE"] = json.dumps(available or {})
    return env


def product_layout(dest: Path, with_sweep_module: bool = True) -> Path:
    """A throwaway product repo: bureau-pipeline's `scripts/` and `config/`
    copied under `<dest>/.bureau-pipeline/`, and a product `config/` of its
    own. Any declaration the copy carried is removed — each test writes its
    own."""
    pipeline = dest / ".bureau-pipeline"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "scripts", pipeline / "scripts", ignore=ignore)
    shutil.copytree(ROOT / "config", pipeline / "config", ignore=ignore)
    (pipeline / "config" / "effort-sweep.json").unlink(missing_ok=True)
    if not with_sweep_module:
        (pipeline / "scripts" / "effort_sweep.py").unlink()
    (dest / "config").mkdir(parents=True, exist_ok=True)
    return dest


def write_declaration(product: Path, doc, own: bool = False) -> None:
    """Write `doc` as the pipeline checkout's declaration (or, with `own`,
    as the product repo's), or remove it when `doc` is None."""
    base = product if own else product / ".bureau-pipeline"
    path = base / "config" / "effort-sweep.json"
    if doc is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps(doc))


def select(product: Path, agent: str, card=None, effort=True, available=None):
    """`python3 .bureau-pipeline/scripts/model_fallback.py select <agent>`,
    run from the product root as the workflows run it: (stdout, the level
    written or None without --effort-file, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "effort.txt"
        cmd = [sys.executable, ".bureau-pipeline/scripts/model_fallback.py",
               "select", agent]
        if effort:
            cmd += ["--effort-file", str(path)]
        if card is not None:
            cmd += ["--card", card]
        proc = subprocess.run(cmd, cwd=product, capture_output=True, text=True,
                              env=_env(available), timeout=120)
        assert proc.returncode == 0, proc.stderr
        level = path.read_text().strip() if effort else None
        return proc.stdout, level, proc.stderr


def sweep_lines(err: str) -> list:
    return [ln for ln in err.splitlines() if ln.startswith("effort-sweep:")]


def parsed_sweep(err: str):
    lines = sweep_lines(err)
    assert len(lines) == 1, err
    m = SWEEP_LINE.match(lines[0])
    assert m, lines[0]
    return m


def parsed_effort(err: str):
    lines = [ln for ln in err.splitlines() if ln.startswith("effort-level:")]
    assert len(lines) == 1, err
    m = EFFORT_LINE.match(lines[0])
    assert m, lines[0]
    return m


# --------------------------------------------------------------------------- #
# The coin                                                                     #
# --------------------------------------------------------------------------- #

class ArmTest(unittest.TestCase):

    def test_each_cohorts_swept_share_is_between_45_and_55_percent(self):
        cards = [f"DRE-{n}" for n in range(1, 1001)]
        for cohort in COHORTS:
            with self.subTest(cohort=cohort):
                swept = sum(es.arm(card, cohort) == "swept" for card in cards)
                self.assertGreaterEqual(swept, 450)
                self.assertLessEqual(swept, 550)

    def test_the_same_card_and_cohort_get_the_same_arm_on_every_call(self):
        for n in range(1, 1001):
            card = f"DRE-{n}"
            for cohort in COHORTS:
                first = es.arm(card, cohort)
                self.assertIn(first, ("swept", "held"))
                self.assertEqual({es.arm(card, cohort) for _ in range(3)}, {first})

    def test_the_arm_is_the_contracts_rule_word_for_word(self):
        for n in range(1, 400):
            for cohort in COHORTS:
                self.assertEqual(es.arm(f"DRE-{n}", cohort),
                                 contract_arm(f"DRE-{n}", cohort))

    def test_a_card_is_upper_cased_first(self):
        for n in range(1, 200):
            for cohort in COHORTS:
                self.assertEqual(es.arm(f"dre-{n}", cohort), es.arm(f"DRE-{n}", cohort))

    def test_each_cohort_tosses_its_own_coin(self):
        # Two cohorts on the same card are independent coins, not one.
        cards = [f"DRE-{n}" for n in range(1, 201)]
        first, second = COHORTS[:2]
        self.assertNotEqual([es.arm(c, first) for c in cards],
                            [es.arm(c, second) for c in cards])


class CohortTest(unittest.TestCase):

    def test_an_effort_agents_key_is_its_own_cohort(self):
        self.assertTrue(EFFORT_AGENT_KEYS, "guard: some agent has its own level")
        for agent in EFFORT_AGENT_KEYS:
            with self.subTest(agent=agent):
                self.assertEqual(es.cohort_of(agent, GROUP_OF[agent]), agent)

    def test_any_other_role_is_its_groups_cohort(self):
        others = [a for a in GROUP_OF if a not in EFFORT_AGENT_KEYS]
        self.assertTrue(others)
        for agent in others:
            with self.subTest(agent=agent):
                self.assertEqual(es.cohort_of(agent, GROUP_OF[agent]), GROUP_OF[agent])

    def test_the_contracts_cohorts_each_have_an_agent(self):
        for cohort, agent in AGENT_OF.items():
            with self.subTest(cohort=cohort):
                self.assertEqual(es.cohort_of(agent, GROUP_OF[agent]), cohort)


# --------------------------------------------------------------------------- #
# The declaration                                                              #
# --------------------------------------------------------------------------- #

class PathTest(unittest.TestCase):

    def test_the_path_resolves_against_the_scripts_own_checkout(self):
        self.assertEqual(
            es.SWEEP_PATH,
            Path(es.__file__).resolve().parent.parent / "config" / "effort-sweep.json")
        self.assertTrue(es.SWEEP_PATH.is_absolute())

    def test_load_with_no_argument_reads_the_sweep_path(self):
        doc = declaration()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "effort-sweep.json"
            path.write_text(json.dumps(doc))
            with mock.patch.object(es, "SWEEP_PATH", path):
                self.assertEqual(es.load(), doc)
            with mock.patch.object(es, "SWEEP_PATH", Path(tmp) / "absent.json"):
                self.assertIsNone(es.load())

    def test_no_bare_relative_path_to_the_declaration_appears(self):
        source = (ROOT / "scripts" / "effort_sweep.py").read_text()
        self.assertNotRegex(source, r"""["']config/effort-sweep\.json["']""")

    def test_the_constants(self):
        self.assertEqual(es.SWEEP_TAG, "effort-sweep:")
        self.assertEqual(es.COHORT_ROLES_REFUSED, HELD_ROLES)
        self.assertEqual(es.COHORT_GROUPS_REFUSED, ("judgement", "advisory"))


class DeclarationCheckTest(unittest.TestCase):

    def _load(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "effort-sweep.json"
            path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
            return es.load(path)

    def _refused(self, doc, *words):
        with self.assertRaises(ValueError) as caught:
            self._load(doc)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_the_contracts_declaration_loads(self):
        doc = declaration()
        self.assertEqual(self._load(doc), doc)

    def test_an_absent_file_is_no_sweep(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(es.load(Path(tmp) / "effort-sweep.json"))

    def test_a_level_outside_the_clis_set_is_refused(self):
        self.assertIn(LEVEL, mf.EFFORT_LEVELS)
        self._refused(declaration(level="lukewarm"), "'lukewarm'", "level")

    def test_a_cohort_no_effort_config_names_is_refused(self):
        self._refused(declaration(cohorts=["workhorse", "builders"]), "'builders'")

    def test_every_refused_name_is_refused_with_the_name_quoted(self):
        for name in REFUSED:
            with self.subTest(name=name):
                self._refused(declaration(cohorts=["workhorse", name]), repr(name))

    def test_a_date_not_written_yyyy_mm_dd_is_refused(self):
        doc = declaration()
        doc["from"] = "12/01/2026"
        self._refused(doc, "from")
        doc = declaration()
        doc["until"] = "2026-1-5"
        self._refused(doc, "until")

    def test_from_after_until_is_refused(self):
        self._refused(declaration(start=3, end=1), "from", "until")

    def test_a_file_that_is_not_a_declaration_is_refused(self):
        self._refused("not json", "effort-sweep")
        self._refused([], "effort-sweep")
        self._refused({"level": LEVEL}, "cohorts")
        self._refused(declaration(cohorts=[]), "cohorts")


class WindowTest(unittest.TestCase):

    def test_both_dates_are_inclusive(self):
        doc = {"level": LEVEL, "cohorts": COHORTS,
               "from": "2026-12-01", "until": "2026-12-14"}
        self.assertFalse(es.in_window(doc, date(2026, 11, 30)))
        self.assertTrue(es.in_window(doc, date(2026, 12, 1)))
        self.assertTrue(es.in_window(doc, date(2026, 12, 7)))
        self.assertTrue(es.in_window(doc, date(2026, 12, 14)))
        self.assertFalse(es.in_window(doc, date(2026, 12, 15)))

    def test_today_is_read_in_los_angeles(self):
        self.assertEqual(es.TIMEZONE, "America/Los_Angeles")
        self.assertEqual(es.today(), la_today())
        # 03:00 UTC on Dec 15 is still Dec 14 in Los Angeles.
        utc = datetime(2026, 12, 15, 3, 0, tzinfo=ZoneInfo("UTC"))
        self.assertEqual(es.today(utc), date(2026, 12, 14))

    def test_with_no_date_it_reads_today(self):
        self.assertTrue(es.in_window(declaration(start=-1, end=1)))
        self.assertFalse(es.in_window(declaration(start=2, end=4)))
        self.assertFalse(es.in_window(declaration(start=-4, end=-2)))


class HeldFirstTest(unittest.TestCase):
    """`effort_held` is checked before the sweep, so no declaration — even one
    that slipped past the checks — can sweep a held role."""

    def test_a_held_role_is_never_swept_by_a_declaration_naming_it(self):
        doc = declaration(cohorts=list(REFUSED) + COHORTS)
        model = mf.LADDERS["workhorse"][0]
        self.assertIn(model, mf.EFFORT)
        for role in HELD_ROLES:
            for n in range(1, 41):
                with self.subTest(role=role, card=n):
                    level, source, line = es.decide(
                        doc, f"DRE-{n}", role, model, selector=mf)
                    self.assertEqual((level, source), ("high", "held"))
                    m = SWEEP_LINE.match(line)
                    self.assertEqual((m["cohort"], m["arm"], m["level"], m["window"]),
                                     ("none", "none", "none", "open"))


# --------------------------------------------------------------------------- #
# The CLI, run the way the workflows run it                                   #
# --------------------------------------------------------------------------- #

class _ProductCase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.product = product_layout(Path(cls._tmp.name) / "product")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        write_declaration(self.product, declaration())
        # The product repo's own declaration: a different level, and no open
        # window — it must never be read.
        write_declaration(self.product, declaration(start=-40, end=-30, level="max"),
                          own=True)


class SweepSelectTest(_ProductCase):

    def test_a_swept_card_writes_the_declared_level_and_a_held_card_its_own(self):
        for cohort in COHORTS:
            agent = AGENT_OF[cohort]
            swept, held = card_on(cohort, "swept"), card_on(cohort, "held")
            with self.subTest(agent=agent, arm="swept"):
                out, level, err = select(self.product, agent, swept)
                self.assertEqual(level, LEVEL)
                m = parsed_sweep(err)
                self.assertEqual((m["card"], m["cohort"], m["arm"], m["level"],
                                  m["model"], m["window"]),
                                 (swept, cohort, "swept", LEVEL, out.strip(), "open"))
                e = parsed_effort(err)
                self.assertEqual((e["level"], e["source"]), (LEVEL, "sweep"))
            with self.subTest(agent=agent, arm="held"):
                out, level, err = select(self.product, agent, held)
                self.assertEqual(level, OWN[cohort])
                m = parsed_sweep(err)
                self.assertEqual((m["card"], m["cohort"], m["arm"], m["level"],
                                  m["window"]),
                                 (held, cohort, "held", OWN[cohort], "open"))
                self.assertNotEqual(parsed_effort(err)["source"], "sweep")

    def test_every_run_on_one_card_gets_the_same_level(self):
        card = card_on("workhorse", "swept")
        agents = [a for a in PLAIN if GROUP_OF[a] == "workhorse"]
        self.assertGreater(len(agents), 1, "guard: several agents share the group")
        levels = {select(self.product, agent, card)[1] for agent in agents}
        self.assertEqual(levels, {LEVEL})

    def test_the_declaration_beside_the_script_is_read_and_the_product_repos_is_not(self):
        card = card_on("workhorse", "swept")
        # Guard: the product repo's own declaration is there, and closed.
        own = json.loads((self.product / "config" / "effort-sweep.json").read_text())
        self.assertEqual(own["level"], "max")
        self.assertFalse(es.in_window(own, la_today()))
        out, level, err = select(self.product, BUILDER, card)
        self.assertEqual(level, LEVEL)
        self.assertEqual(parsed_sweep(err)["window"], "open")
        # And with the checkout's declaration gone, the product repo's is not
        # picked up in its place: no sweep line at all.
        write_declaration(self.product, None)
        out, level, err = select(self.product, BUILDER, card)
        self.assertEqual(level, OWN["workhorse"])
        self.assertEqual(sweep_lines(err), [])

    def test_a_lower_case_card_is_the_same_card(self):
        card = card_on("workhorse", "swept")
        out, level, err = select(self.product, BUILDER, card.lower())
        self.assertEqual(level, LEVEL)
        self.assertEqual(parsed_sweep(err)["card"], card)

    def test_the_held_roles_write_high_on_every_card(self):
        cards = [f"DRE-{n}" for n in range(1, 9)]
        # The contract's declaration: their cohorts are not swept.
        for role in HELD_ROLES:
            for card in cards:
                with self.subTest(role=role, card=card):
                    out, level, err = select(self.product, role, card)
                    self.assertEqual(level, "high")
                    m = parsed_sweep(err)
                    self.assertEqual((m["cohort"], m["arm"], m["level"], m["window"]),
                                     ("none", "none", "none", "open"))
                    self.assertEqual(parsed_effort(err)["source"], "held")
        # A fixture that tries to name them is refused, so it sweeps nothing.
        write_declaration(self.product, declaration(cohorts=COHORTS + list(REFUSED)))
        for role in HELD_ROLES:
            for card in cards:
                with self.subTest(role=role, card=card, fixture="naming them"):
                    out, level, err = select(self.product, role, card)
                    self.assertEqual(level, "high")
                    self.assertEqual(sweep_lines(err), [])

    def test_a_refused_declaration_sweeps_nothing_and_says_why(self):
        write_declaration(self.product, declaration(cohorts=["workhorse", "planner"]))
        out, level, err = select(self.product, BUILDER, card_on("workhorse", "swept"))
        self.assertEqual(level, OWN["workhorse"])
        self.assertEqual(sweep_lines(err), [])
        self.assertIn("'planner'", err)
        self.assertRegex(out.strip(), r"^[a-z0-9-]+$")

    def test_no_declaration_and_no_card_change_nothing(self):
        card = card_on("workhorse", "swept")
        out, level, err = select(self.product, BUILDER)
        self.assertEqual(level, OWN["workhorse"])
        self.assertEqual(sweep_lines(err), [])
        self.assertNotEqual(parsed_effort(err)["source"], "sweep")
        write_declaration(self.product, None)
        out, level, err = select(self.product, BUILDER, card)
        self.assertEqual(level, OWN["workhorse"])
        self.assertEqual(sweep_lines(err), [])
        self.assertNotEqual(parsed_effort(err)["source"], "sweep")

    def test_outside_the_window_the_level_is_its_own_and_the_line_says_closed(self):
        for cohort in COHORTS:
            agent, card = AGENT_OF[cohort], card_on(cohort, "swept")
            for name, (start, end) in (("before from", (3, 9)),
                                       ("after until", (-9, -3))):
                with self.subTest(agent=agent, window=name):
                    write_declaration(self.product, declaration(start=start, end=end))
                    out, level, err = select(self.product, agent, card)
                    self.assertEqual(level, OWN[cohort])
                    m = parsed_sweep(err)
                    self.assertEqual((m["card"], m["cohort"], m["arm"], m["level"],
                                      m["window"]),
                                     (card, cohort, "none", "none", "closed"))
                    self.assertNotEqual(parsed_effort(err)["source"], "sweep")

    def test_a_model_with_no_effort_entry_writes_no_level_on_either_arm(self):
        walk = DEFAULTS["ladders"]["workhorse"]
        bare = next(m for m in walk if m not in DEFAULTS["effort"])
        above = walk[:walk.index(bare)]
        available = {m: m not in above for m in walk}
        for arm in ("swept", "held"):
            card = card_on("workhorse", arm)
            with self.subTest(arm=arm):
                out, level, err = select(self.product, BUILDER, card,
                                         available=available)
                self.assertEqual(out.strip(), bare)
                self.assertEqual(level, "")
                m = parsed_sweep(err)
                self.assertEqual((m["cohort"], m["arm"], m["level"], m["model"],
                                  m["window"]),
                                 ("workhorse", arm, "none", bare, "open"))

    def test_the_lines_fields_and_order_and_stdout_is_the_model_only(self):
        cohort = COHORTS[-1]
        card = card_on(cohort, "swept")
        out, level, err = select(self.product, AGENT_OF[cohort], card)
        self.assertEqual(out.splitlines(), [out.strip()])
        self.assertRegex(out.strip(), r"^[a-z0-9-]+$")
        self.assertNotIn("effort-sweep:", out)
        line = sweep_lines(err)[0]
        self.assertEqual([part.split("=")[0] for part in line.split()[1:]],
                         ["card", "cohort", "arm", "level", "model", "window"])
        self.assertTrue(line.split()[-1].startswith("window="))
        lines = err.splitlines()
        effort_at = next(i for i, ln in enumerate(lines) if ln.startswith("effort-level:"))
        self.assertGreater(lines.index(line), effort_at)

    def test_the_line_is_printed_with_a_card_and_no_effort_file(self):
        card = card_on("workhorse", "swept")
        out, _, err = select(self.product, BUILDER, card, effort=False)
        m = parsed_sweep(err)
        self.assertEqual((m["arm"], m["level"]), ("swept", LEVEL))


class NoSweepModuleTest(unittest.TestCase):
    """The console keeps a copy of `model_fallback.py` alone: a checkout with
    no `effort_sweep.py` beside it selects exactly as if there were no
    sweep."""

    def test_select_without_the_module_writes_its_own_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            product = product_layout(Path(tmp) / "product", with_sweep_module=False)
            write_declaration(product, declaration())
            card = card_on("workhorse", "swept")
            out, level, err = select(product, BUILDER, card)
        self.assertEqual(level, OWN["workhorse"])
        self.assertEqual(sweep_lines(err), [])
        self.assertEqual(parsed_effort(err)["source"], "group")

    def test_the_module_is_imported_only_inside_the_card_path(self):
        import ast

        tree = ast.parse((ROOT / "scripts" / "model_fallback.py").read_text())
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = {a.name for n in top for a in n.names}
        names |= {n.module for n in top if isinstance(n, ast.ImportFrom)}
        self.assertNotIn("effort_sweep", names)


class SweepReachTest(unittest.TestCase):

    def test_proof_reach_declares_the_tag(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
        tags = {e["tag"]: e for e in doc["log_lines"]}
        self.assertIn(es.SWEEP_TAG, tags)
        entry = tags[es.SWEEP_TAG]
        self.assertEqual(entry["printed_by"], "scripts/model_fallback.py")
        self.assertIn("effort_sweep.SWEEP_TAG", entry["when"])
        self.assertIn("--card", entry["when"])
        self.assertIn(es.SWEEP_TAG, (ROOT / entry["printed_by"]).read_text())


if __name__ == "__main__":
    unittest.main()
