"""One receipt for a restarted plan run, shared by the medic and the sweep (DRE-9486).

On 2026-12-01 epic DRE-9339's plan run (agent-bureau run 46696542091) died,
and two recoveries could each restart it: the medic, reading the failed run,
and the reconcile sweep, reading the epic its children wait on. Epic DRE-9481
gives them ONE receipt both write and both read, so a dead run is restarted by
one of them and never both. `scripts/plan_restart.py` is that receipt and
nothing else; the medic and sweep cards import it.

Every string the two callers key on is pinned here, because the once-key is
an idempotency key: reword it and the next pass restarts the run again.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import credential_rotation  # noqa: E402
import medic_next_step  # noqa: E402
import pipeline_act  # noqa: E402
import plan_restart  # noqa: E402

EPIC = "DRE-9339"
RUN = 46696542091


# --- the contract's names --------------------------------------------------


def test_the_tag_and_the_mark():
    assert plan_restart.RESTART_TAG == "plan-run-restarted"
    assert plan_restart.RESTART_MARK == "🔁 plan-run-restarted:"


def test_who_restarts():
    assert plan_restart.BY_MEDIC == "medic"
    assert plan_restart.BY_SWEEP == "sweep"


def test_why_it_was_restarted():
    assert plan_restart.CAUSE_ROTATION == "credential-rotation"
    assert plan_restart.CAUSE_TRANSIENT == "transient-infrastructure"
    assert plan_restart.CAUSE_DEAD_RUN == "dead-plan-run"
    assert plan_restart.CAUSE_NO_RUN == "no-plan-run"


def test_the_causes_are_the_words_their_sources_already_write():
    """Spelled here because the module imports neither, and held the same."""
    assert plan_restart.CAUSE_ROTATION == credential_rotation.ROTATION_TAG
    assert plan_restart.CAUSE_TRANSIENT in medic_next_step.CLASSES


def test_the_module_imports_no_linear_and_no_github_code():
    tree = ast.parse((ROOT / "scripts" / "plan_restart.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    for forbidden in ("linear_ops", "reconcile", "credential_rotation",
                      "medic_next_step", "subprocess", "urllib", "requests"):
        assert forbidden not in imported, forbidden


# --- once_key --------------------------------------------------------------


def test_once_key_for_a_run():
    assert plan_restart.once_key(EPIC, RUN) == "🔁 plan-run-restarted: DRE-9339 [run 46696542091]"
    assert plan_restart.once_key(EPIC, str(RUN)) == plan_restart.once_key(EPIC, RUN)


def test_once_key_for_no_run():
    assert plan_restart.once_key(EPIC, None) == "🔁 plan-run-restarted: DRE-9339 [no-run]"


@pytest.mark.parametrize("epic, run", [("", RUN), ("dre 9339", RUN), (EPIC, "abc"),
                                       (EPIC, ""), (EPIC, "12 34"),
                                       ("DRE-9339\n", RUN), (EPIC, "46696542091\n")])
def test_once_key_refuses_what_parse_could_not_read_back(epic, run):
    """A key nothing can read back burns no key: the next pass restarts again.

    A trailing newline is the ordinary case, not an exotic one — the callers
    read run ids out of `gh` output and epics out of comment text."""
    with pytest.raises(ValueError):
        plan_restart.once_key(epic, run)


@pytest.mark.parametrize("epic", [EPIC, "DRE-9339\n", "DRE-9339\r", " DRE-9339", "DRE-9339 "])
@pytest.mark.parametrize("run", [RUN, None, "46696542091\n", "46696542091\r", " 46696542091"])
def test_every_receipt_once_key_accepts_parses_back(epic, run):
    """The class, not the instance: whatever `once_key` lets through, `parse`
    reads back as the same epic and run, so a posted receipt is always found."""
    try:
        plan_restart.once_key(epic, run)
    except ValueError:
        return
    body = plan_restart.receipt(epic, run, by="medic", cause="dead-plan-run")
    found = plan_restart.parse(body)
    assert found is not None
    assert (found["epic"], found["run"]) == (epic, None if run is None else str(run))
    assert plan_restart.restarted([body], run, epic=epic) is True


# --- receipt ---------------------------------------------------------------


def test_receipt_first_line_is_the_key_then_who_and_why():
    body = plan_restart.receipt(EPIC, RUN, by=plan_restart.BY_MEDIC,
                                cause=plan_restart.CAUSE_TRANSIENT, attempt=2)
    lines = body.split("\n")
    assert lines[0] == ("🔁 plan-run-restarted: DRE-9339 [run 46696542091] "
                        "by=medic cause=transient-infrastructure")
    assert lines[1] == ""
    paragraph = lines[2]
    assert "medic" in paragraph
    assert str(RUN) in paragraph and EPIC in paragraph
    assert "attempt 2" in paragraph
    assert "restarts nothing more" in paragraph


def test_receipt_names_no_attempt_when_none_is_given():
    body = plan_restart.receipt(EPIC, RUN, by=plan_restart.BY_SWEEP,
                                cause=plan_restart.CAUSE_DEAD_RUN)
    assert "attempt" not in body.split("\n")[2]
    assert "sweep" in body.split("\n")[2]


def test_receipt_for_no_run_says_none_was_found():
    body = plan_restart.receipt(EPIC, None, by=plan_restart.BY_SWEEP,
                                cause=plan_restart.CAUSE_NO_RUN)
    assert body.split("\n")[0] == ("🔁 plan-run-restarted: DRE-9339 [no-run] "
                                   "by=sweep cause=no-plan-run")
    assert "restarts nothing more" in body.split("\n")[2]


@pytest.mark.parametrize("cause", ["credential-rotation", "transient-infrastructure",
                                   "dead-plan-run", "no-plan-run"])
def test_every_cause_says_why_in_its_own_words(cause):
    paragraphs = {
        c: plan_restart.receipt(EPIC, RUN, by="medic", cause=c).split("\n")[2]
        for c in plan_restart.CAUSES
    }
    assert sum(1 for p in paragraphs.values() if p == paragraphs[cause]) == 1


def test_receipt_carries_the_act_trailer():
    body = plan_restart.receipt(EPIC, RUN, by="medic", cause="credential-rotation")
    fields = pipeline_act.read_trailer(body)
    assert fields is not None
    assert fields["act"] == "plan-run-restarted"
    assert fields["tag"] == "plan-run-restarted"
    assert fields["kind"] == "recovery"
    assert fields["next"] == "plan.yml"
    assert body.endswith(pipeline_act.trailer("plan-run-restarted"))


@pytest.mark.parametrize("by, cause", [("operator", "dead-plan-run"),
                                       ("medic", "bad-code"),
                                       ("", "dead-plan-run"),
                                       ("medic", None)])
def test_an_unknown_by_or_cause_raises_before_anything_is_composed(by, cause, monkeypatch):
    composed = []
    monkeypatch.setattr(plan_restart.pipeline_act, "receipt",
                        lambda *a, **k: composed.append(a) or "")
    with pytest.raises(ValueError):
        plan_restart.receipt(EPIC, RUN, by=by, cause=cause)
    assert composed == []


@pytest.mark.parametrize("attempt", [0, -1, "2", True])
def test_an_attempt_that_is_not_a_positive_number_raises(attempt):
    with pytest.raises(ValueError):
        plan_restart.receipt(EPIC, RUN, by="medic", cause="dead-plan-run", attempt=attempt)


# --- parse -----------------------------------------------------------------


@pytest.mark.parametrize("run", [RUN, None])
@pytest.mark.parametrize("by", ["medic", "sweep"])
@pytest.mark.parametrize("cause", ["credential-rotation", "transient-infrastructure",
                                   "dead-plan-run", "no-plan-run"])
def test_receipt_then_parse_round_trips(run, by, cause):
    body = plan_restart.receipt(EPIC, run, by=by, cause=cause, attempt=3)
    assert plan_restart.parse(body) == {
        "epic": EPIC, "run": None if run is None else str(RUN), "by": by, "cause": cause,
    }


def test_parse_reads_a_first_line_alone():
    line = "🔁 plan-run-restarted: DRE-9339 [run 46696542091] by=sweep cause=dead-plan-run"
    assert plan_restart.parse(line) == {"epic": EPIC, "run": "46696542091",
                                        "by": "sweep", "cause": "dead-plan-run"}
    assert plan_restart.parse(line + "\r\nmore") is not None


def test_parse_ignores_a_receipt_quoted_further_down():
    quoted = plan_restart.receipt(EPIC, RUN, by="medic", cause="dead-plan-run")
    assert plan_restart.parse("The medic said:\n" + quoted) is None
    assert plan_restart.parse("\n" + quoted) is None
    assert plan_restart.parse("> " + quoted) is None


def test_parse_ignores_a_receipt_quoted_mid_line():
    line = plan_restart.receipt(EPIC, RUN, by="medic", cause="dead-plan-run").split("\n")[0]
    assert plan_restart.parse("as the medic wrote, " + line) is None
    assert plan_restart.parse(line + " — and then it died again") is None


@pytest.mark.parametrize("mark", ["🚨 promotion-stalled:", "🔁 canceled-check-rerun:",
                                  "🔁 plan-run-restarted", "plan-run-restarted:"])
def test_parse_refuses_a_first_line_with_another_mark(mark):
    line = f"{mark} DRE-9339 [run 46696542091] by=medic cause=dead-plan-run"
    assert plan_restart.parse(line) is None


@pytest.mark.parametrize("by, cause", [("operator", "dead-plan-run"),
                                       ("medic", "bad-code")])
def test_parse_refuses_a_by_or_cause_receipt_would_refuse(by, cause):
    """The reader and the writer agree on what a receipt is."""
    line = f"🔁 plan-run-restarted: DRE-9339 [run 46696542091] by={by} cause={cause}"
    assert plan_restart.parse(line) is None
    assert plan_restart.restarted([line], RUN) is False


def test_parse_refuses_a_line_that_is_not_one_at_all():
    for body in (None, "", "🔁 plan-run-restarted: DRE-9339 [run 46696542091]",
                 "🔁 plan-run-restarted: DRE-9339 [run x] by=medic cause=dead-plan-run"):
        assert plan_restart.parse(body) is None


# --- restarted -------------------------------------------------------------


def _bodies(*receipts) -> list[str]:
    return ["⏳ 1/5 plan", *receipts, "a person's comment"]


def test_restarted_for_the_receipts_own_run():
    body = plan_restart.receipt(EPIC, RUN, by="medic", cause="transient-infrastructure")
    assert plan_restart.restarted(_bodies(body), RUN) is True
    assert plan_restart.restarted(_bodies(body), str(RUN)) is True


def test_not_restarted_for_another_run_of_the_same_epic():
    body = plan_restart.receipt(EPIC, RUN, by="medic", cause="transient-infrastructure")
    assert plan_restart.restarted(_bodies(body), RUN + 1) is False
    assert plan_restart.restarted(_bodies(body), None) is False


def test_restarted_with_no_run_matches_only_no_run():
    body = plan_restart.receipt(EPIC, None, by="sweep", cause="no-plan-run")
    assert plan_restart.restarted(_bodies(body), None) is True
    assert plan_restart.restarted(_bodies(body), RUN) is False


def test_restarted_filters_on_cause_when_given():
    body = plan_restart.receipt(EPIC, RUN, by="medic", cause="transient-infrastructure")
    assert plan_restart.restarted(_bodies(body), RUN, cause="transient-infrastructure") is True
    assert plan_restart.restarted(_bodies(body), RUN, cause="credential-rotation") is False


def test_restarted_checks_the_epic_when_given():
    """The once-key is epic plus run, so a receipt on another epic's run with
    the same id is not this epic's restart."""
    body = plan_restart.receipt(EPIC, RUN, by="medic", cause="transient-infrastructure")
    assert plan_restart.restarted(_bodies(body), RUN, epic=EPIC) is True
    assert plan_restart.restarted(_bodies(body), RUN, epic="DRE-9340") is False
    none = plan_restart.receipt(EPIC, None, by="sweep", cause="no-plan-run")
    assert plan_restart.restarted(_bodies(none), None, epic="DRE-9340") is False


