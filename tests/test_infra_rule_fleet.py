"""RED-first tests: every release-train repo reads the one stop rule (DRE-10148).

`scripts/infra_rule_fleet.py check --owner <owner>` reads each slug of that
owner in `config/repo-map.json`, and for each repo whose
`.github/bureau/release.json` holds a surface that names a `script`, prints
one `infra-rule-fleet:` line: `reads`, `not yet — <reason>`, `not adopted —
<what is missing>`, `own copy — <path>` or `cannot read — <why>`. A repo that
does not read the rule and is not a declared exception raises one console
alert, `infra_rule_fleet:<slug>:not_reading`.

WHAT THESE TESTS PIN.

  * Each of the five states against a fake GitHub, and their precedence:
    `reads` wins over the data file, `own copy` wins over the data file, and a
    read failure is never `reads`.
  * A repo with no `release.json`, or only `channel` surfaces, prints nothing.
  * The owner scoping: `--owner` is required, only that owner's repos are
    read, and with no token every one of its slugs is `cannot read — no token
    for <owner>`, without a read.
  * The data file `config/infra-rule-fleet.json`: the six products that are
    staying are among its entries, each with a non-empty reason, none a slug
    the map does not hold. It is never compared with the map itself: a slug
    that joins the map with a train and no entry is `not adopted`, which is
    the check doing its job, so onboarding a repo never turns these tests red.
    No throwaway project is named as an entry it must hold (DRE-11360), so
    retiring one never turns them red either — and the guard reads every
    `tests/*.py` module, so no other test may ask the real map or data file
    to hold one (DRE-10846).
  * `prune` (DRE-11360): an entry leaves with its route. Given the map, it
    drops every `not_yet` entry whose slug the map no longer holds, touches
    nothing else, and a retirement replayed on copies of the real files
    leaves `data_problems` with nothing to say.
  * GitHub's hourly budget: once a read is refused as throttled, no further
    repo is asked that run (DRE-6461), and each prints `cannot read`.
  * The alert's remedy never tells a repo to make an edit its release train
    refuses: while `release_train.SCHEMA` has no `infra` field, it names
    DRE-10151 instead of asking for the `infra` declaration.
  * The alert: raised for `not adopted` and `own copy`, resolved for `reads`
    and `not yet`, and declared in `config/notice-writers.json`.
  * The Nightly Watch step and the `config/proof-reach.json` line.

Run: cd bureau-pipeline && python3 -m pytest tests/test_infra_rule_fleet.py -v
"""
from __future__ import annotations

import ast
import base64
import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import infra_rule_fleet as fleet  # noqa: E402
import pipeline_notice  # noqa: E402
import release_train  # noqa: E402
from nightly_watch import Unreadable  # noqa: E402

DATA = ROOT / "config" / "infra-rule-fleet.json"
REPO_MAP = ROOT / "config" / "repo-map.json"
PROOF_REACH = ROOT / "config" / "proof-reach.json"
NOTICE_WRITERS = ROOT / "config" / "notice-writers.json"
WATCH = ROOT / ".github" / "workflows" / "nightly-watch.yml"

TARGET = "dreadnought-foundry/bureau-pipeline/.github/workflows/infra-deploy.yml@stable"

STUB = f"""name: Infra deploy
on:
  workflow_dispatch:
jobs:
  deploy:
    uses: {TARGET}
    secrets: inherit
"""

OTHER_STUB = """name: Infra deploy
on:
  workflow_dispatch:
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - run: ./deploy.sh
"""


def _blob(text: str) -> dict:
    return {"encoding": "base64",
            "content": base64.b64encode(text.encode()).decode()}


def _release(**surfaces) -> str:
    return json.dumps({"surfaces": surfaces})


SCRIPTED_WITH_INFRA = {"script": "scripts/deploy.sh", "record": "release",
                       "infra": {"script": "scripts/infra.sh"}}
SCRIPTED_WITHOUT_INFRA = {"script": "scripts/deploy.sh", "record": "release"}
CHANNEL = {"script": None, "record": "channel"}


class FakeGitHub:
    """GitHub's answers by path; any path not given is a 404."""

    def __init__(self):
        self.answers: dict = {}
        self.asked: list = []

    def repo(self, repo: str, *, release: str | None = None,
             stub: str | None = None, files: tuple = (),
             branch: str = "main", truncated: bool = False):
        self.answers[f"repos/{repo}"] = {"default_branch": branch}
        if release is not None:
            self.answers[fleet.contents_path(repo, fleet.RELEASE, branch)] = _blob(release)
        if stub is not None:
            self.answers[fleet.contents_path(repo, fleet.STUB, branch)] = _blob(stub)
        tree = [{"path": p, "type": "blob"} for p in files]
        self.answers[fleet.tree_path(repo, branch)] = {"tree": tree,
                                                       "truncated": truncated}

    def refuse(self, path: str, message: str = "HTTP 500"):
        self.answers[path] = Unreadable(message)

    def __call__(self, path: str):
        self.asked.append(path)
        answer = self.answers.get(path)
        if answer is None:
            raise Unreadable(f"Not Found (HTTP 404): {path}", not_found=True)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeNotices:
    def __init__(self):
        self.raised: list = []
        self.resolved: list = []

    def raise_notice(self, notice, **kwargs):
        self.raised.append((notice, kwargs))
        return "raised"

    def resolve_notice(self, notice, **kwargs):
        self.resolved.append(notice)
        return "not-open"


