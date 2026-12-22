"""Every run asks for the effort level `config/models.yaml` declares for the
model it runs on, and none for a model it declares nothing for (DRE-4836).

What this pins shut
-------------------
Opus 5.5 defaults to effort `medium`, one level BELOW Claude Opus 5's `high`.
So the adoption is not just a ladder edit: a fleet that swapped the id and said
nothing about effort would think one level less on every card, on every repo,
with nothing in any log saying so. The CEO's decision of 2026-09-24 is "we
should be using the new opus 5.5 models on high effort" — the level is set
EXPLICITLY, never left to the model's default and never left to the harness's.

The shape, mirroring how the model id itself is handled (DRE-2316): the level
is DATA in `config/models.yaml`, one `effort:` entry per model that needs one;
`model_fallback.py` is the one reader; every workflow step that chooses a model
also emits the `--effort` argument for it, and every `claude_args` block that
passes `--model` passes that argument beside it. A model with no declared
effort gets no argument at all — the adoption changes Opus 5.5 and nothing
else.

Which model leads which ladder, and which level each declares, is the
console's to change (DRE-6862). So the rule — the effort written is the one
`effort:` declares for the model chosen, and empty for a model with no entry —
is proved on the frozen fixture (`tests/model_fixture.py`) and its CLI: the
selector of a tree built with `regenerate=False` answers from the frozen home
document (DRE-6990), every expected id is read off that document's groups, and
every level off the frozen `effort:` block, a code-side fact. What still reads
the committed file is what must hold for any saved state.
"""

import copy
import glob
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "models.yaml"
PRICES = ROOT / "config" / "model-prices.yaml"
WORKFLOWS = sorted(glob.glob(str(ROOT / ".github" / "workflows" / "*.yml")))

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import model_fallback as mf  # noqa: E402
import model_fixture  # noqa: E402

# The frozen config every rule test reads its levels off, and the frozen
# document every rule test reads its expected rungs off.
FIXTURE = model_fixture.fixture_config()
HOME = model_fixture.fixture_home()

# The ids the declared prices of config/model-prices.yaml, which the console
# never writes, are pinned for (PriceTest), read off the frozen document by
# their place: the Builders' top and the Opus below it it took over from
# (DRE-4836), and the Reviewers' top and the Sonnet below it (DRE-5116).
# `test_the_document_holds_the_two_adoptions` pins that shape.
OPUS55, OPUS = model_fixture.ladder(HOME, "workhorse")[:2]
SONNET55, SONNET5 = model_fixture.ladder(HOME, "advisory")[:2]

# The selector loaded from a throwaway tree of the frozen files, on the frozen
# document, and that tree — set by setUpModule.
fx = None
FIXTURE_CLI = None
TREE = None
_TREE = None


def setUpModule():
    global fx, FIXTURE_CLI, TREE, _TREE
    _TREE = tempfile.TemporaryDirectory()
    TREE = model_fixture.fixture_tree(Path(_TREE.name) / "tree", regenerate=False)
    fx = model_fixture.fixture_module(TREE, doc=HOME)
    FIXTURE_CLI = TREE / "scripts" / "model_fallback.py"


def tearDownModule():
    _TREE.cleanup()


def _canonical() -> dict:
    return yaml.safe_load(CONFIG.read_text())


def _walk(role: str) -> list:
    """The rungs `role` walks in the frozen document: its group's models."""
    return model_fixture.ladder(HOME, HOME["agents"][role])


def _fixture_rungs() -> set:
    return {m for group in HOME["groups"] for m in model_fixture.ladder(HOME, group)}


class LadderTest(unittest.TestCase):
    """What must hold for the committed file whatever the console saved."""

    def test_the_canonical_config_still_validates(self):
        self.assertEqual(mf.policy_errors(_canonical()), [])

    def test_the_generated_mirror_carries_the_declared_levels(self):
        # The degrade path is the whole point of the mirror: a checkout whose
        # YAML will not parse still runs the ladders — and must still ask for
        # the level, or the fall-back-to-literal path silently drops to medium.
        # The literal is read through its one accessor, never by its name.
        self.assertEqual(mf.code_defaults()["effort"], _canonical()["effort"])

    def test_every_retired_and_excluded_id_names_a_reason(self):
        # The file's own style: keeping an id out is a decision, and the
        # decision carries its justification beside it. The file carries no
        # ladder since DRE-6983; these two lists are what it still names.
        cfg = _canonical()
        for name in ("retired", "excluded"):
            for entry in cfg[name]:
                self.assertTrue(
                    str(entry.get("reason") or "").strip(),
                    f"{name}: {entry.get('model')} has no reason",
                )


