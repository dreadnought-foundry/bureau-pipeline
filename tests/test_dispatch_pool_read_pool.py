"""RED-first: the main App leaves the read pool, and one probe call is not a
reading (DRE-4576).

THE DEFECT. Every write the fleet makes on GitHub — merges, verdicts,
receipts, the agents' own `gh` calls — has to come from the main App
(installation 123249480), because that identity is the one the gates
recognise. Today that same App is slot 1 of the read pool, so the sweeps, the
critics and the harness spend its hour on polling too.

  * Harness run 35664409350 (`eabb37da`), attempts 1-4: the pool probe read
    slot 1 at 4,454 / 4,415 / 3,606 / 4,432 remaining and chose it (`spread`);
    every call the harness then made was refused with `API rate limit exceeded
    for installation ID 123249480`. Runner probes elsewhere the same evening
    read the same slot `refused/reset-in-16m` (bureau-harness Reconcile
    35669089551, 23:47Z) and `refused/reset-in-5m` (35674045821, 00:58Z).
  * One token, one endpoint, 20 calls in a row from the operator's machine at
    20:29-20:31 PT answered from two different counters: ~60% `used ~60, reset
    21:28 PT`, ~40% `used ~3,385, reset 21:04 PT`. A single probe call reports
    the healthy counter roughly half the time whatever the state of the other.

WHAT THIS SUITE PINS.
  * `BUREAU_POOL_READ_ONLY=1` makes `choose()` hold slot 1 back: it is never
    returned while any other slot is readable, and it is returned only when
    nothing else is — a last resort, never an exclusion that fails a run.
  * The `dispatch-pool:` log line says `(read pool, slot 1 held back)` on that
    path, and the `reason=` output stays the same space-free rule vocabulary
    every consumer appends to `$GITHUB_OUTPUT`.
  * Without the flag every rule is exactly today's.
  * `_probe_real` samples each candidate `BUREAU_POOL_PROBE_SAMPLES` times
    (default `PROBE_SAMPLES` = 2): any refused sample marks the slot refused,
    otherwise the SMALLEST `x-ratelimit-remaining` is the reading.
  * The flag is set on the five selector sites whose token only ever reads,
    and on Verify's separate read pick. The check that it is nowhere else
    reads EVERY pick in every consumer, whatever its id, against a named map,
    and a pick that also feeds a write-capable mint fails this suite if it
    carries the flag — DISCOVERED from the workflows, whatever anybody
    remembers about it.

THE NINE READER-MINT SITES, in or out:

  | workflow             | flag | why                                          |
  | -------------------- | ---- | -------------------------------------------- |
  | harness.yml          | yes  | the pick feeds `reader` only; the driver's    |
  |                      |      | writes ride `HARNESS_WORKER_TOKEN`            |
  | qa-review.yml        | yes  | the pick feeds `reader` only; the verdict     |
  |                      |      | comment and the check run keep the qa-bot     |
  | reconcile.yml        | yes  | the pick feeds `reader` and `sibling_reader`, |
  |                      |      | both read-only (DRE-9468); the sweep's        |
  |                      |      | receipts stay on `GH_TOKEN`                   |
  | agent-fix.yml        | no   | the same pick also mints `worker`, the fix    |
  |                      |      | agent's write-capable model token (DRE-4412)  |
  | plan.yml             | no   | the same pick is re-minted for every planner  |
  |                      |      | and critic model step (DRE-3940)              |
  | verify.yml           | no   | the worker pick IS the verifier's worker      |
  |                      |      | token; a separate read pick for the changed-  |
  |                      |      | files read, `read_pool`, is flagged and feeds |
  |                      |      | `reader` alone (DRE-9545)                     |
  | red-main-repair.yml  | no   | no separate reading step — the pick IS the    |
  |                      |      | repair worker's token                         |
  | medic.yml            | yes  | the pick feeds `reader` only, for the three   |
  |                      |      | pull-request readers (DRE-11450); every write |
  |                      |      | and the diagnosis agent stay on github.token  |
  | linear-sync.yml      | yes  | the pick feeds `reader` only, the conflict    |
  |                      |      | sweep's GH_READ_TOKEN (DRE-11450); its        |
  |                      |      | comments stay on GH_TOKEN, the worker         |

(`agent-task.yml` is the tenth consumer and the original worker mint; it is
covered here only by the "nothing else carries the flag" direction.)
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "scripts"))

import dispatch_pool  # noqa: E402

SCRIPT = ROOT / "scripts" / "dispatch_pool.py"
REPO = "dreadnought-foundry/portico"

#: Every workflow that consults the selector (test_dispatch_pool_real_meter's
#: CONSUMERS).
CONSUMERS = (
    "agent-task.yml",
    "verify.yml",
    "red-main-repair.yml",
    "qa-review.yml",
    "reconcile.yml",
    "agent-fix.yml",
    "plan.yml",
    "harness.yml",
    "medic.yml",
    "linear-sync.yml",
)

#: The five whose `Select dispatch-pool app` pick is used for reads alone.
READ_ONLY_SITES = ("harness.yml", "qa-review.yml", "reconcile.yml", "medic.yml",
                   "linear-sync.yml")

MINT = "actions/create-github-app-token"

#: The id every consumer gives the mint whose token only ever READS. Any OTHER
#: mint fed by the same pick is write-capable until somebody proves otherwise —
#: `worker` (verify, red-main-repair, agent-fix) and plan's `app_*` re-mints
#: all author or push. Fail-closed on purpose: an unknown new mint id on a
#: flagged site is a finding, not a pass. `sibling_reader` is reconcile.yml's
#: organization-wide read for the sibling repos a proof's fix sits in
#: (DRE-9468): its read-only permissions, its owner and its unwidened
#: neighbour are asserted by the workflow test in
#: `tests/test_reconcile_workflow_spend_and_scope.py`.
READ_MINT_IDS = frozenset({"reader", "sibling_reader"})


def pool_env(**overrides) -> dict:
    env = {
        "GITHUB_REPOSITORY": REPO,
        "BUREAU_APP_ID": "3350400",
        "BUREAU_POOL_TOKEN": "ghs_slot1",
        "BUREAU_APP_ID_2": "4266537",
        "BUREAU_POOL_TOKEN_2": "ghs_slot2",
        "BUREAU_APP_ID_3": "4266538",
        "BUREAU_POOL_TOKEN_3": "ghs_slot3",
        "BUREAU_APP_ID_4": "4266539",
        "BUREAU_POOL_TOKEN_4": "ghs_slot4",
    }
    env.update(overrides)
    return env


def refused(reset: int | None = None) -> dispatch_pool.Reading:
    return dispatch_pool.Reading(None, reset, refused=True)


# --------------------------------------------------------------------------- #
# AC 1 — the read pool holds slot 1 back                                        #
# --------------------------------------------------------------------------- #

class ReadPoolHoldsSlotOneBackTest(unittest.TestCase):

    def test_the_roomiest_slot_is_never_slot_one_while_a_spare_is_readable(self):
        # Harness run 35664409350: slot 1 read ~4,4xx and was chosen every
        # attempt. With the flag the spares take every one of those picks.
        readings = {1: 4454, 2: 100, 3: 90, 4: 80}
        for i in range(50):
            slot, _ = dispatch_pool.choose(
                readings, key=f"harness:{i}", read_only=True
            )
            self.assertNotEqual(slot, 1, f"key harness:{i} spent the main App's hour")

    def test_the_spares_still_share_the_load_among_themselves(self):
        readings = {1: 5000, 2: 4900, 3: 4800, 4: 4700}
        picks = set()
        for i in range(60):
            slot, reason = dispatch_pool.choose(
                readings, key=f"DRE-{i}", read_only=True
            )
            self.assertEqual(reason, "spread")
            picks.add(slot)
        self.assertEqual(picks, {2, 3, 4})

    def test_the_drained_spare_is_still_never_chosen(self):
        # Holding slot 1 back must not disable the ranking underneath it.
        slot, reason = dispatch_pool.choose(
            {1: 5000, 2: 200, 3: 1500, 4: 100}, key="x", read_only=True
        )
        self.assertEqual((slot, reason), (3, "max-remaining"))

    def test_a_refused_spare_is_out_and_slot_one_still_does_not_take_its_place(self):
        readings = {1: 5000, 2: refused(), 3: 4800, 4: 4700}
        picks = {
            dispatch_pool.choose(readings, key=f"DRE-{i}", read_only=True)[0]
            for i in range(50)
        }
        self.assertEqual(picks, {3, 4})

    def test_one_readable_spare_is_the_only_readable_even_beside_a_roomier_slot_one(self):
        readings = {1: 5000, 2: refused(), 3: None, 4: 12}
        self.assertEqual(
            dispatch_pool.choose(readings, key="x", read_only=True),
            (4, "only-readable"),
        )

    def test_slot_one_is_the_last_resort_when_no_spare_is_readable(self):
        # Every other slot refused or unreadable: the run must still get a
        # token, and the only thing known to work is slot 1.
        readings = {1: 4500, 2: refused(), 3: None, 4: refused()}
        self.assertEqual(
            dispatch_pool.choose(readings, key="x", read_only=True),
            (1, "only-readable"),
        )

    def test_nothing_readable_anywhere_still_falls_back_across_the_unrefused(self):
        readings = {1: None, 2: refused(), 3: None, 4: refused()}
        picks = {
            dispatch_pool.choose(readings, key=f"DRE-{i}", read_only=True)[0]
            for i in range(50)
        }
        self.assertEqual(picks, {1, 3}, "the blind hash keeps slot 1 as a last resort")

    def test_a_pool_of_two_does_not_read_as_a_single_app_once_slot_one_is_held(self):
        # Holding slot 1 back leaves ONE candidate — that is `only-readable`,
        # not the `single-app` short-circuit, which means "no pool at all".
        self.assertEqual(
            dispatch_pool.choose({1: 5000, 2: 4000}, key="x", read_only=True),
            (2, "only-readable"),
        )

    def test_a_pool_that_is_only_slot_one_is_untouched(self):
        self.assertEqual(
            dispatch_pool.choose({1: 4000}, key="x", read_only=True), (1, "single-app")
        )

    def test_without_the_flag_every_rule_is_exactly_todays(self):
        cases = [
            {1: 5000, 2: 4900, 3: 4800, 4: 4700},
            {1: 4454, 2: 100, 3: 90, 4: 80},
            {1: 5000, 2: refused(), 3: None, 4: 12},
            {1: None, 2: refused(), 3: None, 4: refused()},
            {1: 5000, 2: 4000},
        ]
        for readings in cases:
            for i in range(10):
                key = f"DRE-{i}"
                with self.subTest(readings=sorted(readings), key=key):
                    self.assertEqual(
                        dispatch_pool.choose(readings, key=key, read_only=False),
                        dispatch_pool.choose(readings, key=key),
                    )

    def test_the_flag_is_read_off_the_env_as_exactly_one(self):
        self.assertTrue(dispatch_pool.read_only_pool({"BUREAU_POOL_READ_ONLY": "1"}))
        for value in ("", "0", "false", "no", " "):
            with self.subTest(value=value):
                self.assertFalse(
                    dispatch_pool.read_only_pool({"BUREAU_POOL_READ_ONLY": value})
                )
        self.assertFalse(dispatch_pool.read_only_pool({}))

    def test_select_honours_the_flag_end_to_end(self):
        env = pool_env(
            BUREAU_POOL_KEY="reconcile:35669089551",
            BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=json.dumps({
                "1": {"status": 200, "x-ratelimit-remaining": "4454"},
                "2": {"status": 200, "x-ratelimit-remaining": "4997"},
                "3": {"status": 200, "x-ratelimit-remaining": "4990"},
                "4": {"status": 200, "x-ratelimit-remaining": "4980"},
            }),
        )
        slot, reason = dispatch_pool.select(env)
        self.assertIn(slot, (2, 3, 4))
        self.assertEqual(reason, "spread")
        # …and the same probe readings without the flag can answer slot 1.
        del env["BUREAU_POOL_READ_ONLY"]
        picks = set()
        for i in range(30):
            picks.add(dispatch_pool.select({**env, "BUREAU_POOL_KEY": f"DRE-{i}"})[0])
        self.assertIn(1, picks, "unflagged, slot 1 is an ordinary candidate")


# --------------------------------------------------------------------------- #
# AC 1 (cont.) — the log line, and the output contract it must not break        #
# --------------------------------------------------------------------------- #

def run_cli(env: dict, *args: str) -> subprocess.CompletedProcess:
    full_env = {"PATH": os.environ.get("PATH", "")}
    full_env.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "select", *args],
        env=full_env, capture_output=True, text=True, timeout=30,
    )


HELD_BACK = "(read pool, slot 1 held back)"


class LogLineSaysTheSlotWasHeldBackTest(unittest.TestCase):

    PROBES = json.dumps({
        "1": {"status": 200, "x-ratelimit-remaining": "4454"},
        "2": {"status": 200, "x-ratelimit-remaining": "4997"},
        "3": {"status": 200, "x-ratelimit-remaining": "4990"},
        "4": {"status": 200, "x-ratelimit-remaining": "4980"},
    })

    def _line(self, result):
        lines = [l for l in result.stderr.splitlines() if l.startswith("dispatch-pool:")]
        self.assertEqual(len(lines), 1, result.stderr)
        return lines[0]

    def test_the_line_says_it_and_still_names_every_reading_and_the_rule(self):
        result = run_cli(pool_env(
            BUREAU_POOL_KEY="harness:35664409350-1",
            BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=self.PROBES,
        ))
        self.assertEqual(result.returncode, 0, result.stderr)
        line = self._line(result)
        self.assertIn(HELD_BACK, line)
        # Slot 1 decides nothing on this path, so it is not probed (DRE-11450
        # review) — and the line says so rather than dropping it.
        self.assertIn("slot1=not-probed", line)
        self.assertIn("slot2=4,997", line)
        self.assertRegex(line, r"→ selected slot [234] \(spread\) ")

    def test_the_output_lines_keep_the_space_free_shape_every_consumer_appends(self):
        result = run_cli(pool_env(
            BUREAU_POOL_KEY="harness:35664409350-1",
            BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=self.PROBES,
        ), "--with-headroom")
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in result.stdout.splitlines():
            self.assertRegex(line, r"^(n|reason|headroom)=\S+$")
        self.assertIn("reason=spread", result.stdout.splitlines())

    def test_the_line_does_not_say_it_when_slot_one_was_never_a_candidate(self):
        # Nothing was held back: slot 1 is the only readable slot and the
        # last resort took it. Saying otherwise would be a lie in the log.
        result = run_cli(pool_env(
            BUREAU_POOL_KEY="DRE-4576",
            BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=json.dumps({
                "1": {"status": 200, "x-ratelimit-remaining": "4454"},
                "2": {"status": 403},
                "3": None,
                "4": {"status": 429},
            }),
        ))
        line = self._line(result)
        self.assertNotIn(HELD_BACK, line)
        self.assertTrue(line.endswith("→ selected slot 1 (only-readable)"), line)

    def test_an_unflagged_run_never_says_it(self):
        result = run_cli(pool_env(
            BUREAU_POOL_KEY="harness:35664409350-1",
            BUREAU_FAKE_POOL_PROBES=self.PROBES,
        ))
        self.assertNotIn(HELD_BACK, self._line(result))


# --------------------------------------------------------------------------- #
# AC 3 — the probe samples each candidate twice                                 #
# --------------------------------------------------------------------------- #

class _Response(io.BytesIO):
    def __init__(self, status: int, headers: dict):
        super().__init__(b"{}")
        self.status = status
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def scripted(*responses, calls: list | None = None):
    """A `urlopen` that answers the given per-call meter readings in order.

    Each entry is an `x-ratelimit-remaining` value, or a refusal status
    (403/429) — the two counters GitHub answers one token from.
    """
    queue = list(responses)

    def fake_urlopen(req, timeout=None):
        if calls is not None:
            calls.append(req.full_url)
        # A call past the script is a probe spending more than it was told to:
        # fail loudly rather than answer something the test never wrote.
        assert queue, "the probe made more calls than the script has answers"
        answer = queue.pop(0)
        headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1758250000"}
        if answer in (403, 429):
            raise urllib.error.HTTPError(
                req.full_url, answer, "rate limit exceeded", headers, io.BytesIO(b"{}")
            )
        if answer is None:
            raise OSError("connection reset")
        return _Response(200, {"X-RateLimit-Remaining": str(answer),
                               "X-RateLimit-Reset": "1758250000"})

    return fake_urlopen


class ProbeSamplesTwiceTest(unittest.TestCase):

    def test_the_sample_count_is_a_named_constant_defaulting_to_two(self):
        self.assertEqual(dispatch_pool.PROBE_SAMPLES, 2)
        self.assertEqual(dispatch_pool.probe_samples({}), 2)

    def test_two_calls_per_candidate_and_the_smaller_reading_wins(self):
        # The operator's 20-call measurement: the same token answered ~60%
        # `used ~60` and ~40% `used ~3,385`. One sample reports the healthy
        # counter half the time; the pessimistic sample is the one that counts.
        calls: list = []
        with mock.patch.object(urllib.request, "urlopen",
                               scripted(4940, 1615, calls=calls)):
            reading = dispatch_pool._probe_real("ghs_slot1", REPO)
        self.assertEqual(len(calls), 2)
        for url in calls:
            self.assertEqual(url, f"https://api.github.com/repos/{REPO}")
        self.assertEqual(reading.remaining, 1615)
        self.assertFalse(reading.refused)

    def test_the_order_of_the_two_counters_does_not_matter(self):
        with mock.patch.object(urllib.request, "urlopen", scripted(1615, 4940)):
            self.assertEqual(dispatch_pool._probe_real("ghs_slot1", REPO).remaining, 1615)

    def test_any_refused_sample_marks_the_slot_refused(self):
        for answers in ((403, 4940), (4940, 429)):
            with self.subTest(answers=answers):
                with mock.patch.object(urllib.request, "urlopen", scripted(*answers)):
                    reading = dispatch_pool._probe_real("ghs_slot1", REPO)
                self.assertTrue(reading.refused)
                self.assertIsNone(reading.remaining)
                self.assertEqual(reading.reset, 1758250000)

    def test_a_refusal_on_the_first_sample_spends_no_second_call(self):
        calls: list = []
        with mock.patch.object(urllib.request, "urlopen",
                               scripted(403, 4940, calls=calls)):
            dispatch_pool._probe_real("ghs_slot1", REPO)
        self.assertEqual(len(calls), 1, "a refused bucket is out; stop paying")

    def test_one_unreadable_sample_does_not_throw_the_other_away(self):
        with mock.patch.object(urllib.request, "urlopen", scripted(None, 3606)):
            self.assertEqual(dispatch_pool._probe_real("ghs_slot1", REPO).remaining, 3606)

    def test_every_sample_unreadable_is_an_unreadable_slot(self):
        with mock.patch.object(urllib.request, "urlopen", scripted(None, None)):
            reading = dispatch_pool._probe_real("ghs_slot1", REPO)
        self.assertIsNone(reading.remaining)
        self.assertFalse(reading.refused)

    def test_the_count_is_tunable_by_env(self):
        self.assertEqual(
            dispatch_pool.probe_samples({"BUREAU_POOL_PROBE_SAMPLES": "3"}), 3
        )
        calls: list = []
        with mock.patch.object(urllib.request, "urlopen",
                               scripted(4940, 3606, 1615, calls=calls)):
            with mock.patch.dict(os.environ, {"BUREAU_POOL_PROBE_SAMPLES": "3"}):
                reading = dispatch_pool._probe_real("ghs_slot1", REPO)
        self.assertEqual(len(calls), 3)
        self.assertEqual(reading.remaining, 1615)

    def test_a_nonsense_or_absent_count_falls_back_to_the_constant(self):
        for value in ("", "lots", "0", "-1"):
            with self.subTest(value=value):
                self.assertEqual(
                    dispatch_pool.probe_samples({"BUREAU_POOL_PROBE_SAMPLES": value}),
                    dispatch_pool.PROBE_SAMPLES,
                )

    def test_the_docstring_states_the_new_per_run_cost(self):
        # standards/engineering.md: a change that contradicts a document
        # updates that document in the SAME PR. The cost line is the document.
        doc = dispatch_pool.__doc__ or ""
        self.assertIn("per candidate per run", doc)
        self.assertNotIn("one request per candidate per run", doc)
        self.assertIn("two requests per candidate per run", doc)
        self.assertIn("BUREAU_POOL_PROBE_SAMPLES", doc)
        self.assertIn("BUREAU_POOL_READ_ONLY", doc)

    def test_no_document_still_calls_the_probe_one_call_per_candidate(self):
        for label in ("docs/vendor-boundary-audit-2026-07.md",
                      "scripts/harness/README.md"):
            with self.subTest(doc=label):
                text = (ROOT / label).read_text(encoding="utf-8")
                self.assertNotIn("one real, counted call per candidate", text)
                self.assertNotIn("with one real call", text)

    def test_no_document_still_describes_the_read_pool_before_dre_11450(self):
        # standards/engineering.md: a change that contradicts a document
        # updates that document in the SAME PR. DRE-11450 made medic.yml a
        # read-pool consumer and stopped a flagged pick probing slot 1 while a
        # spare is readable; the audit's pool section said the opposite of
        # both, and counted the flagged sites at three.
        audit = (ROOT / "docs" / "vendor-boundary-audit-2026-07.md").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("is deliberately not a", audit)
        self.assertNotIn("probes every slot with", audit)
        self.assertNotIn("three sites whose pick", audit)
        self.assertIn("not-probed", audit, "Q3 must say slot 1 is held back from the probe")
        self.assertIn("--with-headroom", audit, "Q3 must name the one site that still probes it")

        # Every flagged workflow is named in the read-pool paragraph — read
        # off the workflows, so the next flagged site cannot leave it behind.
        start = audit.index("**The main App left the read pool")
        end = audit.index("**Which identity a fix commit", start)
        section = audit[start:end]
        flagged = sorted(
            path.name for path in WORKFLOWS.glob("*.yml")
            if "BUREAU_POOL_READ_ONLY" in path.read_text(encoding="utf-8")
        )
        self.assertIn("medic.yml", flagged)
        for name in flagged:
            with self.subTest(workflow=name):
                self.assertIn(f"`{name}`", section)

    def test_the_sweep_proof_record_scopes_slot_ones_probe_cost(self):
        # docs/sweep-calls-per-token-proof-2026-12.md is a dated record, but
        # it is the line DRE-11450's round 1 cited as the cost this card
        # removed; it must say the cost is gone, not leave it standing.
        record = (ROOT / "docs" / "sweep-calls-per-token-proof-2026-12.md").read_text(
            encoding="utf-8"
        )
        line = next(
            ln for ln in record.splitlines()
            if "slot 1's probes go out on the `Mint bot token` token" in ln
        )
        self.assertIn("DRE-11450", line)


# --------------------------------------------------------------------------- #
# AC 4 — the flag is on the read-only sites and nowhere else                    #
# --------------------------------------------------------------------------- #

def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def all_steps(name: str) -> list[dict]:
    out = []
    for job in load(name)["jobs"].values():
        out.extend(job.get("steps") or [])
    return out


def selectors(name: str) -> list[dict]:
    """Every `dispatch_pool.py select` step — every pick — in the workflow."""
    picks = [step for step in all_steps(name)
             if "dispatch_pool.py select" in (step.get("run") or "")]
    if not picks:
        raise AssertionError(f"{name}: no dispatch_pool.py select step")
    return picks


def selector(name: str) -> dict:
    """The workflow's `id: pool` pick."""
    for step in selectors(name):
        if step.get("id") == "pool":
            return step
    raise AssertionError(f"{name}: no dispatch_pool.py select step with id: pool")