def test_restarted_reads_no_quoted_receipt_and_no_empty_thread():
    quoted = "see:\n" + plan_restart.receipt(EPIC, RUN, by="medic", cause="dead-plan-run")
    assert plan_restart.restarted(_bodies(quoted), RUN) is False
    assert plan_restart.restarted([], RUN) is False
    assert plan_restart.restarted([None, ""], RUN) is False


# --- the registry row ------------------------------------------------------


def test_the_registry_row_copies_the_epic_start_redispatched_shape():
    """The act starts a plan run that is expected to report back, so it is
    `dispatched` and takes that run's bound, as `epic-start-redispatched` does
    one step upstream — never `null`, which the console reads as parked."""
    doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
    row = next(a for a in doc["acts"] if a["name"] == "plan-run-restarted")
    assert row["tag"] == "plan-run-restarted"
    assert row["adopted"] is True
    assert row["kind"] == "recovery"
    assert row["state"] == "dispatched"
    assert row["next_actor"] == "plan.yml"
    assert row["discharges"] is None
    assert row["subscriber"] == "reconcile.yml"
    assert row["cadence_s"] == 6900
    assert "PLANNER_OWN_MINUTES" in row["cadence_why"]
    assert "tests/test_plan_critic_wiring.py" in row["cadence_why"]
    assert "unchanged" not in row["why"]
    assert row["emits"] == {"file": "scripts/plan_restart.py", "anchor": "def receipt("}
    for named in ("DRE-9481", "2026-12-01", "DRE-9339", "46696542091"):
        assert named in row["why"], named


def test_the_registry_has_no_problems_with_the_row():
    assert pipeline_act.problems() == []


def test_the_doc_carries_the_row_and_the_grammar():
    doc = (ROOT / "docs" / "pipeline-acts.md").read_text(encoding="utf-8")
    start = doc.index("`🔁 plan-run-restarted` (DRE-9486)")
    section = doc[start:doc.index("\n## ", start)]
    assert "| kind · state · next actor | `recovery` · `dispatched` · `plan.yml` |" in section
    assert "| cadence | `6900`" in section
    assert ("    🔁 plan-run-restarted: <epic> [run <id>] by=<medic|sweep> cause=<cause>"
            in section)
    assert "up to and including the bracket" in section