class PriceTest(unittest.TestCase):
    """The declared price — what "no dearer" is read from (DRE-3895)."""

    def test_the_document_holds_the_two_adoptions(self):
        # Guard: each pair is a newer id of the same family over the one it
        # replaced, and the newer Opus is the one the effort rule is about.
        self.assertTrue(OPUS55.startswith(OPUS + "-"), (OPUS55, OPUS))
        self.assertTrue(SONNET55.startswith(SONNET5 + "-"), (SONNET55, SONNET5))
        self.assertIn(OPUS55, FIXTURE["effort"])

    def test_opus_5_5_is_declared_at_4_and_20(self):
        prices = yaml.safe_load(PRICES.read_text())["prices"]
        self.assertIn(OPUS55, prices, "an id with no price can never be adopted")
        entry = prices[OPUS55]
        self.assertEqual(float(entry["input"]), 4.00)
        self.assertEqual(float(entry["output"]), 20.00)
        self.assertTrue(str(entry.get("source") or "").startswith("http"))
        self.assertTrue(entry.get("declared"), "a figure needs the date a human wrote it")

    def test_sonnet_5_5_is_declared_at_the_price_of_sonnet_5(self):
        # DRE-5116's adoption rests on this: the same price on both sides.
        prices = yaml.safe_load(PRICES.read_text())["prices"]
        self.assertIn(SONNET55, prices, "an id with no price can never be adopted")
        entry = prices[SONNET55]
        self.assertEqual(float(entry["input"]), 2.00)
        self.assertEqual(float(entry["output"]), 10.00)
        self.assertTrue(str(entry.get("source") or "").startswith("http"))
        self.assertTrue(entry.get("declared"))
        new, old = mf.declared_prices()[SONNET55], mf.declared_prices()[SONNET5]
        self.assertLessEqual(new["input"], old["input"])
        self.assertLessEqual(new["output"], old["output"])

    def test_opus_5_5_is_no_dearer_than_the_opus_5_it_replaces(self):
        # The whole adoption rule in one assertion: same family, newer, and at
        # or below the rung it takes over on BOTH sides.
        prices = mf.declared_prices()
        new, old = prices[OPUS55], prices[OPUS]
        self.assertLessEqual(new["input"], old["input"])
        self.assertLessEqual(new["output"], old["output"])


class DeclaredEffortTest(unittest.TestCase):
    """The level itself: data in the config, one reader — proved on the
    frozen fixture, every level read off its `effort:` block."""

    def test_the_fixture_declares_a_level_and_leaves_a_rung_without_one(self):
        # Guard: both halves of the rule below need a case to run on.
        self.assertTrue(FIXTURE.get("effort"), "the fixture declares no effort")
        self.assertTrue(_fixture_rungs() - set(FIXTURE["effort"]))

    def test_effort_for_reads_the_declared_level_of_every_model(self):
        for model, level in FIXTURE["effort"].items():
            with self.subTest(model=model):
                self.assertEqual(fx.effort_for(model), level)

    def test_a_model_with_no_declared_effort_gets_no_argument(self):
        # The adoption changes Opus 5.5 and nothing else: every other model
        # keeps whatever the harness would have used, so nobody's spend moves
        # on a card this one was not about.
        for model in sorted(_fixture_rungs() - set(FIXTURE["effort"])):
            with self.subTest(model=model):
                self.assertIsNone(fx.effort_for(model))

    def test_an_unknown_level_is_refused(self):
        cfg = copy.deepcopy(FIXTURE)
        cfg["effort"] = {_walk("engineer")[0]: "maximum-effort"}
        errors = fx.policy_errors(cfg)
        self.assertTrue(any("maximum-effort" in e for e in errors), errors)

    def test_an_effort_entry_for_a_model_nothing_runs_is_refused(self):
        # A level declared for an id no ladder names is a level nothing applies
        # — and the likeliest cause is a typo in the id the fleet is meant to
        # be running at `high`.
        typo = OPUS55 + "5"  # one keystroke off the id the fleet runs at high
        self.assertNotIn(typo, _fixture_rungs())
        cfg = copy.deepcopy(FIXTURE)
        cfg["effort"] = dict(cfg.get("effort") or {}, **{typo: "high"})
        errors = fx.policy_errors(cfg)
        self.assertTrue(any(typo in e for e in errors), errors)