def _run(gh, roster, not_yet=None, notices=None, owner="acme", token="t"):
    notices = notices or FakeNotices()
    lines = fleet.run(owner=owner, roster=roster, not_yet=not_yet or {},
                      api=gh, token=token, notices=notices)
    return [ln for ln in lines if ln.startswith(fleet.TAG)], notices


# ── the five states ─────────────────────────────────────────────────────── #


def test_a_repo_with_the_stub_and_infra_everywhere_reads():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA, ch=CHANNEL),
            stub=STUB)
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines == ["infra-rule-fleet: app reads"]


def test_reads_wins_over_the_data_file():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA), stub=STUB)
    lines, notices = _run(gh, {"app": "acme/app"}, not_yet={"app": "later"})
    assert lines == ["infra-rule-fleet: app reads"]
    assert notices.resolved == ["infra_rule_fleet:app:not_reading"]
    assert notices.raised == []


def test_a_stub_at_any_ref_of_the_shared_workflow_reads():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA),
            stub=STUB.replace("@stable", "@main"))
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines == ["infra-rule-fleet: app reads"]


def test_a_repo_missing_the_stub_is_not_adopted_and_says_so():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA))
    lines, _ = _run(gh, {"app": "acme/app"})
    assert len(lines) == 1
    assert lines[0].startswith("infra-rule-fleet: app not adopted — ")
    assert ".github/workflows/infra-deploy.yml" in lines[0]


def test_a_stub_that_calls_something_else_is_not_adopted():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA),
            stub=OTHER_STUB)
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app not adopted — ")
    assert fleet.CALLEE in lines[0]


def test_a_scripted_surface_lacking_infra_is_not_adopted_and_named():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA,
                                         api=SCRIPTED_WITHOUT_INFRA),
            stub=STUB)
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app not adopted — ")
    assert "`api`" in lines[0]
    assert "`web`" not in lines[0]


def test_both_gaps_are_named_together():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(api=SCRIPTED_WITHOUT_INFRA))
    lines, _ = _run(gh, {"app": "acme/app"})
    assert "infra-deploy.yml" in lines[0] and "`api`" in lines[0]


def test_an_infra_without_a_script_is_not_a_declaration():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(
        web={"script": "scripts/deploy.sh", "infra": {}}), stub=STUB)
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app not adopted — ")


def test_a_repo_holding_its_own_rule_file_is_own_copy_whatever_the_data_file_says():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITHOUT_INFRA),
            files=("README.md", "ops/infra-stop-rule.json"))
    lines, notices = _run(gh, {"app": "acme/app"}, not_yet={"app": "later"})
    assert lines == ["infra-rule-fleet: app own copy — ops/infra-stop-rule.json"]
    assert [n for n, _ in notices.raised] == ["infra_rule_fleet:app:not_reading"]


def test_a_file_merely_ending_in_the_name_is_not_a_copy():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITHOUT_INFRA),
            files=("ops/old-infra-stop-rule.json",))
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app not adopted — ")


def test_an_unreadable_repo_is_cannot_read():
    gh = FakeGitHub()
    gh.refuse("repos/acme/app")
    lines, notices = _run(gh, {"app": "acme/app"})
    assert len(lines) == 1
    assert lines[0].startswith("infra-rule-fleet: app cannot read — ")
    assert notices.raised == [] and notices.resolved == []


def test_a_release_file_that_will_not_read_is_cannot_read():
    gh = FakeGitHub()
    gh.repo("acme/app")
    gh.refuse(fleet.contents_path("acme/app", fleet.RELEASE, "main"))
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app cannot read — ")


def test_a_release_file_that_is_not_json_is_cannot_read():
    gh = FakeGitHub()
    gh.repo("acme/app", release="{not json")
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app cannot read — ")


def test_a_stub_read_failure_is_never_reads():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITH_INFRA))
    gh.refuse(fleet.contents_path("acme/app", fleet.STUB, "main"))
    lines, notices = _run(gh, {"app": "acme/app"}, not_yet={"app": "later"})
    assert lines[0].startswith("infra-rule-fleet: app cannot read — ")
    assert notices.raised == [] and notices.resolved == []


def test_a_tree_read_failure_is_cannot_read_not_not_adopted():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    gh.refuse(fleet.tree_path("acme/app", "main"))
    lines, notices = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app cannot read — ")
    assert notices.raised == []


def test_a_truncated_tree_is_cannot_read():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITHOUT_INFRA),
            truncated=True)
    lines, _ = _run(gh, {"app": "acme/app"})
    assert lines[0].startswith("infra-rule-fleet: app cannot read — ")