def is_flagged(step: dict) -> bool:
    return str((step.get("env") or {}).get("BUREAU_POOL_READ_ONLY", "")) == "1"


def flagged(name: str) -> bool:
    return is_flagged(selector(name))


def pool_fed_mints(name: str, pick: str = "pool") -> dict[str, str]:
    """`id -> step name` for every App-token mint whose inputs interpolate the
    choice of the pick with id `pick`. Mints only: harness's scenario step
    also carries the slot, but it is the driver's re-mint map, not an
    identity minted here."""
    found = {}
    for step in all_steps(name):
        if MINT not in str(step.get("uses") or ""):
            continue
        rendered = yaml.safe_dump(step.get("with") or {})
        if f"steps.{pick}.outputs.n" in rendered:
            found[str(step.get("id"))] = str(step.get("name"))
    return found


def write_capable_mints(name: str) -> dict[str, str]:
    return {i: n for i, n in pool_fed_mints(name).items() if i not in READ_MINT_IDS}


class TheNineSitesTest(unittest.TestCase):

    def test_exactly_the_five_read_only_sites_carry_the_flag(self):
        for name in CONSUMERS:
            with self.subTest(workflow=name):
                self.assertEqual(
                    flagged(name), name in READ_ONLY_SITES,
                    f"{name}: BUREAU_POOL_READ_ONLY is "
                    f"{'set' if flagged(name) else 'unset'} and should not be",
                )

    def test_every_flagged_pick_in_every_consumer_is_named_here(self):
        # Every pick, whatever its id: a flagged pick added under a new id in
        # any consumer fails here until it is named.
        expected = {name: [] for name in CONSUMERS}
        expected.update({name: ["pool"] for name in READ_ONLY_SITES})
        expected["verify.yml"] = ["read_pool"]
        got = {name: sorted(str(p.get("id")) for p in selectors(name) if is_flagged(p))
               for name in CONSUMERS}
        self.assertEqual(got, expected)

    def test_the_flag_is_set_on_the_selector_step_and_nowhere_else(self):
        for name in READ_ONLY_SITES:
            with self.subTest(workflow=name):
                carriers = [
                    step.get("name")
                    for step in all_steps(name)
                    if "BUREAU_POOL_READ_ONLY" in (step.get("env") or {})
                ]
                self.assertEqual(carriers, ["Select dispatch-pool app"])

    def test_a_site_whose_pick_also_mints_a_write_capable_identity_is_never_flagged(self):
        # DISCOVERED, not remembered: adding the flag to a pick that also
        # feeds `worker` or a `Re-mint bot token` step fails here, and so
        # does adding such a mint to a flagged pick. Every pick is read, not
        # only the first (DRE-9545: Verify has two).
        for name in CONSUMERS:
            for pick in selectors(name):
                pick_id = str(pick.get("id"))
                with self.subTest(workflow=name, pick=pick_id):
                    writers = {i: n for i, n in pool_fed_mints(name, pick_id).items()
                               if i not in READ_MINT_IDS}
                    if writers:
                        self.assertFalse(
                            is_flagged(pick),
                            f"{name}: the {pick_id} pick also mints {sorted(writers)} — "
                            "that token writes, so the read pool may not hold slot 1 back",
                        )

    def test_verifys_read_pick_is_flagged_and_its_worker_pick_is_not(self):
        # DRE-9545: Verify's changed-files read has its own pick, feeding the
        # `reader` mint alone; the worker pick feeds `worker`, and the same
        # login afresh for the retry (DRE-13828), and keeps slot 1 an ordinary
        # candidate.
        picks = {str(p.get("id")): p for p in selectors("verify.yml")}
        self.assertEqual(sorted(picks), ["pool", "read_pool"])
        self.assertTrue(is_flagged(picks["read_pool"]))
        self.assertEqual(sorted(pool_fed_mints("verify.yml", "read_pool")), ["reader"])
        self.assertFalse(is_flagged(picks["pool"]))
        self.assertEqual(sorted(pool_fed_mints("verify.yml", "pool")), ["worker", "worker_retry"])

    def test_each_flagged_site_feeds_a_read_mint_and_only_a_read_mint(self):
        expected = {"harness.yml": ["reader"], "qa-review.yml": ["reader"],
                    "reconcile.yml": ["reader", "sibling_reader"],
                    "medic.yml": ["reader"], "linear-sync.yml": ["reader"]}
        self.assertEqual(sorted(expected), sorted(READ_ONLY_SITES))
        for name in READ_ONLY_SITES:
            with self.subTest(workflow=name):
                self.assertEqual(sorted(pool_fed_mints(name)), expected[name])

    def test_the_four_excluded_worker_picks_are_excluded_for_the_reason_the_card_gives(self):
        # verify's and red-main-repair's worker pick IS the worker token.
        # verify's separate read pick is covered by
        # test_verifys_read_pick_is_flagged_and_its_worker_pick_is_not.
        for name, mints in (("verify.yml", ["worker", "worker_retry"]), ("red-main-repair.yml", ["worker"])):
            with self.subTest(workflow=name):
                self.assertEqual(sorted(pool_fed_mints(name)), mints)
        # agent-fix and plan reuse the reading pick for a write.
        for name in ("agent-fix.yml", "plan.yml"):
            with self.subTest(workflow=name):
                mints = pool_fed_mints(name)
                self.assertIn("reader", mints)
                self.assertTrue(write_capable_mints(name), mints)

    def test_the_flag_reaches_the_selector_as_a_string_one(self):
        # `env:` values are strings to Actions; a YAML bare 1 would render as
        # "1" too, but the quoted form is what the module's `== "1"` reads.
        for name in READ_ONLY_SITES:
            with self.subTest(workflow=name):
                raw = (WORKFLOWS / name).read_text(encoding="utf-8")
                self.assertIn('BUREAU_POOL_READ_ONLY: "1"', raw)