class SelectorCliTest(unittest.TestCase):
    """The CLI the workflows actually call, run in the fixture tree."""

    def _run(self, *args, available=None):
        env = model_fixture.home_env(TREE, HOME, BUREAU_FAKE_AVAILABLE=available or {})
        proc = subprocess.run(
            [sys.executable, str(FIXTURE_CLI), *args],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def _select_down_to(self, role, rung, path):
        """`select <role> --effort-file <path>` with every rung above `rung`
        on its walk unavailable, so the walk lands on `rung`."""
        walk = _walk(role)
        above = walk[:walk.index(rung)]
        return self._run(
            "select", role, "--effort-file", str(path),
            available={m: m not in above for m in walk},
        )

    def test_effort_command_prints_the_level(self):
        for model, level in FIXTURE["effort"].items():
            with self.subTest(model=model):
                self.assertEqual(self._run("effort", model), level)

    def test_effort_command_prints_nothing_for_an_undeclared_model(self):
        # Empty, exit 0 — the shell writes `effort_arg=` and the step passes no
        # argument, which is how a model with no declared level stays untouched.
        for model in sorted(_fixture_rungs() - set(FIXTURE["effort"])):
            with self.subTest(model=model):
                self.assertEqual(self._run("effort", model), "")
        self.assertEqual(self._run("effort", "claude-who"), "")

    def test_select_writes_the_effort_of_the_model_it_chose(self):
        declared = [m for m in _walk("engineer") if m in FIXTURE["effort"]]
        self.assertTrue(declared, "no rung of the walk declares a level")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "effort.txt"
            model = self._select_down_to("engineer", declared[0], path)
            self.assertEqual(model, declared[0])
            self.assertEqual(path.read_text().strip(), FIXTURE["effort"][declared[0]])

    def test_select_writes_an_empty_effort_when_it_fell_to_another_rung(self):
        # The fall is the case that matters: the run lands on a rung that
        # declares no level, below one that does, and it must NOT inherit the
        # level of anything above it.
        walk = _walk("engineer")
        bare = [
            m for i, m in enumerate(walk)
            if m not in FIXTURE["effort"]
            and any(above in FIXTURE["effort"] for above in walk[:i])
        ]
        self.assertTrue(bare, "no undeclared rung sits below a declared one")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "effort.txt"
            model = self._select_down_to("engineer", bare[0], path)
            self.assertEqual(model, bare[0])
            self.assertEqual(path.read_text().strip(), "")


# --------------------------------------------------------------------------- #
# The level per group (DRE-9756)                                               #
# --------------------------------------------------------------------------- #

# The contract every later card of DRE-9621 reads: the three code-side facts,
# with every level left where it was (`high`), so no run's level moved when it
# merged.
#
# One level has moved since: the Builders' group runs at `medium`, the CEO's
# answer to question 1 on epic DRE-11829 (DRE-11848, 2026-12-21). Every other
# level is still where DRE-9756 left it.
CONTRACT = {
    "effort_groups": {"workhorse": "medium", "advisory": "high",
                      "judgement": "high", "proof": "high"},
    "effort_agents": {"medic": "high", "verifier": "high"},
    "effort_held": ["planner", "critic", "plan-critic-pre", "plan-critic-post"],
}
HELD = tuple(CONTRACT["effort_held"])

# A spread of levels, one per group and a different one per agent entry, so a
# level written for an agent says which of the five steps answered it.
SPREAD = {
    "effort_groups": {"workhorse": "low", "advisory": "medium",
                      "judgement": "xhigh", "proof": "max"},
    "effort_agents": {"medic": "low", "verifier": "xhigh"},
    "effort_held": list(HELD),
}

EFFORT_LINE = re.compile(
    r"^effort-level: agent=(?P<agent>\S+) group=(?P<group>\S+) "
    r"model=(?P<model>\S+) level=(?P<level>\S+) source=(?P<source>\S+)$")


def _no_home_env(**extra) -> dict:
    """This environment with no home named, so a tree's selector answers from
    its own defaults in the code, and every model up without a network call."""
    import json
    import os

    env = {k: v for k, v in os.environ.items()
           if k not in ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")}
    env["BUREAU_FAKE_AVAILABLE"] = json.dumps(extra.pop("available", {}))
    env.update(extra)
    return env


def _tree_with(dest: Path, blocks: dict) -> Path:
    """A fixture tree whose models.yaml is the frozen file with `blocks`
    written after it — the frozen file declares none of the three."""
    tree = model_fixture.fixture_tree(dest, regenerate=False)
    path = tree / "config" / "models.yaml"
    path.write_text(path.read_text().rstrip("\n") + "\n\n"
                    + yaml.safe_dump(blocks, sort_keys=False))
    return tree


def _select(tree: Path, agent: str, available=None):
    """`select <agent> --effort-file` in `tree` with no home: (model, the
    level written, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "effort.txt"
        proc = subprocess.run(
            [sys.executable, str(tree / "scripts" / "model_fallback.py"),
             "select", agent, "--effort-file", str(path)],
            capture_output=True, text=True, env=_no_home_env(available=available or {}),
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr
        assert "REFUSING" not in proc.stderr, proc.stderr
        return proc.stdout, path.read_text().strip(), proc.stderr


class EffortGroupsContractTest(unittest.TestCase):
    """The three keys, declared in the file and the code, and carried."""

    def test_the_file_declares_the_contract(self):
        raw = _canonical()
        for key, value in CONTRACT.items():
            with self.subTest(key=key):
                self.assertEqual(raw.get(key), value)

    def test_the_defaults_in_the_code_declare_the_contract(self):
        # Read through the literal's one accessor, never by its name; the
        # literal itself is held to the file key by key in
        # tests/test_model_fallback.py (CodeDefaultsTest).
        for key, value in CONTRACT.items():
            with self.subTest(key=key):
                self.assertEqual(mf.code_defaults().get(key), value)

    def test_every_road_into_config_carries_the_three_keys(self):
        # `_normalize_config` builds its result key by key: a key it does not
        # name reaches CONFIG from neither the file nor the defaults.
        for name, config in (("CONFIG", mf.CONFIG),
                             ("code_defaults()", mf.code_defaults()),
                             ("_load_code_side()", mf._load_code_side())):
            for key, value in CONTRACT.items():
                with self.subTest(source=name, key=key):
                    self.assertEqual(config.get(key), value)

    def test_a_level_is_stripped_and_lower_cased(self):
        raw = _canonical()
        raw["effort_groups"]["advisory"] = " Medium "
        raw["effort_agents"]["medic"] = "LOW"
        cfg = mf._normalize_config(raw)
        self.assertEqual(cfg["effort_groups"]["advisory"], "medium")
        self.assertEqual(cfg["effort_agents"]["medic"], "low")
        self.assertEqual(mf.policy_errors(raw), [])

    def test_a_group_level_outside_the_set_reaches_the_policy_and_is_refused(self):
        raw = _canonical()
        raw["effort_groups"]["advisory"] = "extreme"
        self.assertEqual(mf._normalize_config(raw)["effort_groups"]["advisory"], "extreme")
        errors = mf.policy_errors(raw)
        self.assertTrue(any(e.startswith("effort_groups.advisory:") and "extreme" in e
                            for e in errors), errors)

    def test_a_level_of_the_wrong_kind_is_kept_as_written_and_refused(self):
        raw = _canonical()
        raw["effort_groups"]["proof"] = 3
        self.assertEqual(mf._normalize_config(raw)["effort_groups"]["proof"], 3)
        errors = mf.policy_errors(raw)
        self.assertTrue(any(e.startswith("effort_groups.proof:") for e in errors), errors)

    def test_the_frozen_file_that_declares_none_of_them_still_validates(self):
        # A missing key is tolerated: the frozen fixture predates all three.
        for key in CONTRACT:
            self.assertNotIn(key, FIXTURE)
        self.assertEqual(mf.policy_errors(FIXTURE), [])


class EffortGroupsPolicyTest(unittest.TestCase):
    """Every refusal names the key it is about."""

    def _errors(self, edit) -> list:
        raw = _canonical()
        edit(raw)
        return mf.policy_errors(raw)

    def _assert_refused(self, prefix, edit, *words):
        errors = self._errors(edit)
        hits = [e for e in errors if e.startswith(prefix)]
        self.assertTrue(hits, errors)
        for word in words:
            self.assertTrue(any(word in e for e in hits), (word, hits))

    def test_the_committed_file_validates(self):
        self.assertEqual(mf.policy_errors(_canonical()), [])

    def test_a_group_level_outside_the_set_is_refused(self):
        self._assert_refused(
            "effort_groups.workhorse:",
            lambda raw: raw["effort_groups"].update(workhorse="turbo"), "'turbo'")

    def test_an_agent_level_outside_the_set_is_refused(self):
        self._assert_refused(
            "effort_agents.medic:",
            lambda raw: raw["effort_agents"].update(medic="turbo"), "'turbo'")

    def test_a_held_entry_that_is_not_a_name_is_refused(self):
        self._assert_refused(
            "effort_held:",
            lambda raw: raw["effort_held"].append({"critic": "low"}))

    def test_a_held_entry_the_defaults_do_not_name_is_refused(self):
        # The typo `effort_agents` refuses is refused here too.
        self._assert_refused(
            "effort_held.plan-critic:",
            lambda raw: raw["effort_held"].append("plan-critic"), "agent")

    def test_a_group_the_defaults_do_not_name_is_refused(self):
        self._assert_refused(
            "effort_groups.builders:",
            lambda raw: raw["effort_groups"].update(builders="high"), "group")

    def test_an_agent_the_defaults_do_not_name_is_refused(self):
        self._assert_refused(
            "effort_agents.medik:",
            lambda raw: raw["effort_agents"].update(medik="high"), "agent")

    def test_an_effort_held_missing_any_held_role_is_refused_naming_it(self):
        for role in HELD:
            with self.subTest(role=role):
                self._assert_refused(
                    "effort_held:",
                    lambda raw, role=role: raw["effort_held"].remove(role),
                    repr(role))

    def test_an_effort_held_that_is_not_a_list_is_refused(self):
        self._assert_refused(
            "effort_held:", lambda raw: raw.update(effort_held="planner"))

    def test_a_block_that_is_not_a_mapping_is_refused(self):
        for key in ("effort_groups", "effort_agents"):
            with self.subTest(key=key):
                self._assert_refused(
                    f"{key}:", lambda raw, key=key: raw.update({key: ["high"]}))

    def test_a_held_role_in_effort_agents_is_refused(self):
        for role in HELD:
            with self.subTest(role=role):
                self._assert_refused(
                    f"effort_agents.{role}:",
                    lambda raw, role=role: raw["effort_agents"].update({role: "high"}),
                    "effort_held")


class EffortGroupsResolutionTest(unittest.TestCase):
    """`effort_for(model, role)` and `select <agent> --effort-file`, in trees
    whose models.yaml spreads the levels so each answer says where it came
    from. With no home, the choices are the tree's own defaults in the code."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        base = Path(cls._tmp.name)
        cls.spread = _tree_with(base / "spread", SPREAD)
        moved = copy.deepcopy(SPREAD)
        moved["effort_groups"]["workhorse"] = "medium"
        cls.moved = _tree_with(base / "moved", moved)
        lowered = copy.deepcopy(CONTRACT)
        lowered["effort_groups"].update(judgement="medium", advisory="medium")
        cls.lowered = _tree_with(base / "lowered", lowered)
        cls.sfx = model_fixture.fixture_module(cls.spread)
        cls.lfx = model_fixture.fixture_module(cls.lowered)
        cls.agents = list(cls.sfx.code_defaults()["agents"])

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _expected(self, blocks, agent) -> str:
        if agent in HELD:
            return "high"
        if agent in blocks["effort_agents"]:
            return blocks["effort_agents"][agent]
        return blocks["effort_groups"][self.sfx.kind_for(agent)]

    def test_the_trees_load_their_blocks(self):
        for key, value in SPREAD.items():
            self.assertEqual(self.sfx.CONFIG[key], value)

    def test_every_agent_of_the_defaults_writes_its_level(self):
        groups = set()
        for agent in self.agents:
            with self.subTest(agent=agent):
                model, level, _ = _select(self.spread, agent)
                self.assertIn(model.strip(), self.sfx.EFFORT, "guard: a declared rung")
                self.assertEqual(level, self._expected(SPREAD, agent))
                groups.add(self.sfx.kind_for(agent))
        # Guard: the agents reach every group the defaults name.
        self.assertEqual(groups, set(SPREAD["effort_groups"]))

    def test_moving_one_groups_level_moves_only_that_groups_agents(self):
        moved = {a for a in self.agents
                 if _select(self.spread, a)[1] != _select(self.moved, a)[1]}
        expected = {a for a in self.agents
                    if a not in HELD and a not in SPREAD["effort_agents"]
                    and self.sfx.kind_for(a) == "workhorse"}
        self.assertTrue(expected)
        self.assertEqual(moved, expected)

    def test_the_held_roles_stay_high_when_their_groups_are_medium(self):
        for role in HELD:
            with self.subTest(role=role):
                model, level, _ = _select(self.lowered, role)
                self.assertEqual(level, "high")
                self.assertEqual(self.lfx.effort_for(model.strip(), role), "high")
        # Guard: both groups really are `medium` in this tree.
        self.assertEqual(self.lfx.CONFIG["effort_groups"]["judgement"], "medium")
        self.assertEqual(self.lfx.CONFIG["effort_groups"]["advisory"], "medium")

    def test_an_unheld_agent_of_a_lowered_group_takes_its_groups_level(self):
        # No agent of the defaults is unheld in `judgement` and runs there (a
        # session agent's group selects nothing), so the in-process reader is
        # asked for a role `kind_for` places there.
        declared = next(iter(self.lfx.EFFORT))
        self.lfx.AGENT_KINDS["test-judge"] = "judgement"
        try:
            self.assertEqual(self.lfx.effort_for(declared, "test-judge"), "medium")
            self.assertEqual(self.lfx.effort_for(declared, "planner"), "high")
        finally:
            del self.lfx.AGENT_KINDS["test-judge"]

    def test_a_model_with_no_effort_entry_gets_no_level_whatever_its_group_says(self):
        bare = [m for m in self.sfx.LADDERS["workhorse"] if m not in self.sfx.EFFORT]
        self.assertTrue(bare)
        for role in ("engineer", "planner", "medic", None):
            with self.subTest(role=role):
                self.assertIsNone(self.sfx.effort_for(bare[0], role))
        # Through the CLI: the walk falls to the bare rung.
        walk = self.sfx.LADDERS["workhorse"]
        above = walk[:walk.index(bare[0])]
        model, level, err = _select(self.spread, "engineer",
                                    available={m: m not in above for m in walk})
        self.assertEqual(model.strip(), bare[0])
        self.assertEqual(level, "")
        line = [m for m in map(EFFORT_LINE.match, err.splitlines()) if m]
        self.assertEqual(len(line), 1, err)
        self.assertEqual((line[0]["level"], line[0]["source"]), ("none", "none"))

    def test_with_no_role_it_answers_as_before(self):
        for model, level in self.sfx.EFFORT.items():
            with self.subTest(model=model):
                self.assertEqual(self.sfx.effort_for(model), level)
                self.assertEqual(self.lfx.effort_for(model), level)
        self.assertIsNone(self.sfx.effort_for("claude-who"))

    def test_a_group_absent_from_effort_groups_takes_the_models_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = _tree_with(Path(tmp) / "t", {
                "effort_groups": {"workhorse": "low"},
                "effort_agents": {},
                "effort_held": list(HELD),
            })
            fx_ = model_fixture.fixture_module(tree)
            model = fx_.LADDERS["proof"][0]
            self.assertEqual(fx_.effort_for(model, "proof"), fx_.EFFORT[model])
            _, level, err = _select(tree, "proof")
        self.assertEqual(level, fx_.EFFORT[model])
        self.assertIn("source=model", err)

    def test_select_prints_the_effort_level_line_and_stdout_is_the_model_only(self):
        self.assertEqual(mf.EFFORT_LEVEL_TAG, "effort-level:")
        for agent, source in (("engineer", "group"), ("medic", "agent"),
                              ("critic", "held"), ("proof", "group")):
            with self.subTest(agent=agent):
                out, level, err = _select(self.spread, agent)
                self.assertEqual(out.splitlines(), [out.strip()])
                self.assertRegex(out.strip(), r"^[a-z0-9-]+$")
                lines = [ln for ln in err.splitlines()
                         if ln.startswith(mf.EFFORT_LEVEL_TAG)]
                self.assertEqual(len(lines), 1, err)
                m = EFFORT_LINE.match(lines[0])
                self.assertTrue(m, lines[0])
                self.assertEqual(
                    (m["agent"], m["group"], m["model"], m["level"], m["source"]),
                    (agent, self.sfx.kind_for(agent), out.strip(), level, source))
                self.assertNotIn(mf.EFFORT_LEVEL_TAG, out)


# --------------------------------------------------------------------------- #
# Claude Opus 5.6, priced before any ladder names it (DRE-11848)               #
# --------------------------------------------------------------------------- #

def _catalog_id(display_name: str):
    """The id the committed catalog snapshot, models.json, gives the model
    Anthropic names `display_name` — read off that document, never spelled
    here (DRE-6990: this file reads every model id off a document)."""
    import json

    doc = json.loads((ROOT / "models.json").read_text())
    ids = [m["id"] for m in doc["models"] if m.get("display_name") == display_name]
    return ids[0] if len(ids) == 1 else None


# The id read off Anthropic's models page on 2026-12-22 and recorded in
# models.json. The adoption writes it into the home; no ladder of the defaults
# in the code names it yet (DRE-11856 moves them), so its `effort` entry is
# accepted on its declared price.
OPUS56 = _catalog_id("Claude Opus 5.6")

# Who runs at what on Opus 5.6, and which of `effort_resolution`'s steps
# decides it — the table of the CEO's answers on DRE-11829 (answer A of each
# of the three questions; docs/opus-5-6-model-record.md).
OPUS56_SOURCES = {
    "engineer": "group", "frontend": "group", "devops": "group",
    "database-architect": "group", "fixer": "group", "repairer": "group",
    "planner": "held", "critic": "held",
    "plan-critic-pre": "held", "plan-critic-post": "held",
    "verifier": "agent", "medic": "agent",
    "proof": "group",
}
BUILDERS = ("engineer", "frontend", "devops", "database-architect", "fixer",
            "repairer")

# The levels the CEO's answers set, and only those: answer A of question 1
# puts the Builders' group at `medium`, and answer A of question 2 keeps the
# planner, the critic and both plan critics held at `high`. Every other row of
# the table — the verifier, the medic and proof — is a level the effort sweep's
# DRE-9766 may set, so it is read off config/models.yaml, never pinned here.
CEO_SET = {**{role: "medium" for role in BUILDERS},
           **{role: "high" for role in HELD}}


def _swept_level(raw: dict, role: str, source: str) -> str:
    """The level config/models.yaml holds for `role` at `source`."""
    if source == "agent":
        return raw["effort_agents"][role]
    return raw["effort_groups"][mf.kind_for(role)]


class Opus56EffortTest(unittest.TestCase):
    """Claude Opus 5.6's level, by role, read through the one resolver."""

    def test_the_file_and_the_code_give_opus_5_6_a_level(self):
        # Without this entry a run on Opus 5.6 passes no `--effort` at all, so
        # no group, agent or held level reaches it and it runs at the model's
        # own default, `medium` for every role.
        self.assertIsNotNone(OPUS56, "models.json records no Claude Opus 5.6")
        self.assertIn(OPUS56, _canonical()["effort"])
        self.assertIn(mf.code_defaults()["effort"].get(OPUS56), mf.EFFORT_LEVELS)
        self.assertIn(mf.EFFORT.get(OPUS56), mf.EFFORT_LEVELS)

    def test_the_table_covers_every_pipeline_role_of_the_defaults(self):
        # Guard: a role the table forgets is a level nobody checked.
        session = set(mf.code_defaults()["session_agents"])
        roles = set(mf.code_defaults()["agents"]) - session
        self.assertEqual(set(OPUS56_SOURCES), roles)

    def test_every_role_resolves_on_opus_5_6_from_the_tables_source(self):
        raw = _canonical()
        for role, source in OPUS56_SOURCES.items():
            with self.subTest(role=role):
                level, decided_by = mf.effort_resolution(OPUS56, role)
                self.assertEqual(decided_by, source)
                expected = CEO_SET.get(role) or _swept_level(raw, role, source)
                self.assertEqual(level, expected)

    def test_a_builder_that_falls_to_another_declared_model_runs_at_medium_too(self):
        # A group's level is not per model: under answer A of question 1 a
        # build that falls to Opus 5.5 or Sonnet 5.5 runs at `medium` as well,
        # as the comment above `effort:` says.
        # Every model `effort` names — Opus 5.6, Opus 5.5 and Sonnet 5.5 today.
        declared = list(_canonical()["effort"])
        opus55 = _catalog_id("Claude Opus 5.5")
        self.assertIsNotNone(opus55, "models.json records Claude Opus 5.5 by name")
        self.assertIn(opus55, declared)
        self.assertGreater(len(declared), 2, "guard: Sonnet 5.5 is declared too")
        for model in declared:
            for role in BUILDERS:
                with self.subTest(model=model, role=role):
                    self.assertEqual(mf.effort_resolution(model, role),
                                     ("medium", "group"))

    def test_a_priced_model_on_no_ladder_may_take_a_level(self):
        # The live home may run a priced model before the defaults in the code
        # name it, so its level is set before it runs (rule 9).
        raw = _canonical()
        raw["effort"]["claude-test-priced"] = "high"
        prices = dict(mf.declared_prices(),
                      **{"claude-test-priced": {"input": 1.0, "output": 5.0}})
        self.assertEqual(mf.policy_errors(raw, prices=prices), [])

    def test_an_unpriced_model_on_no_ladder_is_still_refused(self):
        # The typo the rule exists for: no ladder and no price names the id.
        typo = OPUS56 + "6"
        raw = _canonical()
        raw["effort"][typo] = "high"
        self.assertNotIn(typo, mf.declared_prices())
        errors = mf.policy_errors(raw, prices=mf.declared_prices())
        self.assertTrue(any(e.startswith(f"effort.{typo}:") for e in errors), errors)

    def test_the_trial_runs_opus_5_6_at_the_builders_level(self):
        # `model-trial.yml` looks the candidate's level up BY ID
        # (`model_fallback.py effort <model>`, which is `effort[model]`), and
        # "a trial run at a different level from the fleet's is not a trial of
        # what the fleet would run". The Builders are most of what the fleet
        # runs, so the id's own level is theirs — in the file, in the code,
        # and on the command the trial calls.
        raw, defaults = _canonical(), mf.code_defaults()
        self.assertEqual(raw["effort"][OPUS56], raw["effort_groups"]["workhorse"])
        self.assertEqual(defaults["effort"][OPUS56],
                         defaults["effort_groups"]["workhorse"])
        trial = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "model_fallback.py"), "effort", OPUS56],
            capture_output=True, text=True, timeout=120, check=True).stdout.strip()
        self.assertEqual(trial, mf.effort_for(OPUS56))
        for role in BUILDERS:
            with self.subTest(role=role):
                self.assertEqual(trial, mf.effort_resolution(OPUS56, role)[0])

    def test_the_dispatch_loader_leaves_the_price_half_of_rule_9_to_ci(self):
        # `_load_code_side` reads no price (DRE-6992), so it judges with every
        # id priced and an unpriced typo in `effort` passes it. What catches
        # the typo is the committed file judged on the declared prices
        # (LadderTest, and test_planning_capacity_fallback), which CI runs.
        typo = OPUS56 + "-typo"
        raw = _canonical()
        raw["effort"][typo] = "high"
        named = lambda errors: [e for e in errors if e.startswith(f"effort.{typo}:")]
        self.assertEqual(named(mf.policy_errors(raw, prices=mf._EveryIdPriced())), [])
        self.assertEqual(len(named(mf.policy_errors(raw, prices=mf.declared_prices()))), 1)
        self.assertEqual(mf.policy_errors(_canonical(), prices=mf.declared_prices()), [])
        # And the comments that say where the check lives say so.
        source = (ROOT / "scripts" / "model_fallback.py").read_text()
        self.assertNotIn("so the typo check still holds", source)
        self.assertNotIn("the price entry keeps the typo check",
                         (ROOT / "config" / "README.md").read_text())

    def test_opus_5_6_is_priced_from_anthropics_page_and_no_dearer_than_opus_5_5(self):
        prices = yaml.safe_load(PRICES.read_text())["prices"]
        self.assertIn(OPUS56, prices, "an id with no price can never be adopted")
        entry = prices[OPUS56]
        self.assertEqual(entry.get("source"),
                         "https://platform.claude.com/docs/en/about-claude/pricing")
        self.assertTrue(entry.get("declared"), "a figure needs the date a human wrote it")
        new, old = mf.declared_prices()[OPUS56], mf.declared_prices()[OPUS55]
        self.assertLessEqual(new["input"], old["input"])
        self.assertLessEqual(new["output"], old["output"])