def test_a_throttled_read_stops_every_later_read_this_run():
    gh = FakeGitHub()
    gh.answers["repos/acme/a"] = Unreadable("API rate limit exceeded",
                                            throttled=True)
    gh.repo("acme/b", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    gh.repo("acme/c", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    lines, notices = _run(gh, {"a": "acme/a", "b": "acme/b", "c": "acme/c"})
    assert gh.asked == ["repos/acme/a"]
    assert [ln.split()[1] for ln in lines] == ["a", "b", "c"]
    assert all(" cannot read — " in ln for ln in lines)
    assert "hourly request budget" in lines[1]
    assert notices.raised == [] and notices.resolved == []


def test_a_throttle_part_way_into_a_repo_stops_the_next_repo_too():
    gh = FakeGitHub()
    gh.repo("acme/a", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    gh.answers[fleet.tree_path("acme/a", "main")] = Unreadable(
        "API rate limit exceeded", throttled=True)
    gh.repo("acme/b", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    lines, _ = _run(gh, {"a": "acme/a", "b": "acme/b"})
    assert not any("acme/b" in p for p in gh.asked)
    assert lines[0].startswith("infra-rule-fleet: a cannot read — ")
    assert lines[1] == ("infra-rule-fleet: b cannot read — the installation's "
                        "hourly request budget was spent, so the check "
                        "stopped asking")


def test_a_refusal_that_is_not_a_throttle_keeps_reading():
    gh = FakeGitHub()
    gh.refuse("repos/acme/a")
    gh.repo("acme/b", release=_release(web=SCRIPTED_WITH_INFRA), stub=STUB)
    lines, _ = _run(gh, {"a": "acme/a", "b": "acme/b"})
    assert lines[1] == "infra-rule-fleet: b reads"


def test_a_not_yet_repo_prints_its_reason_and_raises_nothing():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    lines, notices = _run(gh, {"app": "acme/app"},
                          not_yet={"app": "moves in DRE-1, part 2"})
    assert lines == ["infra-rule-fleet: app not yet — moves in DRE-1, part 2"]
    assert notices.raised == []
    assert notices.resolved == ["infra_rule_fleet:app:not_reading"]


# ── what prints no line ─────────────────────────────────────────────────── #


def test_a_repo_with_no_release_file_prints_no_line():
    gh = FakeGitHub()
    gh.repo("acme/app")
    lines, notices = _run(gh, {"app": "acme/app"})
    assert lines == []
    assert notices.raised == []


def test_a_repo_with_only_channel_surfaces_prints_no_line():
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(ch=CHANNEL))
    lines, notices = _run(gh, {"app": "acme/app"})
    assert lines == []
    assert notices.raised == []
    assert not any("infra-deploy" in p or "trees" in p for p in gh.asked)


# ── the alert ───────────────────────────────────────────────────────────── #


def test_not_adopted_raises_one_alert_per_repo():
    gh = FakeGitHub()
    gh.repo("acme/a", release=_release(web=SCRIPTED_WITHOUT_INFRA,
                                       api=SCRIPTED_WITHOUT_INFRA))
    gh.repo("acme/b", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    lines, notices = _run(gh, {"a": "acme/a", "b": "acme/b"})
    keys = [n for n, _ in notices.raised]
    assert keys == ["infra_rule_fleet:a:not_reading",
                    "infra_rule_fleet:b:not_reading"]
    for _, kwargs in notices.raised:
        assert kwargs["severity"] == "WARN"
        assert kwargs["title"].strip()
        assert kwargs["body"].strip()


def test_a_raise_that_blows_up_does_not_stop_the_others():
    class Exploding(FakeNotices):
        def raise_notice(self, notice, **kwargs):
            super().raise_notice(notice, **kwargs)
            raise RuntimeError("door on fire")

    gh = FakeGitHub()
    gh.repo("acme/a", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    gh.repo("acme/b", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    notices = Exploding()
    lines, _ = _run(gh, {"a": "acme/a", "b": "acme/b"}, notices=notices)
    assert len(notices.raised) == 2
    assert len(lines) == 2


SURFACE = {"tag_series": ["web-v*"], "paths": [], "script": "scripts/deploy.sh",
           "rollback": None, "spacing_minutes": 0, "auto": False,
           "identity": "deploy.yml", "infra": {"script": "scripts/infra.sh"}}


def _train_refuses_infra() -> bool:
    return any("infra" in p for p in
               release_train.check_schema({"surfaces": {"web": SURFACE}}))


def test_the_schema_reading_matches_what_the_train_refuses():
    assert fleet.schema_admits_infra() is not _train_refuses_infra()


def _alert_body(monkeypatch, admits: bool) -> str:
    monkeypatch.setattr(fleet, "schema_admits_infra", lambda: admits)
    gh = FakeGitHub()
    gh.repo("acme/app", release=_release(web=SCRIPTED_WITHOUT_INFRA))
    _, notices = _run(gh, {"app": "acme/app"})
    [(_, kwargs)] = notices.raised
    return kwargs["body"]


def test_while_the_train_refuses_infra_the_remedy_names_the_card_not_the_edit(
        monkeypatch):
    body = _alert_body(monkeypatch, admits=False)
    assert "DRE-10151" in body
    assert "an `infra` declaration on every release surface" not in body
    assert "refuse" in body
    assert fleet.DATA_NAME in body


def test_once_the_train_admits_infra_the_remedy_asks_for_it(monkeypatch):
    body = _alert_body(monkeypatch, admits=True)
    assert "an `infra` declaration on every release surface" in body
    assert f"{fleet.CALLEE}@stable" in body
    assert "DRE-10151" not in body


def test_the_alert_matches_the_real_notice_door():
    inspect.signature(pipeline_notice.raise_notice).bind(
        "infra_rule_fleet:app:not_reading", severity=fleet.SEVERITY,
        title="t", body="b", fallback=None)
    inspect.signature(pipeline_notice.resolve_notice).bind(
        "infra_rule_fleet:app:not_reading")


def test_the_alert_is_declared_in_notice_writers():
    rows = json.loads(NOTICE_WRITERS.read_text())["writers"]
    row = next(r for r in rows if r["id"] == "infra-rule-fleet")
    assert row["repo"] == "bureau-pipeline"
    assert row["file"] == "scripts/infra_rule_fleet.py"
    assert row["disposition"] == "notice"
    assert row["notice_key"] == "infra_rule_fleet:<slug>:not_reading"
    assert fleet.notice_key("<slug>") == row["notice_key"]


def test_the_notice_writers_report_reads_it_as_repointed():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "notice_writers.py"), "report"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert "notice-writers: infra-rule-fleet repointed" in out.splitlines()


# ── the owner and the token ─────────────────────────────────────────────── #


def _map(tmp_path) -> Path:
    path = tmp_path / "repo-map.json"
    path.write_text(json.dumps({"a1": "A/one", "a2": "A/two", "b1": "B/one"}))
    return path


def _data(tmp_path, not_yet=None) -> Path:
    path = tmp_path / "data.json"
    path.write_text(json.dumps({"_readme": "x", "not_yet": not_yet or {}}))
    return path


def test_the_check_refuses_to_run_without_an_owner(tmp_path):
    with pytest.raises(SystemExit) as stop:
        fleet.main(["check", "--map", str(_map(tmp_path))])
    assert stop.value.code != 0


def test_one_owner_reads_only_its_own_repos(tmp_path, monkeypatch, capsys):
    gh = FakeGitHub()
    for repo in ("A/one", "A/two", "B/one"):
        gh.repo(repo, release=_release(web=SCRIPTED_WITHOUT_INFRA))
    monkeypatch.setenv("GH_TOKEN", "t")
    code = fleet.main(["check", "--owner", "A", "--map", str(_map(tmp_path)),
                       "--data", str(_data(tmp_path))],
                      api=gh, notices=FakeNotices())
    assert code == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines()
               if ln.startswith(fleet.TAG)]
    assert [ln.split()[1] for ln in printed] == ["a1", "a2"]
    assert gh.asked and not any("B/" in p for p in gh.asked)


def test_with_no_token_every_slug_is_cannot_read_without_a_read(
        tmp_path, monkeypatch, capsys):
    gh = FakeGitHub()
    monkeypatch.setenv("GH_TOKEN", "")
    notices = FakeNotices()
    code = fleet.main(["check", "--owner", "A", "--map", str(_map(tmp_path)),
                       "--data", str(_data(tmp_path))],
                      api=gh, notices=notices)
    assert code == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines()
               if ln.startswith(fleet.TAG)]
    assert printed == ["infra-rule-fleet: a1 cannot read — no token for A",
                       "infra-rule-fleet: a2 cannot read — no token for A"]
    assert gh.asked == []
    assert notices.raised == [] and notices.resolved == []


def test_the_check_exits_zero_whatever_it_finds(tmp_path, monkeypatch):
    gh = FakeGitHub()
    gh.repo("A/one", release=_release(web=SCRIPTED_WITHOUT_INFRA),
            files=("infra-stop-rule.json",))
    gh.refuse("repos/A/two")
    monkeypatch.setenv("GH_TOKEN", "t")
    assert fleet.main(["check", "--owner", "A", "--map", str(_map(tmp_path)),
                       "--data", str(_data(tmp_path))],
                      api=gh, notices=FakeNotices()) == 0


def test_a_broken_data_file_reads_nothing_and_raises_nothing(
        tmp_path, monkeypatch, capsys):
    gh = FakeGitHub()
    bad = tmp_path / "bad.json"
    bad.write_text("{nope")
    monkeypatch.setenv("GH_TOKEN", "t")
    notices = FakeNotices()
    code = fleet.main(["check", "--owner", "A", "--map", str(_map(tmp_path)),
                       "--data", str(bad)], api=gh, notices=notices)
    assert code == 0
    printed = [ln for ln in capsys.readouterr().out.splitlines()
               if ln.startswith(fleet.TAG)]
    assert len(printed) == 2
    assert all(" cannot read — " in ln for ln in printed)
    assert gh.asked == [] and notices.raised == []


def test_the_command_line_refuses_without_owner_as_a_process():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "infra_rule_fleet.py"), "check"],
        cwd=ROOT, capture_output=True, text=True)
    assert out.returncode != 0
    assert "--owner" in out.stderr