# --------------------------------------------------------------------------- #
# DRE-11450 review — the held-back slot is not probed                           #
# --------------------------------------------------------------------------- #
#
# On a read-only pick slot 1's reading decides nothing while a spare is
# readable (`holds_back_slot_one`), yet `decide()` probed it anyway, on the
# worker's own token: `PROBE_SAMPLES` (2) `GET /repos/{repo}` calls, which are
# the REST `core` counter — the one that read `refused/reset-in-7m` on slot 1
# at 19:06:48Z on 2026-12-18 (agent-fix run 50367620446). So every read-only
# pick cost the worker two calls of the very hour it exists to spare. Now the
# spares are probed first and slot 1 only when none of them is readable; the
# choice is the same in every case. `--with-headroom` (harness.yml) still
# probes every slot, because it reports slot 1's reading as an output.

class TheHeldBackSlotIsNotProbedTest(unittest.TestCase):

    TOKENS = {"ghs_slot1": 1, "ghs_slot2": 2, "ghs_slot3": 3, "ghs_slot4": 4}

    def _decide(self, table: dict, **kwargs):
        """decide() over a scripted per-slot table; returns (slot, reason,
        readings, probed slots in call order)."""
        probed: list[int] = []

        def reader(token, repo, samples=None):
            slot = self.TOKENS[token]
            probed.append(slot)
            value = table[slot]
            if isinstance(value, dispatch_pool.Reading):
                return value
            return dispatch_pool.Reading(value) if value is not None else dispatch_pool.UNREADABLE

        env = pool_env(BUREAU_POOL_KEY=kwargs.pop("key", "medic:1"), **kwargs.pop("env", {}))
        slot, reason, readings = dispatch_pool.decide(env, reader=reader, **kwargs)
        return slot, reason, readings, probed

    def test_a_read_only_pick_never_calls_github_as_slot_one_while_a_spare_reads(self):
        slot, reason, readings, probed = self._decide(
            {1: 4454, 2: 4997, 3: 4990, 4: 4980},
            env={"BUREAU_POOL_READ_ONLY": "1"},
        )
        self.assertNotIn(1, probed, "the worker's hour paid for a reading that decides nothing")
        self.assertEqual(sorted(probed), [2, 3, 4])
        self.assertIn(slot, (2, 3, 4))
        self.assertEqual(reason, "spread")
        self.assertIs(readings[1], dispatch_pool.NOT_PROBED)
        self.assertFalse(readings[1].readable)
        self.assertFalse(readings[1].refused)

    def test_slot_one_is_probed_when_no_spare_is_readable_and_is_still_the_last_resort(self):
        slot, reason, readings, probed = self._decide(
            {1: 4454, 2: refused(), 3: None, 4: refused()},
            env={"BUREAU_POOL_READ_ONLY": "1"},
        )
        self.assertEqual(probed[-1], 1, "slot 1 is probed last, only once the spares failed")
        self.assertEqual(sorted(probed), [1, 2, 3, 4])
        self.assertEqual((slot, reason), (1, "only-readable"))
        self.assertEqual(readings[1].remaining, 4454)

    def test_the_choice_is_the_one_a_full_probe_would_have_made(self):
        tables = [
            {1: 5000, 2: 4900, 3: 4800, 4: 4700},
            {1: 4454, 2: 100, 3: 90, 4: 80},
            {1: 5000, 2: refused(), 3: None, 4: 12},
            {1: 4500, 2: refused(), 3: None, 4: refused()},
            {1: None, 2: refused(), 3: None, 4: refused()},
            {1: refused(), 2: None, 3: None, 4: None},
            {1: refused(), 2: 1500, 3: refused(), 4: 1400},
        ]
        for table in tables:
            full = {s: (v if isinstance(v, dispatch_pool.Reading)
                        else dispatch_pool.Reading(v) if v is not None
                        else dispatch_pool.UNREADABLE) for s, v in table.items()}
            for i in range(12):
                key = f"DRE-{i}"
                with self.subTest(table=sorted(table.items(), key=lambda kv: kv[0]), key=key):
                    slot, reason, _, _ = self._decide(
                        table, key=key, env={"BUREAU_POOL_READ_ONLY": "1"})
                    self.assertEqual(
                        (slot, reason),
                        dispatch_pool.choose(full, key, read_only=True),
                    )

    def test_an_unflagged_pick_still_probes_every_slot(self):
        _, _, readings, probed = self._decide({1: 4454, 2: 4997, 3: 4990, 4: 4980})
        self.assertEqual(sorted(probed), [1, 2, 3, 4])
        self.assertEqual(readings[1].remaining, 4454)

    def test_a_pick_that_reports_headroom_still_probes_every_slot(self):
        # harness.yml: `--with-headroom` puts slot 1's reading in an output.
        _, _, readings, probed = self._decide(
            {1: 4454, 2: 4997, 3: 4990, 4: 4980},
            env={"BUREAU_POOL_READ_ONLY": "1"}, probe_all=True,
        )
        self.assertEqual(sorted(probed), [1, 2, 3, 4])
        self.assertEqual(readings[1].remaining, 4454)

    def test_the_fake_probe_hook_takes_the_same_path(self):
        # The workflow-level tests drive the CLI through BUREAU_FAKE_POOL_PROBES;
        # it must show what the real probe would, never a reading it skipped.
        env = pool_env(
            BUREAU_POOL_KEY="medic:1", BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=LogLineSaysTheSlotWasHeldBackTest.PROBES,
        )
        _, _, readings = dispatch_pool.decide(env)
        self.assertIs(readings[1], dispatch_pool.NOT_PROBED)

    def test_the_log_line_says_slot_one_was_not_probed(self):
        result = run_cli(pool_env(
            BUREAU_POOL_KEY="medic:1", BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=LogLineSaysTheSlotWasHeldBackTest.PROBES,
        ))
        self.assertEqual(result.returncode, 0, result.stderr)
        line = [l for l in result.stderr.splitlines() if l.startswith("dispatch-pool:")][0]
        self.assertIn("slot1=not-probed", line)
        self.assertIn(HELD_BACK, line)

    def test_with_headroom_the_cli_still_reports_slot_ones_reading(self):
        result = run_cli(pool_env(
            BUREAU_POOL_KEY="harness:1", BUREAU_POOL_READ_ONLY="1",
            BUREAU_FAKE_POOL_PROBES=LogLineSaysTheSlotWasHeldBackTest.PROBES,
        ), "--with-headroom")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("headroom=1:4454,", result.stdout)
        line = [l for l in result.stderr.splitlines() if l.startswith("dispatch-pool:")][0]
        self.assertIn("slot1=4,454", line)


