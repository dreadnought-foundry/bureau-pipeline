"""RED-first: the planning census reads three planning numbers over a window (DRE-9681).

Epic DRE-9620 shortens the planner's instructions and is judged on three numbers read before and after the
change: how often each plan critic sends a plan back, how often a planned epic's child cards needed a fix round,
and what planning cost per epic. `scripts/planning_census.py count` reads them and prints one summary line.

  A. Against the fixtures, `count` prints the exact line the fixtures were built to give.
  B. The number of Linear requests does not grow with the number of planned epics.
  C. The planner's model receipts are read in one request filtered on both `startsWith` and `contains`.
  D. A rate over nothing prints `none`, and a window with no costed run prints `$?`.
  E. The cost fixture is cut from a real Agent Plan run's log, and each call in it is counted once.
  F. Both summary lines are declared in `config/proof-reach.json` against their scripts' `TAG`.
  G. The runbook names every marker by the constant it is read from.
  H. Linear is read in exactly the two functions the direct-reads ledger names.
  I. Only a comment the census's own Linear user wrote counts (DRE-9681 review, finding 2).
  J. A restarted run is costed over every attempt or not at all, a run with no jobs is counted, and a
     run list at the limit is named (DRE-9681 review, findings 1 and 4).

`gh` is a stub executable on PATH and Linear a stubbed `linear_ops.gql`: nothing here reaches a network.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planning_census.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import check_linear_reads  # noqa: E402
import dedupe_dispatch  # noqa: E402
import fix_handoff  # noqa: E402
import linear_ops  # noqa: E402
import model_fallback  # noqa: E402
import plan_critic  # noqa: E402
import planner_rules_once  # noqa: E402
import planning_census  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "planning_census"
LINEAR = json.loads((FIXTURES / "linear.json").read_text(encoding="utf-8"))
GH = json.loads((FIXTURES / "gh.json").read_text(encoding="utf-8"))
SINCE, UNTIL = "2026-11-15T00:00:00Z", "2026-12-07T00:00:00Z"

#: The line the fixtures were built to give, field by field:
#: - authors: every comment is the viewer's (`fleet-user`) but four. Another user's SEND_BACK round on
#:   DRE-9700, an authorless second-critic round on DRE-9700, another user's cycle line on DRE-9801 (whose
#:   child DRE-9802 would otherwise be read) and another user's receipt naming `planner-model-z` are left out.
#: - planned: DRE-9619 (twice, once re-planned) and DRE-9700; DRE-9999's cycle opens at the window's end.
#: - first critic: DRE-9619 SEND_BACK then PASS, DRE-9700 PASS. The one-off round, the round quoted inside a
#:   longer comment, the one quoted mid-sentence and the one before the window are left out.
#: - second critic: DRE-9619 SEND_BACK then PASS, DRE-9700 SEND_BACK then PASS.
#: - children: DRE-9621 merged with a `🧷 answers:` comment, DRE-9622 merged without one (the other card's
#:   branch the search also matched is left out), DRE-9623 not merged, DRE-9702's repo is not in the map and
#:   DRE-9703's pull requests `gh` refuses (both unresolved); DRE-9624 (PROOF) and DRE-9701 (no-code) are out.
#: - runs: 47602810196 names DRE-9619 and its log holds two calls, 2002 names DRE-9700 and `gh` refuses its
#:   log, 5005's job names `gh` refuses, 3003 names an epic not planned, 4004 opens at the window's end, and
#:   EveryBite/atlas cannot be listed at all. 6006 names DRE-9700 on attempt 2: $3.25 in attempt 1 and $2.50
#:   in attempt 2, both counted. 7007 has no jobs (canceled) and is counted, uncosted. 8008 names DRE-9619 on
#:   attempt 2 and `gh` refuses attempt 1's log, so it is uncosted, never costed at its last attempt alone.
#: - cost: $1.2435 on DRE-9619 and $5.75 on DRE-9700, two costed epics, $3.50 each.
#: - linear requests: the viewer, three comment reads, one children read.
#: - github requests: four run lists, seven job reads, five log reads, four pull-request reads.
EXPECTED = (
    "planning-census: window 2026-11-15T00:00:00Z..2026-12-07T00:00:00Z · epics planned 2"
    " · first critic rounds 3 send-backs 1 rate 0.333"
    " · second critic rounds 4 send-backs 2 rate 0.500"
    " · child build PRs merged 2 with a fix round 1 rate 0.500"
    " · children not merged 1 · children unresolved 2"
    " · plan runs 6 costed 2 · costed epics 2 · cost per planned epic $3.50"
    " · planner models planner-model-a,planner-model-b"
    " · linear requests 5 · github requests 20"
)

GH_STUB = r'''#!/usr/bin/env python3
import json, os, sys
argv = sys.argv[1:]
with open(os.environ["GH_STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(argv) + "\n")
doc = json.load(open(os.environ["GH_STUB_FIXTURE"], encoding="utf-8"))
for answer in doc["responses"]:
    if answer["argv"] == argv:
        if "file" in answer:
            path = os.path.join(os.path.dirname(os.environ["GH_STUB_FIXTURE"]), answer["file"])
            sys.stdout.write(open(path, encoding="utf-8").read())
        else:
            sys.stdout.write(answer.get("stdout", ""))
        sys.stderr.write(answer.get("stderr", ""))
        sys.exit(answer.get("rc", 0))
sys.stderr.write("gh stub: no answer for " + " ".join(argv) + "\n")
sys.exit(1)
'''


class LinearStub:
    """`linear_ops.gql`, answered from fixture comments and issues. It honors what Linear honors: a comment
    filter's `body.startsWith` and `body.contains` and its `createdAt` window, an issue filter's
    `parent.id.in`, and `first` and `after` as a page of that size after a cursor."""

    def __init__(self, comments, issues, viewer=LINEAR["viewer"]):
        self.comments, self.issues, self.viewer = comments, issues, viewer
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, query, variables=None, **_):
        variables = dict(variables or {})
        self.calls.append((query, variables))
        if "viewer" in query and "comments(" not in query:
            return {"viewer": {"id": self.viewer} if self.viewer else None}
        if "comments(" in query:
            body = variables["body"]
            found = [n for n in self.comments
                     if n["body"].startswith(body["startsWith"])
                     and ("contains" not in body or body["contains"] in n["body"])
                     and variables["since"] <= n["createdAt"] < variables["until"]]
            return {"comments": self._page(found, variables)}
        if "issues(" in query:
            ids = set(variables["ids"])
            found = [n for n in self.issues if n["parent"]["id"] in ids]
            return {"issues": self._page(found, variables)}
        raise AssertionError(f"unexpected Linear query: {query}")

    @staticmethod
    def _page(nodes, variables):
        start = int(variables.get("after") or 0)
        end = start + variables["first"]
        return {"nodes": nodes[start:end],
                "pageInfo": {"hasNextPage": end < len(nodes), "endCursor": str(end)}}


@pytest.fixture
def gh_stub(tmp_path, monkeypatch):
    """A `gh` on PATH answering from `gh.json`; returns the file each call's argv is logged to."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "gh"
    exe.write_text(GH_STUB, encoding="utf-8")
    exe.chmod(0o755)
    calls = tmp_path / "gh-calls.jsonl"
    calls.write_text("", encoding="utf-8")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("GH_STUB_LOG", str(calls))
    monkeypatch.setenv("GH_STUB_FIXTURE", str(FIXTURES / "gh.json"))
    repo_map = tmp_path / "repo-map.json"
    repo_map.write_text(json.dumps(GH["repo_map"]), encoding="utf-8")
    monkeypatch.setattr(planning_census, "REPO_MAP", repo_map)
    return calls