# ── the data file ───────────────────────────────────────────────────────── #


PART_TWO = "moves in DRE-10158, part 2 of DRE-10145"
PORTICO = ("not moved: none of Portico's 10 release holds in the 60 days to "
           "2026-12-11 was an infrastructure hold (research on DRE-10145), so "
           "the shared deploy buys it nothing today; if it ever holds for "
           "infrastructure, its hold card asks a person as it does now")
NINE = ("not moved: no infrastructure hold in the 60 days to 2026-12-11 "
        "(research on DRE-10145 found 15, 14 on agent-bureau's console and 1 "
        "on DeltaSolv), so the shared deploy buys it nothing today; if it ever "
        "holds for infrastructure, its hold card asks a person as it does now")


#: The products that are staying. The file may hold other entries — each
#: still a key of the map with a reason, which
#: `test_the_real_data_file_has_no_problems` holds — so a retired throwaway's
#: entry can leave with its route without turning this red (DRE-11360).
PLANNED = {"deltasolv", "agent-bureau", "portico", "atlas",
           "agent-bureau-demo", "foundry"}


def test_the_data_file_holds_the_planned_entries():
    doc = json.loads(DATA.read_text())
    assert set(doc) == {"_readme", "not_yet"}
    assert doc["_readme"].strip()
    assert PLANNED <= set(doc["not_yet"])