class EffortLevelReachTest(unittest.TestCase):
    """The `effort-level:` line is declared where the proof's reach is."""

    def test_proof_reach_declares_the_tag(self):
        import json

        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
        tags = {e["tag"]: e for e in doc["log_lines"]}
        self.assertIn("effort-level:", tags)
        entry = tags["effort-level:"]
        self.assertEqual((entry["printed_by"], entry["constant"]),
                         ("scripts/model_fallback.py", "EFFORT_LEVEL_TAG"))
        self.assertIn("--effort-file", entry["when"])


class WorkflowWiringTest(unittest.TestCase):
    """Every run that reaches a model passes the level with it.

    Read off the workflow files rather than listed here: a step added later
    that chooses a model and forgets the level is the whole failure mode, and a
    hand-written list of today's steps would not see it.
    """

    # `--model <something>` inside a claude_args block, and every step id that
    # `something` comes from when it is an interpolated step output — one, or
    # one per branch of an expression that chooses between two (the critic's
    # shadow replay, DRE-7193). The effort argument is read the same way, so
    # each branch's model must have its level from the same step.
    _MODEL_EXPR = re.compile(r"--model\s+\$\{\{(.*?)\}\}")
    _MODEL_STEP = re.compile(r"\bsteps\.([A-Za-z0-9_]+)\.outputs\.model\b")
    _MODEL_ARG_WHOLE = re.compile(r"\$\{\{\s*steps\.([A-Za-z0-9_]+)\.outputs\.model_arg")
    _EFFORT_ARG = re.compile(r"\bsteps\.([A-Za-z0-9_]+)\.outputs\.effort_arg\b")

    def _model_steps(self, block: str) -> set[str]:
        steps = set(self._MODEL_ARG_WHOLE.findall(block))
        for expr in self._MODEL_EXPR.findall(block):
            steps |= set(self._MODEL_STEP.findall(expr))
        return steps

    def test_a_two_branch_model_needs_both_branches_levels(self):
        # The reading the critic's shadow replay is held to: a model chosen
        # between two steps, and an effort that names only one of them, is a
        # level computed for a model the other branch does not run.
        both = ("--model ${{ inputs.shadow && steps.a.outputs.model || steps.b.outputs.model }}\n"
                "${{ inputs.shadow && steps.a.outputs.effort_arg || steps.b.outputs.effort_arg }}")
        self.assertEqual(self._model_steps(both), {"a", "b"})
        self.assertEqual(set(self._EFFORT_ARG.findall(both)), {"a", "b"})
        one = ("--model ${{ inputs.shadow && inputs.model || steps.b.outputs.model }}\n"
               "${{ inputs.shadow && steps.a.outputs.effort_arg || steps.b.outputs.effort_arg }}")
        self.assertNotEqual(self._model_steps(one), set(self._EFFORT_ARG.findall(one)))

    def _claude_args_blocks(self):
        """`(path, line_no, block_text)` for every `claude_args:` block."""
        for path in WORKFLOWS:
            lines = Path(path).read_text().splitlines()
            for i, line in enumerate(lines):
                if not line.strip().startswith("claude_args:"):
                    continue
                indent = len(line) - len(line.lstrip())
                block = []
                for nxt in lines[i + 1:]:
                    if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= indent:
                        break
                    block.append(nxt)
                yield path, i + 1, "\n".join(block)

    def test_there_are_claude_args_blocks_to_check(self):
        # Guard against a regex that silently matches nothing.
        self.assertGreater(len(list(self._claude_args_blocks())), 10)

    def test_every_claude_args_block_passes_the_effort_of_its_own_model(self):
        for path, line, block in self._claude_args_blocks():
            where = f"{Path(path).name}:{line}"
            model_steps = self._model_steps(block)
            effort_steps = set(self._EFFORT_ARG.findall(block))
            if model_steps:
                self.assertEqual(
                    model_steps, effort_steps,
                    f"{where}: passes --model from {sorted(model_steps)} but the "
                    f"effort argument comes from {sorted(effort_steps)} — the "
                    "level must be the one computed for the model this step runs",
                )
            else:
                # A literal / input model (the trial run) still asks for a level.
                self.assertTrue(
                    effort_steps,
                    f"{where}: no effort argument — a run that sets none takes "
                    "Opus 5.5's own default, which is `medium`",
                )

    def test_every_step_that_chooses_a_model_also_emits_its_effort(self):
        writes_model = re.compile(r'echo "model(?:_arg)?=')
        for path in WORKFLOWS:
            text = Path(path).read_text()
            steps = re.split(r"\n(?=      - name: )", text)
            for step in steps:
                if not writes_model.search(step):
                    continue
                name = (re.search(r"- name: (.+)", step) or [None, "?"])[1]
                self.assertIn(
                    'echo "effort_arg=', step,
                    f"{Path(path).name}: step {name!r} writes a model output "
                    "with no effort_arg beside it",
                )

    def test_no_workflow_hardcodes_an_effort_level(self):
        # Same rule as the model id (test_workflow_model_pins.py:
        # test_no_workflow_hardcodes_a_model_id): the level is config, read
        # through the selector, never a literal a file can drift on.
        literal = re.compile(r"--effort\s+(?!\$)")
        for path in WORKFLOWS:
            for i, line in enumerate(Path(path).read_text().splitlines(), 1):
                self.assertIsNone(
                    literal.search(line),
                    f"{Path(path).name}:{i}: hardcoded effort level — declare it "
                    "in config/models.yaml and read it through model_fallback",
                )


if __name__ == "__main__":
    unittest.main()