def _gh_calls(path: Path) -> list[list[str]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _linear(monkeypatch, comments=None, issues=None, viewer=LINEAR["viewer"]) -> LinearStub:
    stub = LinearStub(LINEAR["comments"] if comments is None else comments,
                      LINEAR["issues"] if issues is None else issues, viewer)
    monkeypatch.setattr(linear_ops, "gql", stub)
    # `viewer_id` keeps who a key is for the whole process; each stub is a fresh run.
    monkeypatch.setitem(linear_ops._budget, "viewers", {})
    return stub


def _count(capsys, since=SINCE, until=UNTIL) -> tuple[int, list[str], str]:
    code = planning_census.main(["count", "--since", since, "--until", until])
    out = capsys.readouterr()
    return code, [line for line in out.out.splitlines() if line.strip()], out.err


# ── A. the fixtures give the exact line ─────────────────────────────────────


def test_count_prints_the_line_the_fixtures_were_built_to_give(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    code, lines, _ = _count(capsys)
    assert code == 0
    assert lines == [EXPECTED]


def test_the_summary_line_opens_with_the_scripts_tag(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _, lines, _ = _count(capsys)
    assert planning_census.TAG == "planning-census:"
    assert lines[0].startswith(planning_census.TAG + " ")


def test_a_child_whose_slug_is_not_mapped_gets_no_gh_call(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _count(capsys)
    calls = _gh_calls(gh_stub)
    assert not [argv for argv in calls if any("DRE-9702" in a for a in argv)]
    # Neither left-out child is asked about either: neither has a build pull request.
    assert not [argv for argv in calls if any("DRE-9624" in a or "DRE-9701" in a for a in argv)]


def test_a_log_is_read_only_for_a_run_that_names_a_planned_epic(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _count(capsys)
    logs = [argv for argv in _gh_calls(gh_stub) if "--log" in argv]
    assert sorted(argv[2] for argv in logs) == ["2002", "47602810196", "6006", "6006", "8008"]
    # A run created at the window's end is never read at all.
    assert not [argv for argv in _gh_calls(gh_stub) if "4004" in argv]


def test_every_unreadable_thing_is_named_on_stderr_and_never_dropped(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _, _, err = _count(capsys)
    for named in ("EveryBite/atlas", "DRE-9702", "DRE-9703", "2002", "5005", "7007", "8008"):
        assert named in err, named


def test_the_github_requests_are_the_gh_calls_made(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _, lines, _ = _count(capsys)
    assert lines[0].endswith(f" · github requests {len(_gh_calls(gh_stub))}")


def test_a_failed_linear_read_prints_no_line_and_exits_1(gh_stub, monkeypatch, capsys):
    def refuse(query, variables=None, **_):
        raise RuntimeError("linear error: RATELIMITED")

    monkeypatch.setattr(linear_ops, "gql", refuse)
    code, lines, err = _count(capsys)
    assert code == 1
    assert lines == []
    assert "RATELIMITED" in err


# ── B. Linear requests do not grow with the number of epics ─────────────────


def _epics(n: int) -> tuple[list[dict], list[dict]]:
    comments, issues = [], []
    for i in range(n):
        ident = f"DRE-{20000 + i}"
        on = {"id": f"uuid-{ident}", "identifier": ident}
        me = {"id": LINEAR["viewer"]}
        comments.append({"body": plan_critic.cycle_marker(ident), "createdAt": "2026-11-20T00:00:00Z",
                         "user": me, "issue": on})
        comments.append({"body": plan_critic.marker(plan_critic.STAGE_PRE, 1, plan_critic.PASS),
                         "createdAt": "2026-11-20T01:00:00Z", "user": me, "issue": on})
        issues.append({"identifier": f"DRE-{30000 + i}", "title": "a build", "parent": on,
                       "labels": {"nodes": [{"name": "repo:unmapped"}]}})
    return comments, issues


def test_three_planned_epics_and_sixty_cost_the_same_linear_requests(gh_stub, monkeypatch, capsys):
    counts = {}
    for n in (3, 60):
        stub = _linear(monkeypatch, *_epics(n))
        _, lines, _ = _count(capsys)
        assert f" · epics planned {n} · " in lines[0]
        assert f" · children unresolved {n} · " in lines[0]
        counts[n] = len(stub.calls)
        assert f" · linear requests {counts[n]} · " in lines[0]
    assert counts[3] == counts[60]


# ── C. the planner's receipts, in one request with both filters ─────────────


def _receipts() -> list[dict]:
    on = {"id": "uuid-DRE-9619", "identifier": "DRE-9619"}
    out = []
    for i in range(1000):
        role = model_fallback.PLANNER_ROLE if i % 25 == 0 else "engineer"
        out.append({"body": f"🧠 {model_fallback.MARKER_PREFIX} model-{i % 3} — {role} agent starting",
                    "createdAt": "2026-11-20T00:00:00Z", "user": {"id": LINEAR["viewer"]}, "issue": on})
    return out


def test_the_model_read_sends_one_request_filtered_on_both_and_first_is_page_size(monkeypatch):
    receipts = _receipts()
    assert len(receipts) == 1000
    assert sum(f"{model_fallback.PLANNER_ROLE} agent starting" in r["body"] for r in receipts) == 40
    stub = _linear(monkeypatch, receipts, [])
    got = planning_census.read_models(SINCE, UNTIL, {"DRE-9619"}, LINEAR["viewer"])
    assert len(stub.calls) == 1
    _, variables = stub.calls[0]
    assert variables["body"] == {
        "startsWith": "🧠 " + model_fallback.MARKER_PREFIX,
        "contains": f"{model_fallback.PLANNER_ROLE} agent starting",
    }
    assert planning_census.PAGE_SIZE == 100
    assert variables["first"] == planning_census.PAGE_SIZE
    assert got == ["model-0", "model-1", "model-2"]


def test_read_comments_without_contains_sends_startswith_alone(monkeypatch):
    stub = _linear(monkeypatch, _receipts(), [])
    nodes = planning_census.read_comments("🧠 " + model_fallback.MARKER_PREFIX, SINCE, UNTIL)
    assert len(nodes) == 1000
    assert len(stub.calls) == 10
    assert all(v["body"] == {"startsWith": "🧠 " + model_fallback.MARKER_PREFIX} for _, v in stub.calls)
    assert all(v["first"] == 100 for _, v in stub.calls)


# ── D. nothing to divide ────────────────────────────────────────────────────


def test_an_empty_window_prints_none_for_every_rate_and_cost_unknown(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch, [], [])
    code, lines, _ = _count(capsys, "2027-01-01T00:00:00Z", "2027-01-02T00:00:00Z")
    assert code == 0
    line = lines[0]
    assert " · first critic rounds 0 send-backs 0 rate none · " in line
    assert " · second critic rounds 0 send-backs 0 rate none · " in line
    assert " · child build PRs merged 0 with a fix round 0 rate none · " in line
    assert " · costed epics 0 · cost per planned epic $? · " in line
    assert " · planner models none · " in line
    assert " rate 0" not in line


def test_a_rate_is_three_places_or_none():
    assert planning_census.rate_text(0, 0) == "none"
    assert planning_census.rate_text(1, 3) == "0.333"
    assert planning_census.rate_text(0, 4) == "0.000"
    assert planning_census.rate_text(2, 2) == "1.000"


# ── E. the cost fixture is a real run's log, each call counted once ─────────


def test_the_cost_fixture_names_its_real_run():
    meta = GH["cost_log"]
    assert meta["run_id"] == 47602810196
    assert str(meta["run_id"]) in meta["file"]
    text = (FIXTURES / meta["file"]).read_text(encoding="utf-8")
    assert f"{dedupe_dispatch.PLAN_JOB_MARKER} {meta['card']}" in text


def test_the_real_logs_two_cost_lines_are_two_calls_summed():
    text = (FIXTURES / GH["cost_log"]["file"]).read_text(encoding="utf-8")
    assert text.count('"total_cost_usd"') == 2
    calls = planning_census.log_calls(text)
    assert len(calls) == 2
    assert planning_census.log_cost(text) == pytest.approx(0.35500849999999995 + 0.8885115)


def test_one_call_printed_twice_is_counted_once():
    text = (FIXTURES / GH["cost_log"]["file"]).read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    first_call = lines[:30]
    assert sum('"total_cost_usd"' in line for line in first_call) == 1
    twice = text + "".join(first_call)
    assert twice.count('"total_cost_usd"') == 3
    assert len(planning_census.log_calls(twice)) == 2
    assert planning_census.log_cost(twice) == pytest.approx(0.35500849999999995 + 0.8885115)


def test_a_log_with_no_cost_line_has_no_cost():
    assert planning_census.log_cost("call / bureau-card: DRE-1\tstep\tnothing printed\n") is None


# ── F. both summary lines are within proof reach ────────────────────────────


def test_both_summary_lines_are_declared_against_their_tag():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
    by_tag = {e["tag"]: e for e in doc["log_lines"]}
    for module, path in ((planning_census, "scripts/planning_census.py"),
                         (planner_rules_once, "scripts/planner_rules_once.py")):
        entry = by_tag[module.TAG]
        assert list(entry) == ["tag", "printed_by", "constant", "when"]
        assert entry["printed_by"] == path
        assert entry["constant"] == "TAG"
        assert entry["tag"] == getattr(module, entry["constant"])


def test_proof_reach_check_passes():
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "proof_reach.py"), "check"],
                          capture_output=True, text=True, cwd=ROOT, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


# ── G. the runbook names markers by their constants ─────────────────────────


def test_the_runbook_names_every_marker_by_its_constant_never_its_value():
    doc = (ROOT / "docs" / "planning-census.md").read_text(encoding="utf-8")
    for name, value in (("plan_critic.MARKER_PREFIX", plan_critic.MARKER_PREFIX),
                        ("plan_critic.CYCLE_PREFIX", plan_critic.CYCLE_PREFIX),
                        ("fix_handoff.ATTRIBUTION_TAG", fix_handoff.ATTRIBUTION_TAG),
                        ("model_fallback.MARKER_PREFIX", model_fallback.MARKER_PREFIX),
                        ("model_fallback.PLANNER_ROLE", None),
                        ("dedupe_dispatch.PLAN_JOB_MARKER", dedupe_dispatch.PLAN_JOB_MARKER),
                        ("planning_census.TAG", planning_census.TAG),
                        ("plan_critic.STAGE_PRE", None),
                        ("plan_critic.STAGE_POST", None)):
        assert f"`{name}`" in doc, name
        if value is not None:
            assert value not in doc, value
    for word in ("unresolved", "uncosted"):
        assert f"`{word}`" in doc, word


def test_the_census_reads_the_markers_off_their_modules_not_copies():
    source = (ROOT / "scripts" / "planning_census.py").read_text(encoding="utf-8")
    for value in (plan_critic.MARKER_PREFIX, plan_critic.CYCLE_PREFIX, fix_handoff.ATTRIBUTION_TAG,
                  model_fallback.MARKER_PREFIX, dedupe_dispatch.PLAN_JOB_MARKER):
        assert value not in source, value


# ── H. Linear is read in exactly the two ledger's functions ─────────────────


def test_the_scan_finds_exactly_the_two_kept_sites():
    sites = sorted(s.name for s in check_linear_reads.scan_scripts(ROOT)
                   if s.path == "scripts/planning_census.py")
    assert sites == ["planning_census.read_children", "planning_census.read_comments"]
    ledger = json.loads((ROOT / "config" / "linear-direct-reads.json").read_text(encoding="utf-8"))
    rows = {row["caller"]: row for row in ledger["reads"]}
    for site in sites:
        assert rows[site]["class"] == "kept"
        assert rows[site]["card"] == "DRE-9688"
    for name in ("read_comments", "read_children"):
        doc = getattr(planning_census, name).__doc__ or ""
        assert check_linear_reads.STAYS_MARK not in doc, name


# ── I. only the census's own Linear user's comments count ───────────────────


def test_the_comment_query_selects_each_comments_author():
    assert "user { id }" in planning_census.COMMENTS_QUERY


def test_a_marker_cycle_or_receipt_another_user_wrote_never_reaches_the_line(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _, lines, err = _count(capsys)
    line = lines[0]
    # Counted, they would read: first critic 4 / 2, second critic 5 / 3, three epics, model z.
    assert " · first critic rounds 3 send-backs 1 rate 0.333 · " in line
    assert " · second critic rounds 4 send-backs 2 rate 0.500 · " in line
    assert " · epics planned 2 · " in line
    assert "planner-model-z" not in line
    assert not [argv for argv in _gh_calls(gh_stub) if any("DRE-9802" in a for a in argv)]
    # Nothing left out is silent: each read names how many comments it left out.
    assert "2 critic round comment(s)" in err
    assert "1 cycle comment(s)" in err
    assert "1 model receipt comment(s)" in err


def test_the_same_comments_written_by_another_key_count_nothing(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch, viewer="operator-tools")
    code, lines, err = _count(capsys)
    assert code == 0
    assert " · epics planned 0 · first critic rounds 0 send-backs 0 rate none · " in lines[0]
    assert "not written by this key's Linear user" in err


def test_a_viewer_linear_does_not_name_prints_no_line_and_exits_1(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch, viewer=None)
    code, lines, err = _count(capsys)
    assert code == 1
    assert lines == []
    assert "viewer" in err
    assert _gh_calls(gh_stub) == []


def test_the_viewer_is_read_once_per_run(gh_stub, monkeypatch, capsys):
    stub = _linear(monkeypatch)
    _count(capsys)
    viewer_reads = [q for q, _ in stub.calls if "viewer" in q and "comments(" not in q]
    assert len(viewer_reads) == 1


# ── J. attempts, jobless runs and the run limit ─────────────────────────────


def test_a_restarted_run_sums_every_attempts_calls(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _count(capsys)
    reads = [argv for argv in _gh_calls(gh_stub) if argv[:3] == ["run", "view", "6006"] and "--log" in argv]
    assert ["run", "view", "6006", "--repo", "dreadnought-foundry/bureau-pipeline", "--attempt", "1",
            "--log"] in reads
    assert ["run", "view", "6006", "--repo", "dreadnought-foundry/bureau-pipeline", "--log"] in reads
    repos = {"bureau-pipeline": "dreadnought-foundry/bureau-pipeline"}
    since = planning_census.classifier_cost._moment(SINCE)
    until = planning_census.classifier_cost._moment(UNTIL)
    runs, costed, cost = planning_census.plan_costs(repos, {"DRE-9700": ""}, SINCE, UNTIL, since, until)
    assert cost == {"DRE-9700": pytest.approx(3.25 + 2.5)}
    assert costed == 1


def test_a_run_with_an_attempt_unread_is_uncosted_and_named(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _, _, err = _count(capsys)
    named = [line for line in err.splitlines() if "8008" in line]
    assert named and "attempt 1 of 2" in named[0], err
    repos = {"bureau-pipeline": "dreadnought-foundry/bureau-pipeline"}
    since = planning_census.classifier_cost._moment(SINCE)
    until = planning_census.classifier_cost._moment(UNTIL)
    runs, costed, cost = planning_census.plan_costs(repos, {"DRE-9619": ""}, SINCE, UNTIL, since, until)
    # 47602810196 and 8008 name DRE-9619; only the first is costed, and only at its own dollars.
    assert costed == 1
    assert cost == {"DRE-9619": pytest.approx(0.35500849999999995 + 0.8885115)}


def test_a_run_whose_jobs_name_no_card_is_counted_and_named(gh_stub, monkeypatch, capsys):
    _linear(monkeypatch)
    _, _, err = _count(capsys)
    named = [line for line in err.splitlines() if "run 7007" in line]
    assert named and "no card" in named[0], err
    repos = {"bureau-pipeline": "dreadnought-foundry/bureau-pipeline"}
    since = planning_census.classifier_cost._moment(SINCE)
    until = planning_census.classifier_cost._moment(UNTIL)
    runs, costed, _ = planning_census.plan_costs(repos, {}, SINCE, UNTIL, since, until)
    # Nothing is planned, so only the run whose card cannot be told (7007) is counted.
    assert (runs, costed) == (1, 0)


def test_a_run_list_at_the_limit_is_named(monkeypatch, capsys):
    listed = [{"databaseId": i, "createdAt": "2026-11-20T00:00:00Z"} for i in range(3)]

    def fake(args):
        if args[:2] == ["run", "list"]:
            return listed, ""
        return {"jobs": [], "attempt": 1}, ""

    monkeypatch.setattr(planning_census, "RUN_LIMIT", "3")
    monkeypatch.setattr(planning_census, "_gh_json", fake)
    since = planning_census.classifier_cost._moment(SINCE)
    until = planning_census.classifier_cost._moment(UNTIL)
    planning_census.plan_costs({"x": "o/x"}, {}, SINCE, UNTIL, since, until)
    err = capsys.readouterr().err
    assert "o/x" in err and "limit of 3" in err, err
    monkeypatch.setattr(planning_census, "RUN_LIMIT", "4")
    planning_census.plan_costs({"x": "o/x"}, {}, SINCE, UNTIL, since, until)
    assert "limit" not in capsys.readouterr().err


# ── K. `count --by-arm`: the planner sweep's arms, one line each (DRE-9858) ─────
#
# The fixture below is built from the receipts' producers where they are on `main` (`planner_sweep.line`,
# `plan_critic.marker`, `plan_critic.cycle_marker`) and from the cost-receipt card's contract (DRE-9857) for the
# `💵 planner-cost:` line. Every epic is planned in the window unless its comment says otherwise.

import planner_sweep  # noqa: E402

FABLE, OPUS, FABLE51, SONNET = "claude-fable-5-2", "claude-opus-5-5", "claude-fable-5-1", "claude-sonnet-5-5"
WALK = [OPUS, FABLE51]
AT = "2026-11-20T00:00:00Z"
AFTER_UNTIL = "2026-12-07T06:00:00Z"
VIEWER = LINEAR["viewer"]


def _c(epic: str, body: str, at: str = AT, user: str | None = VIEWER) -> dict:
    return {"body": body, "createdAt": at, "user": {"id": user} if user else None,
            "issue": {"id": f"uuid-{epic}", "identifier": epic}}


def _cycle(epic: str) -> dict:
    return _c(epic, plan_critic.cycle_marker(epic))


def _round(epic: str, stage: str, n: int, result: str) -> dict:
    return _c(epic, plan_critic.marker(stage, n, result))


def _sweep(epic: str, arm: str, model: str, *, walk=WALK, level=None, ladder=OPUS, at=AT,
           user=VIEWER) -> dict:
    """The plan route's `🧠 model-attempt:` receipt carrying the selection note and its `planner-sweep:` line,
    the way `model_fallback.selection_note` writes it."""
    level = level or ("high" if arm == planner_sweep.HELD else arm)
    line = planner_sweep.line(epic, arm, FABLE, model, level, walk)
    if arm == planner_sweep.HELD:
        note = f"model-policy: {model} chosen for planner (frontier kind)"
    else:
        note = (f"model-policy: {model} chosen for planner (frontier kind) by the planner sweep — the ladder's "
                f"own choice was {ladder}")
    return _c(epic, f"🧠 {model_fallback.MARKER_PREFIX} {model} — planner agent starting. {note} · {line}"
                    f" · model-home: read", at, user)


def _unswept(epic: str, model: str = OPUS) -> dict:
    return _c(epic, f"🧠 {model_fallback.MARKER_PREFIX} {model} — planner agent starting. model-policy: {model} "
                    f"chosen for planner (frontier kind) · model-home: read")


def _cost(epic: str, *, models: str, answered: str, inp: int = 0, out: int = 0, planner: float = 0.0,
          critics: float = 0.0, unread: int = 0, at: str = AT, user: str | None = VIEWER, run: str = "1") -> dict:
    return _c(epic, f"💵 planner-cost: epic={epic} run={run} attempt=1 planner_models={models} "
                    f"planner_answered={answered} planner_input_tokens={inp} planner_output_tokens={out} "
                    f"planner_cache_read_tokens=7 planner_cache_write_tokens=3 planner_cost_usd={planner:.4f} "
                    f"critics_cost_usd={critics:.4f} unread={unread}", at, user)


PRE, POST, PASS, BACK = plan_critic.STAGE_PRE, plan_critic.STAGE_POST, plan_critic.PASS, plan_critic.SEND_BACK

#: The by-arm fixture, epic by epic:
#: - held: DRE-10001 (two receipts on `claude-opus-5-5`, walk opening it; $1.50 + $0.50, 1000/200 tokens; first
#:   critic SEND_BACK then PASS, second critic PASS) and DRE-10002 (the ladder chose `claude-fable-5-1`, so it is
#:   off model; $0.90 + $0.30, 800/100 tokens; first critic PASS). Another user's receipt puts DRE-10001 on
#:   `medium`; it is left out, so DRE-10001 is not mixed.
#: - medium: DRE-10003 (all three readings `claude-fable-5-2`; $2.00 + $1.00, 3000/600 tokens; first critic PASS,
#:   second SEND_BACK then PASS; a receipt after `--until` names Opus at $9 and another user's names Opus at $50,
#:   and neither is read) and DRE-10004 (a capacity retry: `planner_models` lists Opus beside Fable, so off
#:   model; `unread=1`, so uncosted).
#: - xhigh: DRE-10005 (the in-step fall: `planner_answered=claude-opus-5-5`, off model; $3.00 + $0.60, 2000/400
#:   tokens) and DRE-10006 (two walks, off model with nothing else to name; no cost receipt, uncosted).
#: - unswept: DRE-10007 (no `planner-sweep:` line; $1.00 + $0.25, 500/50; first critic SEND_BACK then PASS).
#: - mixed: DRE-10008 (one receipt on `held`, one on `medium`): in no line, named once on stderr.
#: - the `from` edge: DRE-10009 has no cycle line in the window and two cost receipts naming Fable ($0.70 + $0.20,
#:   $0.30 + $0.10): one edge line. DRE-10010, a one-off revised on the ladder (Opus only), prints none.
BY_ARM_COMMENTS = [
    *(_cycle(f"DRE-{n}") for n in range(10001, 10009)),
    _sweep("DRE-10001", "held", OPUS), _sweep("DRE-10001", "held", OPUS),
    _sweep("DRE-10001", "medium", FABLE, user="someone-else"),
    _cost("DRE-10001", models=OPUS, answered=OPUS, inp=1000, out=200, planner=1.5, critics=0.5),
    _round("DRE-10001", PRE, 1, BACK), _round("DRE-10001", PRE, 2, PASS), _round("DRE-10001", POST, 1, PASS),
    _sweep("DRE-10002", "held", FABLE51),
    _cost("DRE-10002", models=FABLE51, answered=FABLE51, inp=800, out=100, planner=0.9, critics=0.3),
    _round("DRE-10002", PRE, 1, PASS),
    _sweep("DRE-10003", "medium", FABLE),
    _cost("DRE-10003", models=FABLE, answered=FABLE, inp=3000, out=600, planner=2.0, critics=1.0),
    _cost("DRE-10003", models=OPUS, answered=OPUS, inp=9000, out=900, planner=9.0, critics=1.0, at=AFTER_UNTIL),
    _cost("DRE-10003", models=OPUS, answered=OPUS, inp=50000, out=5000, planner=50.0, critics=5.0,
          user="someone-else"),
    _round("DRE-10003", PRE, 1, PASS), _round("DRE-10003", POST, 1, BACK), _round("DRE-10003", POST, 2, PASS),
    _sweep("DRE-10004", "medium", FABLE),
    _cost("DRE-10004", models=f"{FABLE},{OPUS}", answered=f"{FABLE},{OPUS}", inp=4000, out=400, planner=4.0,
          critics=1.0, unread=1),
    _sweep("DRE-10005", "xhigh", FABLE),
    _cost("DRE-10005", models=FABLE, answered=OPUS, inp=2000, out=400, planner=3.0, critics=0.6),
    _sweep("DRE-10006", "xhigh", FABLE), _sweep("DRE-10006", "xhigh", FABLE, walk=[OPUS, SONNET]),
    _unswept("DRE-10007"),
    _cost("DRE-10007", models=OPUS, answered=OPUS, inp=500, out=50, planner=1.0, critics=0.25),
    _round("DRE-10007", PRE, 1, BACK), _round("DRE-10007", PRE, 2, PASS),
    _sweep("DRE-10008", "held", OPUS), _sweep("DRE-10008", "medium", FABLE),
    _cost("DRE-10008", models=f"{OPUS},{FABLE}", answered=f"{OPUS},{FABLE}", planner=5.0, critics=1.0),
    _round("DRE-10008", PRE, 1, PASS),
    _c("DRE-10009", plan_critic.cycle_marker("DRE-10009"), at="2026-11-10T00:00:00Z"),
    _cost("DRE-10009", models=FABLE, answered=FABLE, planner=0.7, critics=0.2, run="91"),
    _cost("DRE-10009", models=FABLE, answered=FABLE, planner=0.3, critics=0.1, run="92"),
    _cost("DRE-10010", models=OPUS, answered=OPUS, planner=0.4, critics=0.1),
]

_WALK_TEXT = f"{OPUS},{FABLE51}"
BY_ARM_EXPECTED = [
    f"planner-sweep-census: arm=held sweep_model={FABLE} level=high · epics planned 2 · off model 1"
    f" · walks {_WALK_TEXT} · ladder {FABLE51},{OPUS}"
    " · first critic rounds 3 send-backs 1 rate 0.333 · second critic rounds 1 send-backs 0 rate 0.000"
    " · costed epics 2 · uncosted epics 0 · planner input tokens per planned epic 900"
    " · planner output tokens per planned epic 150 · planner cost per planned epic $1.20"
    " · critics cost per planned epic $0.40 · planning cost per planned epic $1.60",
    f"planner-sweep-census: arm=medium sweep_model={FABLE} level=medium · epics planned 2 · off model 1"
    f" · walks {_WALK_TEXT} · ladder {OPUS}"
    " · first critic rounds 1 send-backs 0 rate 0.000 · second critic rounds 2 send-backs 1 rate 0.500"
    " · costed epics 1 · uncosted epics 1 · planner input tokens per planned epic 3000"
    " · planner output tokens per planned epic 600 · planner cost per planned epic $2.00"
    " · critics cost per planned epic $1.00 · planning cost per planned epic $3.00",
    f"planner-sweep-census: arm=xhigh sweep_model={FABLE} level=xhigh · epics planned 2 · off model 2"
    f" · walks {_WALK_TEXT} | {OPUS},{SONNET} · ladder {OPUS}"
    " · first critic rounds 0 send-backs 0 rate none · second critic rounds 0 send-backs 0 rate none"
    " · costed epics 1 · uncosted epics 1 · planner input tokens per planned epic 2000"
    " · planner output tokens per planned epic 400 · planner cost per planned epic $3.00"
    " · critics cost per planned epic $0.60 · planning cost per planned epic $3.60",
    "planner-sweep-census: arm=unswept sweep_model=none level=none · epics planned 1 · off model 0"
    f" · walks none · ladder {OPUS}"
    " · first critic rounds 2 send-backs 1 rate 0.500 · second critic rounds 0 send-backs 0 rate none"
    " · costed epics 1 · uncosted epics 0 · planner input tokens per planned epic 500"
    " · planner output tokens per planned epic 50 · planner cost per planned epic $1.00"
    " · critics cost per planned epic $0.25 · planning cost per planned epic $1.25",
]

BY_ARM_OFF_MODEL = [
    f"planner-sweep-off-model: epic=DRE-10002 arm=held expected={OPUS} got={FABLE51}",
    f"planner-sweep-off-model: epic=DRE-10004 arm=medium expected={FABLE} got={OPUS}",
    f"planner-sweep-off-model: epic=DRE-10005 arm=xhigh expected={FABLE} got={OPUS}",
    f"planner-sweep-off-model: epic=DRE-10006 arm=xhigh expected={FABLE} got=none",
]
BY_ARM_MIXED = ["planner-sweep-mixed: epic=DRE-10008 arms=held,medium"]
BY_ARM_EDGE = [f"planner-sweep-edge: epic=DRE-10009 receipts=2 planner_models={FABLE}"
               " planner_cost_usd=1.0000 critics_cost_usd=0.3000"]


@pytest.fixture
def declared(tmp_path, monkeypatch):
    """bureau-pipeline's `config/planner-sweep.json`, declaring Fable 5.2 on three arms over the window."""
    path = tmp_path / "planner-sweep.json"
    path.write_text(json.dumps({"model": FABLE, "arms": ["held", "medium", "xhigh"],
                                "from": "2026-11-15", "until": "2026-12-06"}), encoding="utf-8")
    monkeypatch.setattr(planner_sweep, "SWEEP_PATH", path)
    return path


@pytest.fixture
def undeclared(tmp_path, monkeypatch):
    monkeypatch.setattr(planner_sweep, "SWEEP_PATH", tmp_path / "absent" / "planner-sweep.json")


def _by_arm(capsys, flag=True) -> tuple[int, list[str], list[str]]:
    argv = ["count", "--since", SINCE, "--until", UNTIL] + (["--by-arm"] if flag else [])
    code = planning_census.main(argv)
    out = capsys.readouterr()
    return code, [line for line in out.out.splitlines() if line.strip()], out.err.splitlines()


def _tagged(err: list[str], tag: str) -> list[str]:
    return [line for line in err if line.startswith(tag + " ")]


def test_the_by_arm_tags_are_the_contracts():
    assert planning_census.ARM_TAG == "planner-sweep-census:"
    assert planning_census.OFF_MODEL_TAG == "planner-sweep-off-model:"
    assert planning_census.MIXED_TAG == "planner-sweep-mixed:"
    assert planning_census.EDGE_TAG == "planner-sweep-edge:"


def test_by_arm_prints_the_unchanged_summary_line_then_one_line_per_arm(gh_stub, declared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    code, plain, _ = _by_arm(capsys, flag=False)
    assert code == 0 and len(plain) == 1
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    code, lines, _ = _by_arm(capsys)
    assert code == 0
    assert lines[0] == plain[0]
    assert lines[1:] == BY_ARM_EXPECTED


def test_each_off_model_epic_is_named_on_stderr_once(gh_stub, declared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _, _, err = _by_arm(capsys)
    assert _tagged(err, planning_census.OFF_MODEL_TAG) == BY_ARM_OFF_MODEL
    # The held epic on the Opus baseline and the level-arm epic on Fable in all three readings are not named.
    assert not [line for line in err if "DRE-10001 " in line or "DRE-10003 " in line]


def test_the_mixed_epic_is_named_once_in_the_contract_order_of_its_arms(gh_stub, declared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _, lines, err = _by_arm(capsys)
    assert _tagged(err, planning_census.MIXED_TAG) == BY_ARM_MIXED
    assert not [line for line in lines[1:] if "DRE-10008" in line]


def test_the_from_edge_card_is_named_once_and_in_no_arm_line(gh_stub, declared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _, lines, err = _by_arm(capsys)
    assert _tagged(err, planning_census.EDGE_TAG) == BY_ARM_EDGE
    # The one-off revised on the ladder names no declared model, so it gets no edge line.
    assert not [line for line in err if "DRE-10010" in line]
    # Neither card is a planned epic of the window, so neither moves an arm line's epic count.
    assert sum(int(line.split(" · epics planned ")[1].split(" ")[0]) for line in lines[1:]) == 7


def test_with_no_declaration_no_edge_line_is_printed(gh_stub, undeclared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    code, lines, err = _by_arm(capsys)
    assert code == 0
    assert lines[1:] == BY_ARM_EXPECTED
    assert _tagged(err, planning_census.EDGE_TAG) == []


def test_a_declaration_that_fails_its_checks_prints_no_edge_line(gh_stub, tmp_path, monkeypatch, capsys):
    path = tmp_path / "planner-sweep.json"
    path.write_text(json.dumps({"model": FABLE, "arms": ["held"], "from": "2026-11-15",
                                "until": "2026-12-06"}), encoding="utf-8")
    monkeypatch.setattr(planner_sweep, "SWEEP_PATH", path)
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    code, lines, err = _by_arm(capsys)
    assert code == 0 and lines[1:] == BY_ARM_EXPECTED
    assert _tagged(err, planning_census.EDGE_TAG) == []


def test_an_edge_card_with_an_unreadable_receipt_prints_unknown_costs(gh_stub, declared, monkeypatch, capsys):
    # DRE-10011: one readable receipt ($0.50 + $0.20) and one whose numbers cannot be read. DRE-10012: one
    # readable receipt and one carrying `unread=1`. Neither is a planned epic; both name the declared model.
    # Summed as read, each would show $0.50 + $0.20 and understate its spend, so both print `?`.
    unreadable = _c("DRE-10011", f"💵 planner-cost: epic=DRE-10011 run=94 attempt=1 planner_models={FABLE} "
                                 f"planner_answered={FABLE} planner_input_tokens=10 planner_output_tokens=2 "
                                 f"planner_cost_usd=n/a critics_cost_usd=n/a unread=0")
    comments = [*BY_ARM_COMMENTS,
                _cost("DRE-10011", models=FABLE, answered=FABLE, planner=0.5, critics=0.2, run="93"),
                unreadable,
                _cost("DRE-10012", models=FABLE, answered=FABLE, planner=0.5, critics=0.2, run="95"),
                _cost("DRE-10012", models=FABLE, answered=FABLE, planner=0.4, critics=0.1, unread=1, run="96")]
    _linear(monkeypatch, comments, [])
    _, lines, err = _by_arm(capsys)
    assert _tagged(err, planning_census.EDGE_TAG) == [
        *BY_ARM_EDGE,
        f"planner-sweep-edge: epic=DRE-10011 receipts=2 planner_models={FABLE} planner_cost_usd=? critics_cost_usd=?",
        f"planner-sweep-edge: epic=DRE-10012 receipts=2 planner_models={FABLE} planner_cost_usd=? critics_cost_usd=?",
    ]
    # The note names the unread receipt, but claims `uncosted` only of a planned epic.
    assert "planning_census: a cost receipt on DRE-10011 could not be read" in err
    assert not [line for line in err if "DRE-10011 is uncosted" in line]
    assert lines[1:] == BY_ARM_EXPECTED


def test_an_unreadable_receipt_on_a_planned_epic_is_noted_as_uncosted(gh_stub, undeclared, monkeypatch, capsys):
    comments = _small([
        _sweep("DRE-14101", "medium", FABLE),
        _c("DRE-14101", f"💵 planner-cost: epic=DRE-14101 run=1 attempt=1 planner_models={FABLE} "
                        f"planner_answered={FABLE} planner_input_tokens=10 planner_output_tokens=2 "
                        f"planner_cost_usd=n/a critics_cost_usd=0.1000 unread=0"),
    ])
    _linear(monkeypatch, comments, [])
    _, lines, err = _by_arm(capsys)
    assert "planning_census: a cost receipt on DRE-14101 could not be read — DRE-14101 is uncosted" in err
    assert " · costed epics 0 · uncosted epics 1 · " in lines[1]


def _small(comments: list[dict]) -> list[dict]:
    """Cycle lines for every epic the comments are on, then the comments."""
    epics = sorted({c["issue"]["identifier"] for c in comments})
    return [*(_cycle(e) for e in epics), *comments]


def test_the_in_step_fall_and_an_unknown_answer_are_off_model(gh_stub, undeclared, monkeypatch, capsys):
    comments = _small([
        _sweep("DRE-11001", "medium", FABLE),
        _cost("DRE-11001", models=FABLE, answered=OPUS, planner=1.0),
        _sweep("DRE-11002", "held", OPUS),
        _cost("DRE-11002", models=OPUS, answered=f"{OPUS},{FABLE51}", planner=1.0),
        _sweep("DRE-11003", "medium", FABLE),
        _cost("DRE-11003", models=FABLE, answered="unknown", planner=1.0),
        _sweep("DRE-11004", "medium", FABLE),
        _cost("DRE-11004", models=FABLE, answered=FABLE, planner=1.0),
    ])
    _linear(monkeypatch, comments, [])
    _, lines, err = _by_arm(capsys)
    assert _tagged(err, planning_census.OFF_MODEL_TAG) == [
        f"planner-sweep-off-model: epic=DRE-11002 arm=held expected={OPUS} got={FABLE51}",
        f"planner-sweep-off-model: epic=DRE-11001 arm=medium expected={FABLE} got={OPUS}",
        f"planner-sweep-off-model: epic=DRE-11003 arm=medium expected={FABLE} got=unknown",
    ]
    assert " · epics planned 1 · off model 1 · " in lines[1] and "arm=held " in lines[1]
    assert " · epics planned 3 · off model 2 · " in lines[2] and "arm=medium " in lines[2]


def test_a_run_with_no_off_model_or_mixed_epic_prints_neither_line(gh_stub, undeclared, monkeypatch, capsys):
    comments = _small([
        _sweep("DRE-12001", "held", OPUS),
        _cost("DRE-12001", models=OPUS, answered=OPUS, planner=1.0),
        _sweep("DRE-12002", "medium", FABLE),
        _cost("DRE-12002", models=FABLE, answered=FABLE, planner=1.0),
    ])
    _linear(monkeypatch, comments, [])
    code, lines, err = _by_arm(capsys)
    assert code == 0 and len(lines) == 3
    assert _tagged(err, planning_census.OFF_MODEL_TAG) == []
    assert _tagged(err, planning_census.MIXED_TAG) == []
    assert " · off model 0 · " in lines[1] and " · off model 0 · " in lines[2]


def test_the_walks_field_lists_each_distinct_walk_once(gh_stub, undeclared, monkeypatch, capsys):
    comments = _small([_sweep("DRE-13001", "held", OPUS), _sweep("DRE-13001", "held", OPUS),
                       _sweep("DRE-13002", "held", OPUS)])
    _linear(monkeypatch, comments, [])
    _, lines, err = _by_arm(capsys)
    assert f" · off model 0 · walks {_WALK_TEXT} · ladder {OPUS} · " in lines[1]
    assert _tagged(err, planning_census.OFF_MODEL_TAG) == []


def test_an_arm_with_no_costed_epic_prints_unknown_costs(gh_stub, undeclared, monkeypatch, capsys):
    comments = _small([
        _sweep("DRE-14001", "medium", FABLE),
        _sweep("DRE-14002", "medium", FABLE),
        _cost("DRE-14002", models=FABLE, answered=FABLE, inp=100, out=10, planner=1.0, critics=1.0, unread=1),
    ])
    _linear(monkeypatch, comments, [])
    _, lines, _ = _by_arm(capsys)
    assert lines[1].endswith(
        " · costed epics 0 · uncosted epics 2 · planner input tokens per planned epic none"
        " · planner output tokens per planned epic none · planner cost per planned epic $?"
        " · critics cost per planned epic $? · planning cost per planned epic $?")


def test_the_until_edge_epic_keeps_its_arm_and_its_in_window_cost(gh_stub, declared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _, lines, err = _by_arm(capsys)
    medium = next(line for line in lines if " arm=medium " in line)
    # Read, the receipt after `--until` would make DRE-10003 off model and put $9 + $1 on the arm.
    assert " · off model 1 · " in medium
    assert " · planning cost per planned epic $3.00" in medium
    assert not [line for line in err if "epic=DRE-10003 " in line]


def test_another_users_receipts_move_no_figure(gh_stub, declared, monkeypatch, capsys):
    mine = [c for c in BY_ARM_COMMENTS if (c["user"] or {}).get("id") == VIEWER]
    assert len(mine) == len(BY_ARM_COMMENTS) - 2
    _linear(monkeypatch, mine, [])
    _, only_mine, err_mine = _by_arm(capsys)
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _, lines, err = _by_arm(capsys)
    assert lines[1:] == only_mine[1:] == BY_ARM_EXPECTED
    for tag in (planning_census.OFF_MODEL_TAG, planning_census.MIXED_TAG, planning_census.EDGE_TAG):
        assert _tagged(err, tag) == _tagged(err_mine, tag)
    assert any("cost receipt comment(s) left out" in line for line in err)


def test_by_arm_makes_no_gh_call_beyond_count(gh_stub, declared, monkeypatch, capsys):
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _by_arm(capsys, flag=False)
    without = _gh_calls(gh_stub)
    gh_stub.write_text("", encoding="utf-8")
    _linear(monkeypatch, BY_ARM_COMMENTS, [])
    _by_arm(capsys)
    assert _gh_calls(gh_stub) == without


def _swept_epics(n: int) -> list[dict]:
    out = []
    for i in range(n):
        epic = f"DRE-{40000 + i}"
        out += [_cycle(epic), _sweep(epic, "held" if i % 2 else "medium", OPUS if i % 2 else FABLE),
                _cost(epic, models=OPUS if i % 2 else FABLE, answered=OPUS if i % 2 else FABLE, planner=1.0)]
        if i % 3 == 0:
            out.append(_cost(f"DRE-{50000 + i}", models=FABLE, answered=FABLE, planner=1.0))
    return out


def test_by_arm_linear_requests_do_not_grow_with_the_epics(gh_stub, declared, monkeypatch, capsys):
    counts = {}
    for n in (3, 60):
        stub = _linear(monkeypatch, _swept_epics(n), [])
        _, lines, err = _by_arm(capsys)
        # Every read stays on one page (`PAGE_SIZE`) at both sizes, as in B, so a count that grew would be a read
        # made per epic.
        assert len(_tagged(err, planning_census.EDGE_TAG)) == len(range(0, n, 3))
        assert sum(int(line.split(" · epics planned ")[1].split(" ")[0]) for line in lines[1:]) == n
        counts[n] = len(stub.calls)
    assert counts[3] == counts[60]


def test_the_by_arm_lines_are_declared_in_proof_reach_against_their_constants():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
    by_tag = {e["tag"]: e for e in doc["log_lines"]}
    for constant in ("ARM_TAG", "OFF_MODEL_TAG", "MIXED_TAG", "EDGE_TAG"):
        entry = by_tag[getattr(planning_census, constant)]
        assert list(entry) == ["tag", "printed_by", "constant", "when"]
        assert entry["printed_by"] == "scripts/planning_census.py"
        assert entry["constant"] == constant
        assert "--by-arm" in entry["when"]


def test_the_runbook_describes_by_arm_by_its_constants():
    doc = (ROOT / "docs" / "planning-census.md").read_text(encoding="utf-8")
    assert "--by-arm" in doc
    for name in ("planning_census.ARM_TAG", "planning_census.OFF_MODEL_TAG", "planning_census.MIXED_TAG",
                 "planning_census.EDGE_TAG", "planner_sweep.TAG", "planner_sweep.load", "unswept", "mixed",
                 "off model", "uncosted", "planner_answered", "planner_models", "unread"):
        assert name in doc, name
    for edge in ("`from`", "`until`"):
        assert edge in doc, edge


def test_the_census_reads_the_sweep_tag_off_its_module():
    source = (ROOT / "scripts" / "planning_census.py").read_text(encoding="utf-8")
    assert planner_sweep.TAG not in source