def test_a_mapped_slug_the_data_file_does_not_name_is_no_problem():
    repo_map = dict(json.loads(REPO_MAP.read_text()), newproduct="acme/new")
    assert fleet.data_problems(json.loads(DATA.read_text()), repo_map) == []


def test_the_data_file_carries_the_planned_reasons():
    not_yet = json.loads(DATA.read_text())["not_yet"]
    assert not_yet["deltasolv"] == PART_TWO
    assert not_yet["agent-bureau"] == PART_TWO
    assert not_yet["portico"] == PORTICO
    # Derived from PLANNED, so the throwaway guard below watches it too.
    for slug in sorted(PLANNED - {"deltasolv", "agent-bureau", "portico"}):
        assert not_yet[slug] == NINE, slug


def test_the_validator_refuses_an_empty_reason():
    problems = fleet.data_problems({"not_yet": {"atlas": "  "}},
                                   json.loads(REPO_MAP.read_text()))
    assert any("atlas" in p for p in problems)


def test_the_validator_refuses_a_slug_the_map_does_not_hold():
    problems = fleet.data_problems({"not_yet": {"nowhere": "a reason"}},
                                   json.loads(REPO_MAP.read_text()))
    assert any("nowhere" in p for p in problems)


def test_the_real_data_file_has_no_problems():
    assert fleet.data_problems(json.loads(DATA.read_text()),
                               json.loads(REPO_MAP.read_text())) == []


# ── prune: an entry leaves with its route (DRE-11360) ─────────────────── #


def _prune(tmp_path, repo_map: dict, data_text: str, capsys) -> tuple:
    """Run `prune` on copies; return (exit code, file text after, stdout)."""
    map_file = tmp_path / "repo-map.json"
    map_file.write_text(json.dumps(repo_map))
    data_file = tmp_path / "infra-rule-fleet.json"
    data_file.write_text(data_text, encoding="utf-8")
    code = fleet.main(["prune", "--map", str(map_file),
                       "--data", str(data_file)])
    return code, data_file.read_text(encoding="utf-8"), capsys.readouterr().out


# The fixtures below are built here, never read off the real files' throwaway
# entries: a test that needed `pause-sandbox` in the real file would go red the
# day it is retired, which is the failure `prune` exists to end.
FIXTURE_MAP = {"atlas": "EveryBite/atlas", "portico": "acme/portico",
               "foundry": "acme/foundry"}
FIXTURE = {"_readme": "Only the deliberate exceptions — each slug mapped.",
           "not_yet": {"atlas": "reason one", "pause-sandbox": "reason two",
                       "portico": "reason — three", "deploy-trial": "four",
                       "foundry": "reason five"}}


def test_prune_drops_an_entry_whose_slug_the_map_no_longer_holds():
    doc = {"_readme": FIXTURE["_readme"],
           "not_yet": {k: v for k, v in FIXTURE["not_yet"].items()
                       if k != "deploy-trial"}}
    before = json.dumps(doc)
    pruned = fleet.prune(doc, FIXTURE_MAP)
    assert "pause-sandbox" not in pruned["not_yet"]
    assert list(pruned) == ["_readme", "not_yet"]
    assert pruned["_readme"] == doc["_readme"]
    # Every other entry kept, in order, reason byte for byte.
    assert list(pruned["not_yet"].items()) == [
        ("atlas", "reason one"), ("portico", "reason — three"),
        ("foundry", "reason five")]
    # The data handed in is not changed under the caller.
    assert json.dumps(doc) == before


def test_prune_keeps_every_entry_the_map_still_holds():
    doc = json.loads(DATA.read_text())
    assert fleet.prune(doc, json.loads(REPO_MAP.read_text())) == doc


def test_prune_on_a_fully_mapped_file_changes_nothing_and_says_so(
        tmp_path, capsys):
    text = DATA.read_text(encoding="utf-8")
    code, after, out = _prune(tmp_path, json.loads(REPO_MAP.read_text()),
                              text, capsys)
    assert code == 0
    assert after == text
    assert out.strip() == fleet.PRUNED_NONE


def test_prune_leaves_a_hand_formatted_file_alone_when_nothing_went(
        tmp_path, capsys):
    # A shape json.dumps(indent=2) would not write: four-space indent and no
    # trailing newline. Removing nothing must not reformat it.
    text = json.dumps(FIXTURE, indent=4, ensure_ascii=False)
    code, after, out = _prune(tmp_path, dict(FIXTURE_MAP, **{
        "pause-sandbox": "x/p", "deploy-trial": "x/d"}), text, capsys)
    assert code == 0
    assert after == text
    assert out.strip() == fleet.PRUNED_NONE


def test_prune_refuses_data_without_a_not_yet_object():
    for doc in ({"_readme": "x"}, {"not_yet": []}):
        with pytest.raises(ValueError, match="not_yet"):
            fleet.prune(doc, FIXTURE_MAP)