# --------------------------------------------------------------------------- #
# DRE-11450 review — the module's own account of its consumers                   #
# --------------------------------------------------------------------------- #

def _read_only_picks_doc() -> str:
    doc = dispatch_pool.__doc__ or ""
    start = doc.index("The flag is set only on the picks")
    return doc[start:doc.index("Output contract", start)]


class TheDocstringNamesEveryReadOnlyPickTest(unittest.TestCase):
    """The prose list of flagged picks is discovered by nothing, so it rots
    silently: DRE-11450 added two flagged picks and the paragraph still named
    four workflows. Every workflow with a flagged pick is named there."""

    def test_every_workflow_with_a_flagged_pick_is_named(self):
        text = _read_only_picks_doc()
        flagged_workflows = sorted(
            p.name for p in WORKFLOWS.glob("*.yml")
            if "dispatch_pool.py select" in p.read_text(encoding="utf-8")
            and any(is_flagged(s) for s in selectors(p.name))
        )
        self.assertTrue(flagged_workflows)
        for name in flagged_workflows:
            with self.subTest(workflow=name):
                self.assertIn(f"``{name}``", text)

    def test_the_docstring_states_no_count_of_consumer_workflows(self):
        # "seven workflows append to $GITHUB_OUTPUT" went stale the day a
        # consumer was added. A count every new consumer must remember to bump
        # is the rot; the contract holds for every consumer, whatever their
        # number.
        number = (r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
                  r"twelve|\d+)")
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(rf"\b{number}\s+workflows\s+append", source),
            "dispatch_pool.py states a count of the workflows that append its output",
        )


if __name__ == "__main__":
    unittest.main()