def test_prune_rewrites_the_file_and_prints_each_slug_it_removed(
        tmp_path, capsys):
    text = json.dumps(FIXTURE, indent=2, ensure_ascii=False) + "\n"
    code, after, out = _prune(tmp_path, FIXTURE_MAP, text, capsys)
    assert code == 0
    assert out.splitlines() == [fleet.pruned_line("pause-sandbox"),
                                fleet.pruned_line("deploy-trial")]
    # Written in the file's own shape, so the diff is the removed lines only.
    gone = ('    "pause-sandbox": "reason two",\n',
            '    "deploy-trial": "four",\n')
    assert all(line in text for line in gone)
    assert after == text.replace(gone[0], "").replace(gone[1], "")


def test_a_retirement_replayed_on_the_real_files_leaves_no_problem(
        tmp_path, capsys):
    repo_map = json.loads(REPO_MAP.read_text())
    doc = json.loads(DATA.read_text())
    # Once handover-sandbox is really retired, its entry is gone from both
    # files; the replay puts it back in the copy, so it still has one to prune.
    repo_map.setdefault("handover-sandbox",
                        "dreadnought-foundry/handover-sandbox")
    doc["not_yet"].setdefault("handover-sandbox", NINE)
    assert fleet.data_problems(doc, repo_map) == []
    del repo_map["handover-sandbox"]  # what 50_retire_route does to the map
    # Without the prune, the retirement's own pull request goes red.
    assert fleet.data_problems(doc, repo_map)
    code, after, out = _prune(
        tmp_path, repo_map,
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n", capsys)
    assert code == 0
    assert out.splitlines() == [fleet.pruned_line("handover-sandbox")]
    assert fleet.data_problems(json.loads(after), repo_map) == []


def test_prune_refuses_a_file_that_is_not_the_data_shape(tmp_path, capsys):
    code, after, _ = _prune(tmp_path, json.loads(REPO_MAP.read_text()),
                            '{"not_yet": []}', capsys)
    assert code != 0
    assert after == '{"not_yet": []}'


def test_prune_runs_as_a_process(tmp_path):
    map_file = tmp_path / "repo-map.json"
    map_file.write_text(json.dumps({"atlas": "EveryBite/atlas"}))
    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(
        {"_readme": "x", "not_yet": {"atlas": "a", "gone": "b"}}))
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "infra_rule_fleet.py"),
         "prune", "--map", str(map_file), "--data", str(data_file)],
        cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == [fleet.pruned_line("gone")]
    assert json.loads(data_file.read_text())["not_yet"] == {"atlas": "a"}


def test_the_readme_says_an_entry_leaves_with_its_route_by_prune():
    readme = json.loads(DATA.read_text())["_readme"]
    assert "infra_rule_fleet.py prune" in readme
    assert "50_retire_route" in readme
    assert "same pull request" in readme
    # The call lives in agent-bureau and is not there yet: name the card that
    # adds it, and say who runs prune until it lands.
    for text in (readme, " ".join(fleet.__doc__.split())):
        assert "DRE-11362" in text
        assert "until then" in text.lower()


#: Projects that exist to be retired: no test may need one in a real file.
THROWAWAYS = {"handover-sandbox", "pause-sandbox", "onboard-sandbox-6",
              "onboard-sandbox-7", "deploy-trial", "deploy-trial-sandbox"}
#: The real files whose entries leave when a throwaway retires.
_LIVE_FILES = ("repo-map.json", "infra-rule-fleet.json")
#: The production snapshots of the real map a test can read it through
#: without naming the file: `scripts/validate_card.py` loads it into these.
_LIVE_SNAPSHOTS = ("VALID_SLUGS", "live_rail_slugs")


def _is_parametrize(node: ast.AST) -> bool:
    """`pytest.mark.parametrize(...)`, or `parametrize(...)` imported bare."""
    func = node.func if isinstance(node, ast.Call) else None
    return (isinstance(func, ast.Attribute) and func.attr == "parametrize") or (
        isinstance(func, ast.Name) and func.id == "parametrize")


def throwaway_pins(path: Path) -> list[str]:
    """Each place in one test module that asks a real file to hold a throwaway.

    A test function reads a real file when its source names one of
    `_LIVE_FILES`, a module-level name bound to one (`REPO_MAP`, `DATA`), or
    one of `_LIVE_SNAPSHOTS` — the map as production code loads it. Inside
    such a function, a throwaway literal is a pin when it is the left side of
    an asserted `in`, or the key of a subscript read.

    A module-level constant holding a throwaway literal and handed to a
    `parametrize` decorator is a pin whatever its tests read: each case runs
    the test as that project, and the code under test may well reach the real
    map on its own — `reconcile.main()` refuses a slug the map no longer
    holds, so the case goes red the day the project retires (DRE-10846).

    So is a module-level constant holding a throwaway's repository,
    `<owner>/<slug>`, that a test reaches together with a live read, either
    in its own source or through the module's helper functions it calls —
    a `unittest.TestCase` method as much as a module-level `def test_…` —
    `TRIAL` built into a card by one helper and checked against `REPO_MAP` by
    another: the code under test refuses a repository the map no longer
    holds, the day the project's route leaves. A bare slug in such a
    constant is a roster or a fixture key, and stays exact.

    A throwaway the test supplies itself — a fixture, a regex probe, a
    `not in`, a key it writes into a copy, a constant no `parametrize` reads —
    is not a pin, and stays exact.
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    live_names = {
        target.id for node in tree.body if isinstance(node, ast.Assign)
        for target in node.targets if isinstance(target, ast.Name)
        and any(f in ast.get_source_segment(source, node.value) or ""
                for f in _LIVE_FILES)}

    def reads_live(fn: ast.AST) -> bool:
        text = ast.get_source_segment(source, fn) or ""
        return any(f in text for f in _LIVE_FILES) or any(
            (isinstance(n, ast.Name) and n.id in live_names | set(_LIVE_SNAPSHOTS))
            or (isinstance(n, ast.Attribute) and n.attr in _LIVE_SNAPSHOTS)
            for n in ast.walk(fn))

    def is_throwaway(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and isinstance(node.value, str) and (
            node.value in THROWAWAYS
            or ("/" in node.value and node.value.rsplit("/", 1)[1] in THROWAWAYS))

    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    helpers = {fn.name: fn for fn in tree.body if isinstance(fn, funcs)}

    def reach(fn: ast.AST) -> list[ast.AST]:
        """`fn` and every module helper it calls, however deep."""
        seen, todo = [], [fn]
        while todo:
            node = todo.pop()
            if any(node is s for s in seen):
                continue
            seen.append(node)
            todo += [helpers[n.id] for n in ast.walk(node)
                     if isinstance(n, ast.Name) and n.id in helpers]
        return seen

    fed = {n.id for call in ast.walk(tree) if _is_parametrize(call)
           for arg in (*call.args, *(k.value for k in call.keywords))
           for n in ast.walk(arg) if isinstance(n, ast.Name)}
    pins = []
    for node in tree.body:
        # A bare annotation, `LATER: str`, binds no value to read.
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for name in (t.id for t in targets if isinstance(t, ast.Name) and t.id in fed):
            for const in (c for c in ast.walk(node.value) if is_throwaway(c)):
                pins.append(f"{path.name}:{const.lineno} {name} pins "
                            f"{const.value!r} into parametrize")
    # Every test, a `unittest.TestCase` method included, not only `tree.body`.
    tests = [fn for fn in ast.walk(tree)
             if isinstance(fn, funcs) and fn.name.startswith("test_")]
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for name in (t.id for t in targets if isinstance(t, ast.Name) and t.id not in fed):
            consts = [c for c in ast.walk(node.value)
                      if is_throwaway(c) and "/" in c.value]
            if not consts:
                continue
            for fn in tests:
                reached = reach(fn)
                if any(reads_live(f) for f in reached) and any(
                        isinstance(n, ast.Name) and n.id == name
                        for f in reached for n in ast.walk(f)):
                    pins += [f"{path.name}:{c.lineno} {name} pins {c.value!r} "
                             f"through {fn.name}" for c in consts]
                    break
    for fn in ast.walk(tree):
        if not (isinstance(fn, funcs) and fn.name.startswith("test_")
                and reads_live(fn)):
            continue
        for node in ast.walk(fn):
            pinned = None
            if isinstance(node, ast.Assert):
                pinned = next((c.left.value for c in ast.walk(node.test)
                               if isinstance(c, ast.Compare)
                               and isinstance(c.ops[0], ast.In)
                               and is_throwaway(c.left)), None)
            elif (isinstance(node, ast.Subscript)
                  and isinstance(node.ctx, ast.Load) and is_throwaway(node.slice)):
                pinned = node.slice.value
            if pinned:
                pins.append(f"{path.name}:{node.lineno} {fn.name} pins {pinned!r}")
    return pins


def test_no_test_pins_a_throwaway_as_an_entry_the_file_must_hold():
    assert not PLANNED & THROWAWAYS
    # No hardcoded slug list may stand beside PLANNED in the reasons test.
    source = inspect.getsource(test_the_data_file_carries_the_planned_reasons)
    assert not any(f'"{slug}"' in source for slug in THROWAWAYS)
    # Nor may any test module ask the real map or data file to hold one: it
    # goes red the day that project retires and its route leaves (DRE-10846).
    pins = [pin for path in sorted((ROOT / "tests").glob("*.py"))
            for pin in throwaway_pins(path)]
    assert pins == [], "\n".join(pins)


def test_the_throwaway_guard_catches_a_live_pin_and_spares_a_fixture(tmp_path):
    module = tmp_path / "test_probe.py"
    module.write_text(
        'MAP = ROOT / "config" / "repo-map.json"\n'
        "def test_live():\n"
        "    keys = json.loads(MAP.read_text())\n"
        '    assert "agent-bureau-demo" in keys and "pause-sandbox" in keys\n'
        '    assert keys["onboard-sandbox-7"]\n'
        "def test_fixture():\n"
        '    keys = {"pause-sandbox": "x/p"}\n'
        '    assert "pause-sandbox" in keys and keys["pause-sandbox"]\n'
        "def test_live_but_supplied():\n"
        '    keys = json.loads((ROOT / "config" / "repo-map.json").read_text())\n'
        '    assert "deploy-trial" not in keys\n'
        '    assert PATTERN.match("onboard-sandbox-6")\n'
        # A constant fed to parametrize pins every throwaway it holds, though
        # its test never names the map: the code it drives reads it.
        'SLUGS = ("agent-bureau-demo", "handover-sandbox")\n'
        '@pytest.mark.parametrize("slug", SLUGS)\n'
        "def test_fed(slug):\n"
        "    assert run_the_sweep_as(slug)\n"
        # The same throwaway in a constant no parametrize reads is a fixture.
        'ROSTER = {"handover-sandbox": "x/h", "deploy-trial": "x/d"}\n'
        '@pytest.mark.parametrize("slug", ("agent-bureau-demo",))\n'
        "def test_fixture_roster(slug):\n"
        '    assert ROSTER["deploy-trial"] and slug\n'
        # The map read through production's snapshot of it is a live read.
        "def test_snapshot():\n"
        '    assert "onboard-sandbox-6" in validate_card.VALID_SLUGS\n'
        "def test_snapshot_but_supplied():\n"
        '    assert "deploy-trial" not in validate_card.VALID_SLUGS\n'
        # A plain constant no test names beside the map is still a pin when
        # one helper builds it into a card and another checks that against
        # the map: the code under test refuses the retired project.
        'TRIAL = "dreadnought-foundry/handover-sandbox"\n'
        "def _trial_card():\n"
        '    return f"on {TRIAL}"\n'
        "def _check(text):\n"
        "    return check_card(text, MAP)\n"
        'NAMES = ("pause-sandbox",)\n'
        "def test_through_helpers():\n"
        "    assert _check(_trial_card()) == [] and NAMES\n"
        # The same repository in a constant only a map-free test reads is a
        # fixture.
        'SPARE = "dreadnought-foundry/deploy-trial"\n'
        "def test_spare():\n"
        '    assert SPARE.endswith("trial")\n'
        # A bare annotation binds no value: the guard reads past it rather
        # than failing the sweep on an unrelated module.
        "LATER: str\n"
        # The same reach from a `unittest.TestCase` method, async or not: the
        # class shape is as live as the module-level `def test_…` one.
        'PAUSE = "dreadnought-foundry/pause-sandbox"\n'
        "def _pause_card():\n"
        '    return f"on {PAUSE}"\n'
        "class TheRule(unittest.TestCase):\n"
        "    def test_in_a_class(self):\n"
        "        assert _check(_pause_card()) == []\n"
        'GONE = "dreadnought-foundry/deploy-trial"\n'
        "class TheAsyncRule(unittest.IsolatedAsyncioTestCase):\n"
        "    async def test_async_in_a_class(self):\n"
        "        assert check_card(GONE, MAP) == []\n",
        encoding="utf-8")
    assert throwaway_pins(module) == [
        "test_probe.py:13 SLUGS pins 'handover-sandbox' into parametrize",
        "test_probe.py:25 TRIAL pins 'dreadnought-foundry/handover-sandbox' "
        "through test_through_helpers",
        "test_probe.py:37 PAUSE pins 'dreadnought-foundry/pause-sandbox' "
        "through test_in_a_class",
        "test_probe.py:43 GONE pins 'dreadnought-foundry/deploy-trial' "
        "through test_async_in_a_class",
        "test_probe.py:4 test_live pins 'pause-sandbox'",
        "test_probe.py:5 test_live pins 'onboard-sandbox-7'",
        "test_probe.py:22 test_snapshot pins 'onboard-sandbox-6'"]


# ── Nightly Watch ───────────────────────────────────────────────────────── #


def _watch_doc() -> dict:
    return yaml.safe_load(WATCH.read_text())


def _step(name: str) -> dict:
    steps = _watch_doc()["jobs"]["watch"]["steps"]
    return next(s for s in steps if s.get("name") == name)


def test_the_step_runs_in_the_watch_job_after_decide():
    names = [s.get("name") for s in _watch_doc()["jobs"]["watch"]["steps"]]
    assert "Infra rule fleet" in names
    assert names.index("Infra rule fleet") > names.index("Decide")


def test_the_step_runs_the_check_for_this_owner_through_env():
    step = _step("Infra rule fleet")
    run = step["run"]
    assert 'python3 scripts/infra_rule_fleet.py check --owner "$OWNER"' in run
    assert "${{" not in run
    env = step["env"]
    assert env["OWNER"] == "${{ matrix.owner }}"
    assert env["GH_TOKEN"] == "${{ steps.app.outputs.token }}"


def test_the_step_carries_the_notice_doors_variables():
    env = _step("Infra rule fleet")["env"]
    door = _step("Raise the alarm on the console")["env"]
    for key in ("BUREAU_READ_URL", "RUN_URL"):
        assert env[key] == door[key], key


def test_the_step_holds_no_linear_key_it_cannot_use():
    # The raise hands no fallback card, so the door never reaches Linear.
    assert "LINEAR_API_KEY" not in _step("Infra rule fleet")["env"]


def test_the_steps_lines_reach_its_own_log():
    run = _step("Infra rule fleet")["run"]
    assert run.strip() == 'python3 scripts/infra_rule_fleet.py check --owner "$OWNER"'


def test_the_step_runs_even_when_an_earlier_step_failed():
    assert "!cancelled()" in str(_step("Infra rule fleet").get("if"))


def test_the_hourly_schedule_is_unchanged():
    assert _watch_doc()[True]["schedule"] == [{"cron": "23 * * * *"}]


# ── the proof line ──────────────────────────────────────────────────────── #


def test_the_line_is_declared_for_the_proof():
    lines = json.loads(PROOF_REACH.read_text())["log_lines"]
    entry = next(e for e in lines if e["tag"] == "infra-rule-fleet:")
    assert entry["printed_by"] == "scripts/infra_rule_fleet.py"
    assert entry["constant"] == "TAG"
    assert "DRE-10148" in entry["when"]
    assert "Infra rule fleet" in entry["when"]
    assert fleet.TAG == "infra-rule-fleet:"


def test_proof_reach_check_passes():
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "proof_reach.py"), "check"],
        cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
