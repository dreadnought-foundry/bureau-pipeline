"""RED-first: a held release deploys its own infrastructure change from GitHub
Actions, and a delete stops for one question (DRE-10150, epic DRE-10145).

`scripts/infra_deploy.py` is the driver of the shared reusable workflow
`.github/workflows/infra-deploy.yml`. What is held here:

  * the gates — a commit that is not green, not on the default branch's
    first-parent line, already inside the surface's newest tag, or a surface
    that declares no `infra`, is refused with one line, before any role, and
    no comment;
  * proceed — the infra script plans, the stop rule passes, the script
    applies the SAME directory, the tag is verified with the train's check,
    the release's three records are written, the deferral card closes and
    `close_released(applied=None)` runs;
  * stop — nothing applied, the question asked once from `ask_on_stop`, one
    `🛑 infra-deploy-asked:` comment per question card on the open deferral
    card, and the CEO's `deploy`, `hold` or silence read back;
  * a yes is spent by the release it was asked for, on a fake board;
  * failure — one `❌ infra-deploy-failed:` comment naming the step, what
    production is, and who acts next for try 1 and try 2, never a hand deploy;
  * `run_state` — the one retry rule the train and the driver share;
  * the workflow, the standard, the act rows, the proof-reach line and the
    lane contract.

Run: cd bureau-pipeline && python3 -m pytest tests/test_infra_deploy.py -v
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("GH_TOKEN", "x")

import infra_deploy  # noqa: E402
import infra_question  # noqa: E402
import infra_stop_rule  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import release_decision  # noqa: E402
import release_deferral  # noqa: E402
import release_linear  # noqa: E402
import release_train  # noqa: E402
import whats_new_release  # noqa: E402
from test_infra_question import CEO, FakeDoor, FakeLinear  # noqa: E402

REPO = "dreadnought-foundry/agent-bureau"
KEY = "agent-bureau"
SURFACE = "console"
FIRST_TAG = "console-v1.0.0"
WORKFLOW = ROOT / ".github" / "workflows" / "infra-deploy.yml"
STANDARD = ROOT / "standards" / "infra-deploy.md"

INFRA_SCRIPT = r"""#!/usr/bin/env bash
set -u
mode="$3"
dir="$4"
echo "$mode $dir $RELEASE_SHA" >> "$INFRA_LOG"
if [ "$mode" = "--plan" ]; then
  if [ -n "${PLAN_FAIL:-}" ]; then echo "the plan broke" >&2; exit 2; fi
  if [ -n "${PLAN_SAYS:-}" ]; then printf '%s\n' "$PLAN_SAYS"; exit 1; fi
  cp "$INFRA_FIXTURES"/*.json "$dir"/
  exit 0
fi
if [ -n "${APPLY_FAIL:-}" ]; then
  echo "infra-apply-failed: $APPLY_FAIL — the check went red"
  exit 1
fi
if [ -n "${APPLY_SAYS:-}" ]; then
  echo "$APPLY_SAYS"
  exit 1
fi
if [ -n "${NO_TAG:-}" ]; then exit 0; fi
n=$(git tag -l 'console-v*' | wc -l | tr -d ' ')
git tag -a "console-v1.$n.0" -m "release" "$RELEASE_SHA"
if [ -n "${PUSH_TAG:-}" ]; then git push -q origin "refs/tags/console-v1.$n.0"; fi
"""


def _git(root, *args, env=None):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def change_set(*changes, stack="ConsoleStack", cs_id="arn:cs/root"):
    return {"StackName": stack, "ChangeSetId": cs_id, "Status": "CREATE_COMPLETE",
            "ExecutionStatus": "AVAILABLE",
            "Changes": [{"ResourceChange": c} for c in changes]}


ADD = {"Action": "Add", "LogicalResourceId": "NewQueue", "ResourceType": "AWS::SQS::Queue"}
REMOVE = {"Action": "Remove", "LogicalResourceId": "LegacyQueue",
          "ResourceType": "AWS::SQS::Queue"}
TASKDEF_REPLACED = {"Action": "Modify", "Replacement": "True",
                    "LogicalResourceId": "ConsoleTaskDefinition",
                    "ResourceType": "AWS::ECS::TaskDefinition"}
CDK_METADATA_REPLACED = {"Action": "Modify", "Replacement": "Conditional",
                         "LogicalResourceId": "CDKMetadata",
                         "ResourceType": "AWS::CDK::Metadata"}


class Caller:
    """A product repo: a default branch with a tagged first commit, a merged
    side branch, a release.json declaring `infra` on one surface, and a fake
    infra script that plans from fixtures and cuts an annotated tag."""

    def __init__(self, root: Path):
        self.root = root
        self.fixtures = root.parent / "change-sets"
        self.fixtures.mkdir()
        self.log = root.parent / "infra.log"
        root.mkdir()
        _git(root, "init", "-q", "-b", "main")
        _git(root, "config", "user.email", "t@example.com")
        _git(root, "config", "user.name", "t")
        (root / "infra").mkdir()
        (root / "infra" / "infra.sh").write_text(INFRA_SCRIPT, encoding="utf-8")
        (root / "infra" / "release.sh").write_text("exit 0\n", encoding="utf-8")
        (root / ".github" / "bureau").mkdir(parents=True)
        self.data = {"surfaces": {
            SURFACE: {"tag_series": ["console-v*"], "paths": [], "script": "infra/release.sh",
                      "rollback": "make rollback", "spacing_minutes": 0, "auto": True,
                      "identity": "release", "infra": {"script": "infra/infra.sh"}},
            "web": {"tag_series": ["web-v*"], "paths": [], "script": "infra/release.sh",
                    "rollback": "make rollback", "spacing_minutes": 0, "auto": True,
                    "identity": "release"},
        }}
        (root / ".github" / "bureau" / "release.json").write_text(
            json.dumps(self.data), encoding="utf-8")
        self.c0 = self.commit("first")
        old = dict(os.environ, GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
        _git(root, "tag", "-a", FIRST_TAG, "-m", "first", self.c0, env=old)
        self.c1 = self.commit("second")
        _git(root, "checkout", "-q", "-b", "side")
        self.side = self.commit("side")
        _git(root, "checkout", "-q", "main")
        _git(root, "merge", "-q", "--no-ff", "side", "-m", "merge side")
        self.c2 = _git(root, "rev-parse", "HEAD")
        _git(root, "remote", "add", "origin", str(root))

    def commit(self, name: str) -> str:
        (self.root / f"{name}.txt").write_text(name, encoding="utf-8")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", name)
        return _git(self.root, "rev-parse", "HEAD")

    def plans(self, *sets):
        for old in self.fixtures.glob("*.json"):
            old.unlink()
        for i, cs in enumerate(sets):
            (self.fixtures / f"cs{i}.json").write_text(json.dumps(cs), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [line.split() for line in self.log.read_text(encoding="utf-8").splitlines()]

    def tags(self) -> list[str]:
        return _git(self.root, "tag", "-l", "console-v*").split()


class Desk:
    """`linear_ops` as the driver and `release_deferral` reach it for the
    deferral card and the repo's rollback card: the open-card read, the
    surface-card read, and the comment and move."""

    NO_CODE_LABEL = linear_ops.NO_CODE_LABEL
    LinearError = linear_ops.LinearError
    window_nodes = staticmethod(linear_ops.window_nodes)

    def __init__(self):
        self.cards: dict[str, dict] = {}
        self.comments: list[tuple[str, str]] = []
        self.moves: list[tuple[str, str]] = []

    def open(self, ident: str, title: str, state: str = "Green Light") -> str:
        self.cards[ident] = {"identifier": ident, "title": title, "state": state,
                             "description": "", "createdAt": "2026-12-12T00:00:00.000Z",
                             "comments": []}
        return ident

    def deferral(self, ident: str = "DRE-500") -> str:
        return self.open(ident, f"{release_deferral.title_prefix(KEY, SURFACE)} — x")

    def _live(self, card):
        return card["state"] not in ("Done", "Canceled", "Duplicate")

    def find_open_prefix(self, prefix):
        found = [c for c in self.cards.values()
                 if c["title"].startswith(prefix) and self._live(c)]
        if not found:
            return None
        card = found[0]
        return {**card, "comments": {"nodes": [{"body": b} for i, b in
                                               reversed(self.comments) if i == card["identifier"]]},
                "duplicates": []}

    def repo_cards_by_title_prefix(self, prefix, *, repo_slug, since):
        return [{"identifier": c["identifier"], "title": c["title"], "state": c["state"],
                 "description": "", "createdAt": c["createdAt"], "completedAt": ""}
                for c in self.cards.values() if c["title"].startswith(prefix)]

    def cmd_comment(self, ident, body, *flags):
        self.comments.append((ident, body))
        return None

    def cmd_state(self, ident, state, *flags, **kw):
        self.moves.append((ident, state))
        if ident in self.cards:
            self.cards[ident]["state"] = state
        return True

    def on(self, ident: str) -> list[str]:
        return [b for i, b in self.comments if i == ident]


class Records:
    """The three release records, recorded."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.raise_on: set[str] = set()
        self.problem = None

    def whats_new(self, **kw):
        self.calls.append(("whats_new", kw))
        if "whats_new" in self.raise_on:
            raise RuntimeError("whats-new broke")
        return {"items": [{"title": "a change"}], "problem": self.problem}

    def linear(self, **kw):
        self.calls.append(("linear", kw))
        if "linear" in self.raise_on:
            raise RuntimeError("linear release broke")
        return {"problem": self.problem}

    def decision(self, record, *, repo, gh=None, out=print):
        self.calls.append(("decision", record, repo))
        if "decision" in self.raise_on:
            raise RuntimeError("deployment broke")
        return "decision recorded: deployment 7 (success)"

    def names(self):
        return [c[0] for c in self.calls]


class Questions:
    """`infra_question` as the driver reaches it, recorded."""

    def __init__(self):
        self.asked: list[dict] = []
        self.closed: list[tuple] = []
        self.answer = None
        self.card = "DRE-900"

    def ask(self, **kw):
        self.asked.append(kw)
        return self.card

    def find(self, repo, surface, base, fingerprint):
        if self.answer is None:
            return infra_question.Question(
                card=self.card, surface=surface, base=base or "none", sha="", fingerprint=fingerprint,
                answer=None, answered_at=None, lane="Green Light", held=False,
                superseded=False, released=False)
        answer, held, lane = self.answer
        return infra_question.Question(
            card=self.card, surface=surface, base=base or "none", sha="", fingerprint=fingerprint,
            answer=answer, answered_at="2026-12-13T18:30:00.000Z" if answer else None,
            lane=lane, held=held, superseded=False, released=False)

    def close_released(self, repo, surface, tag, *, applied):
        self.closed.append((repo, surface, tag, applied))


@pytest.fixture
def caller(tmp_path, monkeypatch):
    c = Caller(tmp_path / "caller")
    monkeypatch.setenv("INFRA_LOG", str(c.log))
    monkeypatch.setenv("INFRA_FIXTURES", str(c.fixtures))
    for name in ("PLAN_FAIL", "PLAN_SAYS", "APPLY_FAIL", "APPLY_SAYS", "NO_TAG", "PUSH_TAG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path / "runner"))
    (tmp_path / "runner").mkdir()
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setattr(release_train, "fetch_checks",
                        lambda repo, sha: release_train.Checks("green", "3 gating check runs green"))
    return c


@pytest.fixture
def desk(monkeypatch):
    d = Desk()
    monkeypatch.setattr(infra_deploy, "linear_ops", d)
    monkeypatch.setattr(release_deferral, "linear_ops", d)
    return d


@pytest.fixture
def records(monkeypatch):
    r = Records()
    monkeypatch.setattr(whats_new_release, "write", r.whats_new)
    monkeypatch.setattr(release_linear, "write", r.linear)
    monkeypatch.setattr(release_decision, "write", r.decision)
    return r


@pytest.fixture
def questions(monkeypatch):
    q = Questions()
    monkeypatch.setattr(infra_question, "ask", q.ask)
    monkeypatch.setattr(infra_question, "find", q.find)
    monkeypatch.setattr(infra_question, "close_released", q.close_released)
    return q


@pytest.fixture
def runs(monkeypatch):
    """The earlier runs at the commit, as the driver reads them for the try."""
    seen: list = []
    monkeypatch.setattr(infra_deploy, "read_runs", lambda repo, title: list(seen))
    return seen


def gate(caller, sha=None, surface=SURFACE, lines=None):
    out = lines if lines is not None else []
    return infra_deploy.gate(repo=REPO, surface=surface, sha=sha or caller.c2,
                             repo_root=caller.root, branch="main", data=caller.data,
                             out=out.append)


def deploy(caller, sha=None, lines=None):
    out = lines if lines is not None else []
    sha = sha or caller.c2
    passed = gate(caller, sha, lines=out)
    assert passed.ok, out
    return infra_deploy.deploy(repo=REPO, surface=SURFACE, sha=sha, base=passed.base,
                               repo_root=caller.root, data=caller.data, out=out.append)


def decisions(lines):
    return [line for line in lines if line.startswith("infra-deploy:")]


# --------------------------------------------------------------------------- #
# the gates                                                                    #
# --------------------------------------------------------------------------- #


class TestTheGates:
    def test_a_green_commit_on_the_line_newer_than_the_tag_passes_with_its_base(self, caller):
        passed = gate(caller)
        assert passed.ok
        assert passed.base == FIRST_TAG

    def test_no_tag_yet_is_base_none(self, caller):
        _git(caller.root, "tag", "-d", FIRST_TAG)
        passed = gate(caller)
        assert passed.ok and passed.base is None

    @pytest.mark.parametrize("case", ["red", "off-line", "contained", "no-infra", "unreadable"])
    def test_each_refusal_is_one_line_and_no_comment(self, caller, desk, case, monkeypatch):
        sha, surface = caller.c2, SURFACE
        if case == "red":
            monkeypatch.setattr(release_train, "fetch_checks", lambda r, s: release_train.Checks(
                "red", "`tests` concluded failure"))
        elif case == "unreadable":
            def broken(r, s):
                raise RuntimeError("gh could not read the checks")
            monkeypatch.setattr(release_train, "fetch_checks", broken)
        elif case == "off-line":
            sha = caller.side
        elif case == "contained":
            sha = caller.c0
        else:
            surface = "web"
        desk.deferral()
        lines: list = []
        passed = gate(caller, sha=sha, surface=surface, lines=lines)
        assert not passed.ok
        said = decisions(lines)
        assert len(said) == 1
        assert said[0].startswith(f"infra-deploy: [{surface}] refused — ")
        assert desk.comments == [] and caller.calls() == []

    def test_a_refusal_exits_non_zero_from_the_cli_before_any_role(self, caller, desk, capsys):
        code = infra_deploy.main(["--repo", REPO, "gate", "--surface", "web", "--sha",
                                  caller.c2, "--repo-root", str(caller.root), "--branch", "main",
                                  "--file", str(caller.root / ".github/bureau/release.json")])
        assert code != 0
        assert "refused —" in capsys.readouterr().out
        assert caller.calls() == []

    def test_the_line_and_the_tag_are_read_through_the_train(self):
        source = (ROOT / "scripts" / "infra_deploy.py").read_text(encoding="utf-8")
        for name in ("release_train.candidates(", "release_train.newest_tag(",
                     "release_train.tag_contains(", "release_train.fetch_checks(",
                     "release_train.tag_is_annotated(", "release_train.tag_target("):
            assert name in source, name


# --------------------------------------------------------------------------- #
# proceed                                                                      #
# --------------------------------------------------------------------------- #


class TestProceed:
    def test_it_applies_the_directory_it_planned_verifies_the_tag_and_closes_the_deferral(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        calls = caller.calls()
        assert [c[0] for c in calls] == ["--plan", "--apply"]
        assert calls[0][1] == calls[1][1]
        assert calls[1][2] == caller.c2
        assert caller.tags() == [FIRST_TAG, "console-v1.1.0"]
        assert desk.on(card)[-1] == "Released as console-v1.1.0"
        assert (card, "Done") in desk.moves
        assert questions.asked == []
        assert questions.closed == [(KEY, SURFACE, "console-v1.1.0", None)]
        said = decisions(lines)
        assert f"infra-deploy: [{SURFACE}] proceed — 1 change(s) at {caller.c2[:7]}, none " \
               "deletes or replaces anything — applying" in said
        assert said[-1] == f"infra-deploy: [{SURFACE}] released console-v1.1.0"

    def test_the_three_records_are_written_once_each_in_the_train_s_order(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(ADD))
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert records.names() == ["whats_new", "linear", "decision"]
        whats_new, linear = records.calls[0][1], records.calls[1][1]
        for kw in (whats_new, linear):
            assert kw["version"] == "console-v1.1.0"
            assert kw["previous_tag"] == FIRST_TAG
            assert kw["sha"] == caller.c2
            assert kw["surface_name"] == SURFACE and kw["repo"] == REPO
            assert kw["data"] == caller.data
        assert linear["whats_new"] == [{"title": "a change"}]
        record = records.calls[2][1]
        assert record["phase"] == "release" and record["code"] == "released"
        assert record["act"] == release_train.RELEASE
        assert record["version"] == "console-v1.1.0"
        assert record["deployed"] == FIRST_TAG
        assert (f"infra-deploy: [{SURFACE}] decision recorded: deployment 7 (success)"
                in lines)

    def test_no_base_hands_the_records_no_previous_tag(self, caller, desk, records, questions,
                                                      runs):
        _git(caller.root, "tag", "-d", FIRST_TAG)
        caller.plans(change_set(ADD))
        assert deploy(caller) == 0
        assert records.calls[0][1]["previous_tag"] is None
        assert caller.tags() == ["console-v1.0.0"]

    @pytest.mark.parametrize("broken", ["whats_new", "linear", "decision", "problem"])
    def test_a_record_that_breaks_changes_neither_the_exit_nor_the_release(
            self, caller, desk, records, questions, runs, broken):
        if broken == "problem":
            records.problem = "no pull-requests: read"
        else:
            records.raise_on.add(broken)
        caller.plans(change_set(ADD))
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] released console-v1.1.0"
        assert desk.on(card)[-1] == "Released as console-v1.1.0"
        assert questions.closed == [(KEY, SURFACE, "console-v1.1.0", None)]


    def test_a_release_whose_only_replacements_are_task_definitions_asks_nothing(
            self, caller, desk, records, questions, runs):
        """DRE-10948: a new task-definition revision deploys on its own."""
        caller.plans(change_set(TASKDEF_REPLACED, ADD))
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert [c[0] for c in caller.calls()] == ["--plan", "--apply"]
        assert questions.asked == []
        said = decisions(lines)
        assert said[-1] == f"infra-deploy: [{SURFACE}] released console-v1.1.0"
        # The record names the replacement that went ahead, never "none replaces".
        assert f"infra-deploy: [{SURFACE}] proceed — 2 change(s) at {caller.c2[:7]}, none " \
               "deletes anything, 1 routine replacement allowed: " \
               "ConsoleStack/ConsoleTaskDefinition (AWS::ECS::TaskDefinition) — applying" in said
        assert not any("replaces anything" in line for line in said)

    def test_a_release_whose_only_replacement_is_cdk_metadata_asks_nothing(
            self, caller, desk, records, questions, runs):
        """DRE-11244: CDK's own metadata record, replaced `Conditional` as in
        DRE-11243, deploys on its own and the proceed names it as routine."""
        caller.plans(change_set(CDK_METADATA_REPLACED, ADD))
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert [c[0] for c in caller.calls()] == ["--plan", "--apply"]
        assert questions.asked == []
        said = decisions(lines)
        assert said[-1] == f"infra-deploy: [{SURFACE}] released console-v1.1.0"
        assert f"infra-deploy: [{SURFACE}] proceed — 2 change(s) at {caller.c2[:7]}, none " \
               "deletes anything, 1 routine replacement allowed: " \
               "ConsoleStack/CDKMetadata (AWS::CDK::Metadata) — applying" in said


# --------------------------------------------------------------------------- #
# stop                                                                         #
# --------------------------------------------------------------------------- #


class TestStop:
    def test_it_asks_once_from_ask_on_stop_and_applies_nothing(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(ADD, REMOVE))
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert [c[0] for c in caller.calls()] == ["--plan"]
        assert len(questions.asked) == 1
        asked = questions.asked[0]
        verdict = infra_stop_rule.classify([change_set(ADD, REMOVE)])
        assert asked["stops"] == verdict.stops
        assert asked["recommendation"] == infra_stop_rule.recommend(verdict.stops)
        assert asked["fingerprint"] == infra_stop_rule.fingerprint(verdict.stops)
        assert asked["base"] == FIRST_TAG and asked["sha"] == caller.c2
        assert asked["repo"] == KEY and asked["surface"] == SURFACE
        assert records.calls == [] and questions.closed == []
        on = desk.on(card)
        assert len(on) == 1
        assert on[0].startswith(
            f"🛑 infra-deploy-asked: {SURFACE} at {caller.c2[:7]} — DRE-900")
        assert pipeline_act.read_trailer(on[0])["act"] == "infra-deploy-ask"
        assert decisions(lines)[-1] == (
            f"infra-deploy: [{SURFACE}] stop — asked on DRE-900 (base {FIRST_TAG})")

    def test_ask_is_called_from_ask_on_stop_and_nowhere_else(self):
        source = (ROOT / "scripts" / "infra_deploy.py").read_text(encoding="utf-8")
        assert source.count("infra_question.ask(") == 1
        body = source[source.index("def ask_on_stop("):]
        body = body[:body.index("\ndef ", 1)]
        assert "infra_question.ask(" in body

    def test_a_second_run_on_the_same_fingerprint_adds_no_comment(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(REMOVE))
        card = desk.deferral()
        assert deploy(caller) == 0
        assert deploy(caller) == 0
        assert len(desk.on(card)) == 1
        assert len(questions.asked) == 2

    def test_with_no_deferral_card_the_question_is_still_asked(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(REMOVE))
        assert deploy(caller) == 0
        assert len(questions.asked) == 1
        assert desk.comments == []

    def test_the_ceo_s_deploy_applies_at_this_commit_and_spends_the_yes(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(REMOVE))
        questions.answer = ("deploy", False, "Green Light")
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert [c[0] for c in caller.calls()] == ["--plan", "--apply"]
        assert caller.calls()[1][2] == caller.c2
        assert questions.closed == [(KEY, SURFACE, "console-v1.1.0", "DRE-900")]
        assert records.names() == ["whats_new", "linear", "decision"]
        said = decisions(lines)
        assert any(line.startswith(
            f"infra-deploy: [{SURFACE}] approved by the CEO on DRE-900 at ") and
            line.endswith(" PT — applying") for line in said)

    @pytest.mark.parametrize("answer", [("hold", True, "Green Light"), (None, True, "Done")])
    def test_a_held_question_applies_nothing_and_exits_zero(
            self, caller, desk, records, questions, runs, answer):
        caller.plans(change_set(REMOVE))
        questions.answer = answer
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert [c[0] for c in caller.calls()] == ["--plan"]
        assert records.calls == [] and questions.closed == []
        assert decisions(lines)[-1] == (
            f"infra-deploy: [{SURFACE}] held — DRE-900 answered hold or left Green Light "
            "without a yes")


class TestAPlanWithNothingToAsk:
    """An empty plan is nothing to do, not a failure; a change set the stop
    rule cannot read is a failure that says which one, never a Python error."""

    def test_an_empty_plan_applies_nothing_asks_nothing_and_exits_zero(
            self, caller, desk, records, questions, runs):
        caller.plans()
        card = desk.deferral()
        before = caller.tags()
        lines: list = []
        assert deploy(caller, lines=lines) == 0
        assert [c[0] for c in caller.calls()] == ["--plan"]
        assert questions.asked == [] and questions.closed == []
        assert records.calls == [] and desk.on(card) == []
        assert caller.tags() == before
        assert decisions(lines)[-1] == (
            f"infra-deploy: [{SURFACE}] nothing to apply — the plan holds no change set "
            f"at {caller.c2[:7]}")
        assert not any("ValueError" in line for line in lines)

    def test_an_unparseable_change_set_is_red_and_names_it_without_asking(
            self, caller, desk, records, questions, runs):
        caller.plans()
        (caller.fixtures / "cs0.json").write_text("{not json", encoding="utf-8")
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert [c[0] for c in caller.calls()] == ["--plan"]
        assert questions.asked == []
        on = desk.on(card)
        assert len(on) == 1
        body = on[0]
        what = next(line for line in body.splitlines() if line.startswith("What failed:"))
        assert "infra-change: stop —" in what and "unparseable file" in what
        assert "ValueError" not in body and "Stop(" not in body
        assert "Nothing was applied" in body
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at read — try 1 of 2"

    def test_a_delete_beside_a_change_set_not_ready_is_red_and_asks_nothing(
            self, caller, desk, records, questions, runs):
        pending = dict(change_set(ADD, stack="DataStack", cs_id="arn:cs/data"),
                       Status="CREATE_PENDING")
        caller.plans(change_set(REMOVE), pending)
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert questions.asked == []
        body = desk.on(card)[0]
        assert "change set not ready" in body and "DataStack" in body
        assert "ValueError" not in body
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at read — try 1 of 2"


class TestAYesIsSpentOnce:
    """On a fake board: the yes released `<tag>`, and the same deletes after
    it are a new question with nothing applied."""

    @pytest.fixture
    def board(self, monkeypatch):
        linear = FakeLinear()
        monkeypatch.setattr(infra_question, "linear_ops", linear)
        monkeypatch.setattr(infra_question, "door_reads", FakeDoor(linear))
        monkeypatch.setattr(infra_question, "ceo_ids", lambda: frozenset({CEO}))
        return linear

    def test_a_later_run_on_the_same_deletes_asks_again(
            self, caller, desk, records, board, runs):
        caller.plans(change_set(REMOVE))
        assert deploy(caller, sha=caller.c1) == 0
        first = board.created[0]["identifier"]
        board.say(first, "deploy", CEO)
        assert deploy(caller, sha=caller.c1) == 0
        assert caller.tags() == [FIRST_TAG, "console-v1.1.0"]
        assert board.cards[first]["state"]["name"] == "Done"
        assert any(b == "Released as console-v1.1.0" for i, b in board.comments if i == first)

        before = len(caller.calls())
        lines: list = []
        assert deploy(caller, sha=caller.c2, lines=lines) == 0
        assert len(board.created) == 2
        second = board.created[1]["identifier"]
        assert "base=console-v1.1.0" in board.created[1]["description"].splitlines()[0]
        assert [c[0] for c in caller.calls()[before:]] == ["--plan"]
        assert caller.tags() == [FIRST_TAG, "console-v1.1.0"]
        assert decisions(lines)[-1] == (
            f"infra-deploy: [{SURFACE}] stop — asked on {second} (base console-v1.1.0)")

    def test_a_proceed_release_supersedes_a_question_open_from_an_earlier_base(
            self, caller, desk, records, board, runs):
        caller.plans(change_set(REMOVE))
        assert deploy(caller, sha=caller.c1) == 0
        stale = board.created[0]["identifier"]
        caller.plans(change_set(ADD))
        assert deploy(caller, sha=caller.c2) == 0
        assert caller.tags() == [FIRST_TAG, "console-v1.1.0"]
        said = [b for i, b in board.comments if i == stale]
        assert any(b.startswith("↪️ infra-delete-superseded:") for b in said)


# --------------------------------------------------------------------------- #
# failure                                                                      #
# --------------------------------------------------------------------------- #


def _ok(n, when):
    return {"status": "completed", "conclusion": "success", "created_at": when,
            "html_url": f"https://x/runs/{n}"}


def _bad(n, when):
    return {"status": "completed", "conclusion": "failure", "created_at": when,
            "html_url": f"https://x/runs/{n}"}


class TestFailure:
    def test_a_smoke_failure_says_rolled_back_and_who_acts_next_on_try_1(
            self, caller, desk, records, questions, runs, monkeypatch):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("APPLY_FAIL", "smoke")
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        on = desk.on(card)
        assert len(on) == 1
        body = on[0]
        assert body.startswith(f"❌ infra-deploy-failed: {SURFACE} at {caller.c2[:7]} · try 1 of 2")
        assert "infra-apply-failed: smoke — the check went red" in body
        assert "rolled back" in body
        assert "next lap" in body
        assert pipeline_act.read_trailer(body)["act"] == "infra-deploy-failure"
        assert records.calls == [] and questions.closed == []
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at smoke — try 1 of 2"

    def test_try_2_says_the_train_will_not_try_this_commit_again(
            self, caller, desk, records, questions, runs, monkeypatch):
        runs.append(_bad(1, "2026-12-13T10:00:00Z"))
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("APPLY_FAIL", "smoke")
        assert deploy(caller) != 0
        body = desk.on(card)[0]
        assert "· try 2 of 2" in body.splitlines()[0]
        assert "will not try this commit again" in body
        assert "next commit merged to main" in body

    def test_a_failed_rollback_says_production_may_be_partly_changed(
            self, caller, desk, records, questions, runs, monkeypatch):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("APPLY_FAIL", "rollback")
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        body = desk.on(card)[0]
        assert "the rollback did not restore everything" in body
        assert "partly changed" in body
        assert "operator" in body and "now" in body
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at rollback — try 1 of 2"

    def test_a_failed_plan_says_planning_the_change_and_nothing_applied(
            self, caller, desk, records, questions, runs, monkeypatch):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("PLAN_FAIL", "1")
        assert deploy(caller) != 0
        body = desk.on(card)[0]
        assert "planning the change" in body
        assert "Nothing was applied" in body
        assert [c[0] for c in caller.calls()] == ["--plan"]

    def test_an_untagged_apply_fails_the_train_s_tag_check(
            self, caller, desk, records, questions, runs, monkeypatch):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("NO_TAG", "1")
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert desk.on(card)[0].startswith("❌ infra-deploy-failed:")
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at tag — try 1 of 2"
        assert records.calls == []

    def test_with_no_deferral_card_the_comment_goes_to_the_rollback_card(
            self, caller, desk, records, questions, runs, monkeypatch):
        rolled = desk.open("DRE-600", "RELEASE ROLLED BACK: console v1.0.9")
        caller.plans(change_set(ADD))
        monkeypatch.setenv("APPLY_FAIL", "smoke")
        assert deploy(caller) != 0
        assert len(desk.on(rolled)) == 1
        assert desk.on(rolled)[0].startswith("❌ infra-deploy-failed:")

    def test_with_no_card_open_at_all_the_run_is_still_red(
            self, caller, desk, records, questions, runs, monkeypatch):
        caller.plans(change_set(ADD))
        monkeypatch.setenv("APPLY_FAIL", "smoke")
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert desk.comments == []
        assert decisions(lines)[-1].startswith(f"infra-deploy: [{SURFACE}] failed at smoke")

    def test_a_yes_that_fails_is_told_on_the_question_card_try_1(
            self, caller, desk, records, questions, runs, monkeypatch):
        runs.append(_ok(1, "2026-12-13T10:00:00Z"))
        caller.plans(change_set(REMOVE))
        card = desk.deferral()
        questions.answer = ("deploy", False, "Green Light")
        monkeypatch.setenv("APPLY_FAIL", "smoke")
        assert deploy(caller) != 0
        assert len(desk.on(card)) == 2  # the asked comment, then the failure
        on_question = desk.on("DRE-900")
        assert len(on_question) == 1
        assert "· try 1 of 2" in on_question[0].splitlines()[0]
        assert "next lap" in on_question[0]
        assert "still stands" not in on_question[0]
        assert questions.closed == []

    def test_a_yes_that_fails_twice_says_the_yes_still_stands(
            self, caller, desk, records, questions, runs, monkeypatch):
        runs.extend([_ok(1, "2026-12-13T10:00:00Z"), _bad(2, "2026-12-13T11:00:00Z")])
        caller.plans(change_set(REMOVE))
        desk.deferral()
        questions.answer = ("deploy", False, "Green Light")
        monkeypatch.setenv("APPLY_FAIL", "smoke")
        assert deploy(caller) != 0
        body = desk.on("DRE-900")[0]
        assert "· try 2 of 2" in body.splitlines()[0]
        assert "still stands" in body
        assert "next merge to main" in body
        assert "reply deploy again" in body

    @pytest.mark.parametrize("step", ["smoke", "rollback", "migrations"])
    @pytest.mark.parametrize("earlier", [[], [_bad(1, "2026-12-13T10:00:00Z")]])
    def test_no_comment_sends_anyone_to_a_hand_deploy(
            self, caller, desk, records, questions, runs, monkeypatch, step, earlier):
        runs.extend(earlier)
        caller.plans(change_set(REMOVE))
        desk.deferral()
        questions.answer = ("deploy", False, "Green Light")
        monkeypatch.setenv("APPLY_FAIL", step)
        deploy(caller)
        for _, body in desk.comments:
            # The rolled-back line compares a migration with a hand deploy's
            # (DRE-10461); it sends nobody to make one.
            body = body.replace(ROLLED_BACK, "")
            assert "deploy.sh" not in body
            assert "by hand" not in body.lower()
            assert "hand deploy" not in body.lower()
            assert "redeploy" not in body.lower()

    def test_the_asked_comment_sends_no_one_to_a_hand_deploy(
            self, caller, desk, records, questions, runs):
        caller.plans(change_set(REMOVE))
        desk.deferral()
        deploy(caller)
        for _, body in desk.comments:
            assert "deploy.sh" not in body and "by hand" not in body.lower()


# --------------------------------------------------------------------------- #
# the retry rule                                                               #
# --------------------------------------------------------------------------- #


def _run(conclusion, i, status="completed"):
    return {"status": status, "conclusion": conclusion,
            "created_at": f"2026-12-13T1{i}:00:00Z", "html_url": f"https://x/runs/{i}"}


def _state(*conclusions):
    runs = [_run(c, i) for i, c in enumerate(conclusions)]
    # Handed oldest last, so the rule's own sort is what is tested.
    return infra_deploy.run_state(list(reversed(runs)))


class TestRunState:
    def test_none_is_dispatch(self):
        assert infra_deploy.run_state([]) == infra_deploy.RunState("dispatch", 0, None)

    def test_one_in_progress_is_started(self):
        state = infra_deploy.run_state([_run(None, 1, status="in_progress")])
        assert state.action == "started" and state.newest_url == "https://x/runs/1"

    @pytest.mark.parametrize("status", ["queued", "waiting", "pending", "requested"])
    def test_any_run_not_completed_is_started(self, status):
        runs = [_run("failure", 1), _run("failure", 2), _run(None, 0, status=status)]
        assert infra_deploy.run_state(runs).action == "started"

    @pytest.mark.parametrize("conclusions, action, failed", [
        (("success",), "started", 0),
        (("success", "cancelled"), "dispatch", 0),
        (("success", "failure"), "dispatch", 1),
        (("success", "failure", "failure"), "not-retried", 2),
        (("success", "failure", "cancelled"), "dispatch", 1),
        (("failure", "cancelled"), "dispatch", 1),
        (("failure", "failure"), "not-retried", 2),
        (("success", "skipped"), "dispatch", 0),
        (("failure", "skipped"), "dispatch", 1),
        (("success", "failure", "skipped"), "dispatch", 1),
    ])
    def test_the_card_s_cases(self, conclusions, action, failed):
        state = _state(*conclusions)
        assert (state.action, state.failed) == (action, failed)
        assert state.newest_url == f"https://x/runs/{len(conclusions) - 1}"

    def test_it_makes_no_read(self, monkeypatch):
        def no(*a, **k):
            raise AssertionError("run_state read something")
        monkeypatch.setattr(subprocess, "run", no)
        monkeypatch.setattr(infra_deploy, "read_runs", no)
        monkeypatch.setattr(infra_deploy, "linear_ops", None)
        assert _state("success", "failure").action == "dispatch"


# --------------------------------------------------------------------------- #
# the workflow                                                                 #
# --------------------------------------------------------------------------- #


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _on(doc):
    return doc.get("on") or doc.get(True)


def _deploy_job(doc):
    """`deploy`, found by name: since DRE-11236 the one other job is `chip`."""
    jobs = doc["jobs"]
    assert set(jobs) == {"chip", "deploy"}, list(jobs)
    return jobs["deploy"]


def _chip_job(doc):
    jobs = doc["jobs"]
    assert set(jobs) == {"chip", "deploy"}, list(jobs)
    return jobs["chip"]


class TestTheWorkflow:
    def test_the_inputs_and_secrets_are_the_contract_s(self):
        call = _on(_workflow())["workflow_call"]
        inputs = call["inputs"]
        assert set(inputs) == {"pipeline_ref", "sha", "surface", "role_arn", "aws_region"}
        for name in ("pipeline_ref", "sha", "surface", "role_arn"):
            assert inputs[name]["required"] is True, name
        assert inputs["aws_region"]["default"] == "us-west-2"
        secrets = call["secrets"]
        assert set(secrets) == {"LINEAR_API_KEY", "LINEAR_RELEASE_KEY", "BUREAU_APP_ID",
                                "BUREAU_APP_PRIVATE_KEY"}
        assert secrets["LINEAR_API_KEY"]["required"] is True
        for name in ("LINEAR_RELEASE_KEY", "BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"):
            assert secrets[name]["required"] is False, name

    def test_no_job_level_permissions(self):
        doc = _workflow()
        for job in doc["jobs"].values():
            assert "permissions" not in job

    def test_the_deploy_job_runs_in_the_infra_deploy_environment(self):
        assert _deploy_job(_workflow())["environment"] == "infra-deploy"

    def test_the_lane_is_the_train_s(self):
        concurrency = _deploy_job(_workflow())["concurrency"]
        assert concurrency["group"] == "release:${{ github.repository }}:${{ inputs.surface }}"
        assert concurrency["cancel-in-progress"] is False

    def test_the_read_door_variables_are_on_the_job(self):
        env = _deploy_job(_workflow())["env"]
        assert env["BUREAU_READ"] == "${{ vars.BUREAU_READ || 'off' }}"
        assert env["BUREAU_READ_URL"] == "${{ vars.BUREAU_READ_URL }}"
        assert env["BUREAU_READ_AUDIENCE"] == "${{ vars.BUREAU_READ_AUDIENCE }}"
        assert env["BUREAU_PIPELINE_REF"] == "${{ inputs.pipeline_ref }}"

    def test_the_internal_checkout_threads_pipeline_ref_verbatim(self):
        """DRE-2026: the checker requires the one spelling every workflow uses."""
        internal = [s for s in self._steps()
                    if (s.get("with") or {}).get("path") == ".bureau-pipeline"]
        assert len(internal) == 1
        assert internal[0]["with"]["ref"] == "${{ inputs.pipeline_ref || 'main' }}"

    def _steps(self):
        return _deploy_job(_workflow())["steps"]

    def _driver(self, sub):
        found = [s for s in self._steps()
                 if f"scripts/infra_deploy.py" in (s.get("run") or "")
                 and re.search(rf"\b{sub}\b", s.get("run") or "")]
        assert len(found) == 1, sub
        return found[0]

    def test_the_driver_step_is_handed_both_linear_keys(self):
        env = self._driver("deploy")["env"]
        assert env["LINEAR_RELEASE_KEY"] == "${{ secrets.LINEAR_RELEASE_KEY }}"
        assert env["LINEAR_API_KEY"] == "${{ secrets.LINEAR_API_KEY }}"
        assert env["GH_TOKEN"] == "${{ github.token }}"

    def test_the_gate_runs_before_the_role_and_the_role_before_the_deploy(self):
        steps = self._steps()
        gate_at = steps.index(self._driver("gate"))
        deploy_at = steps.index(self._driver("deploy"))
        role = [i for i, s in enumerate(steps)
                if "configure-aws-credentials" in (s.get("uses") or "")]
        assert len(role) == 1
        assert gate_at < role[0] < deploy_at
        assert steps[role[0]]["with"]["role-to-assume"] == "${{ inputs.role_arn }}"
        assert steps[role[0]]["with"]["aws-region"] == "${{ inputs.aws_region }}"
        assert "if" not in steps[role[0]]

    def test_the_sha_is_checked_out_with_the_app_token_when_there_is_one(self):
        checkout = [s for s in self._steps() if (s.get("uses") or "").startswith("actions/checkout")
                    and (s.get("with") or {}).get("ref") == "${{ inputs.sha }}"]
        assert len(checkout) == 1
        assert checkout[0]["with"]["token"] == "${{ steps.app.outputs.token || github.token }}"
        assert checkout[0]["with"]["fetch-depth"] == 0

    def test_no_keel_input_and_no_registry_step(self):
        text = WORKFLOW.read_text(encoding="utf-8").lower()
        call = _on(_workflow())["workflow_call"]
        for name in list(call["inputs"]) + list(call["secrets"]):
            assert "keel" not in name.lower() and "registry" not in name.lower()
        for step in self._steps():
            blob = json.dumps(step).lower()
            assert "keel" not in blob and "npm login" not in blob and "codeartifact" not in blob
        assert "keel_read_role_arn" not in text

    def test_no_step_touches_the_oidc_request_variables(self):
        for step in self._steps():
            blob = json.dumps(step)
            assert "ACTIONS_ID_TOKEN_REQUEST_URL" not in blob
            assert "ACTIONS_ID_TOKEN_REQUEST_TOKEN" not in blob
        env = _deploy_job(_workflow())["env"]
        assert not any(k.startswith("ACTIONS_ID_TOKEN") for k in env)


class TestTheChipJob:
    """DRE-11236: a LIGHT job ahead of `deploy` reads the surface's chip from
    release.json, so `deploy` can ask for an Intel machine, and an unknown
    value stops the run before `deploy` starts or the role is assumed."""

    def _steps(self):
        return _chip_job(_workflow())["steps"]

    def _arch_step(self):
        found = [s for s in self._steps() if "release_train.py" in (s.get("run") or "")]
        assert len(found) == 1
        return found[0]

    def test_deploy_needs_chip(self):
        needs = _deploy_job(_workflow())["needs"]
        assert needs in ("chip", ["chip"]), needs
        assert "needs" not in _chip_job(_workflow())

    def test_deploy_reads_the_chip_job_s_output_where_it_runs(self):
        assert "needs.chip.outputs.arch == 'x64'" in _deploy_job(_workflow())["runs-on"]

    def test_chip_has_no_environment_and_no_secrets(self):
        chip = _chip_job(_workflow())
        assert "environment" not in chip
        assert "secrets." not in json.dumps(chip)
        assert "permissions" not in chip

    def test_chip_checks_out_the_pipeline_and_the_caller_at_the_commit(self):
        checkouts = [s for s in self._steps()
                     if (s.get("uses") or "").startswith("actions/checkout@")]
        internal = [s for s in checkouts
                    if (s.get("with") or {}).get("path") == ".bureau-pipeline"]
        assert len(internal) == 1
        assert internal[0]["with"]["repository"] == "dreadnought-foundry/bureau-pipeline"
        assert internal[0]["with"]["ref"] == "${{ inputs.pipeline_ref || 'main' }}"
        caller = [s for s in checkouts if (s.get("with") or {}).get("ref") == "${{ inputs.sha }}"]
        assert len(caller) == 1 and "path" not in caller[0]["with"]
        arch_at = self._steps().index(self._arch_step())
        assert all(self._steps().index(s) < arch_at for s in checkouts)

    def test_chip_runs_the_arch_subcommand_naming_the_surface_through_env(self):
        step = self._arch_step()
        assert step["id"] == "chip"
        assert step["env"]["SURFACE"] == "${{ inputs.surface }}"
        run = step["run"]
        assert "${{" not in run and "inputs.surface" not in run
        assert re.search(r'release_train\.py \\\n\s+--repo "\$GITHUB_REPOSITORY" '
                         r'arch --surface "\$SURFACE"', run), run
        assert re.search(r"grep -E '\^arch=' .*>> \"\$GITHUB_OUTPUT\"", run), run
        assert "continue-on-error" not in step
        assert _chip_job(_workflow())["outputs"] == {"arch": "${{ steps.chip.outputs.arch }}"}

    def test_the_workflow_call_contract_does_not_change(self):
        """No product's stub changes: same inputs, same secrets."""
        call = _on(_workflow())["workflow_call"]
        assert set(call["inputs"]) == {"pipeline_ref", "sha", "surface", "role_arn",
                                       "aws_region"}
        assert set(call["secrets"]) == {"LINEAR_API_KEY", "LINEAR_RELEASE_KEY",
                                        "BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"}


#: The line the `chip` job prints for an x64 surface (the train's plan prints
#: the same one, `tests/test_release_train.py`).
_INTEL_LINE = ("[app] needs an Intel machine: its job asks for Blacksmith's when the "
               "organization's switch names blacksmith and RunsOn's otherwise; where "
               "that service is not installed, the job waits for a machine and does "
               "not start")


def _arch_cli(tmp_path, capsys, surfaces, surface="app"):
    path = tmp_path / "release.json"
    path.write_text(json.dumps({"surfaces": surfaces}))
    code = release_train.main(["--repo", "dreadnought-foundry/demo",
                               "--file", str(path), "arch", "--surface", surface])
    out, err = capsys.readouterr()
    return code, out.splitlines(), err


def _surface_entry(**over):
    entry = {"tag_series": ["app/v*"], "paths": [], "script": "infra/release.sh",
             "rollback": "make rollback", "spacing_minutes": 0, "auto": True,
             "identity": "app-release", "infra": {"script": "infra/deploy.sh"}}
    entry.update(over)
    return entry


class TestTheArchSubcommand:
    def test_an_x64_surface_prints_its_chip_and_the_intel_line(self, tmp_path, capsys):
        code, out, _ = _arch_cli(tmp_path, capsys, {"app": _surface_entry(arch="x64")})
        assert code == 0
        assert "arch=x64" in out
        assert f"{release_train.TAG}: {_INTEL_LINE}" in out

    @pytest.mark.parametrize("over, printed", [({}, "arch="), ({"arch": "arm64"}, "arch=arm64")],
                             ids=["no-arch", "arm64"])
    def test_any_other_accepted_chip_prints_it_and_no_intel_line(self, tmp_path, capsys,
                                                                 over, printed):
        code, out, _ = _arch_cli(tmp_path, capsys, {"app": _surface_entry(**over)})
        assert code == 0
        assert [line for line in out if line.startswith("arch=")] == [printed]
        assert not any("needs an Intel machine" in line for line in out)

    @pytest.mark.parametrize("value", ["amd64", "intel", 64])
    def test_an_unknown_chip_is_refused_naming_the_surface_and_the_value(
            self, tmp_path, capsys, value):
        code, out, err = _arch_cli(tmp_path, capsys, {"app": _surface_entry(arch=value)})
        assert code == 1
        assert "app.arch" in err and repr(value) in err, err
        # The output line is there, and the refused value never reaches it.
        assert [line for line in out if line.startswith("arch=")] == ["arch="]

    def test_only_the_named_surface_s_chip_is_read(self, tmp_path, capsys):
        code, out, _ = _arch_cli(tmp_path, capsys, {
            "app": _surface_entry(arch="x64"), "web": _surface_entry(arch="amd64")})
        assert code == 0 and "arch=x64" in out

    def test_an_undeclared_surface_is_left_to_the_gate(self, tmp_path, capsys):
        """`Pass the train's gates` refuses a surface release.json does not
        declare, in its own words; the chip job does not race it."""
        code, out, err = _arch_cli(tmp_path, capsys, {"web": _surface_entry()})
        assert code == 0
        assert [line for line in out if line.startswith("arch=")] == ["arch="]
        assert "declares no surface 'app'" in "\n".join(out) + err


# --------------------------------------------------------------------------- #
# the standard                                                                 #
# --------------------------------------------------------------------------- #

STUB = """name: Infra deploy
run-name: Infra deploy ${{ inputs.surface }} at ${{ inputs.sha }}
on:
  workflow_dispatch:
    inputs:
      sha:
        type: string
        required: true
      surface:
        type: string
        required: true
permissions:
  id-token: write
  contents: write
  checks: read
  actions: read
  deployments: write
  pull-requests: read
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/infra-deploy.yml@stable
    secrets:
      LINEAR_RELEASE_KEY: ${{ secrets.LINEAR_RELEASE_KEY }}
      LINEAR_API_KEY: ${{ secrets.LINEAR_API_KEY }}
      BUREAU_APP_ID: ${{ secrets.BUREAU_APP_ID }}
      BUREAU_APP_PRIVATE_KEY: ${{ secrets.BUREAU_APP_PRIVATE_KEY }}
    with:
      pipeline_ref: stable
      sha: ${{ inputs.sha }}
      surface: ${{ inputs.surface }}
      role_arn: <the repo's infrastructure deploy role ARN>
"""


def _yaml_blocks(path: Path) -> list[str]:
    return re.findall(r"```yaml\n(.*?)```", path.read_text(encoding="utf-8"), re.S)


def _secret_lines(block: str) -> list[str]:
    lines = block.splitlines()
    at = next(i for i, line in enumerate(lines) if line.strip() == "secrets:")
    out = []
    for line in lines[at + 1:]:
        if not line.startswith("      "):
            break
        out.append(line.strip())
    return out


class TestTheStandard:
    def _stub(self) -> str:
        found = [b for b in _yaml_blocks(STANDARD) if "infra-deploy.yml@stable" in b]
        assert len(found) == 1
        return found[0]

    def test_it_carries_the_stub_word_for_word(self):
        assert self._stub() == STUB

    def test_the_stub_s_secrets_are_the_train_stub_s_less_the_role(self):
        train = [b for b in _yaml_blocks(ROOT / "standards" / "release-train.md")
                 if "release-train.yml@stable" in b]
        assert len(train) == 1
        expected = [line for line in _secret_lines(train[0])
                    if not line.startswith("RELEASE_ROLE_ARN:")]
        assert _secret_lines(self._stub()) == expected
        assert len(expected) == 4

    def test_it_says_what_a_product_repo_owes(self):
        text = " ".join(STANDARD.read_text(encoding="utf-8").split())
        for needle in ('"infra": {"script": "<path>"}', "--plan <dir>", "--apply <dir>",
                       "every nested stack's change set", "--include-nested-stacks",
                       "infra-apply-failed: <step> — <why>", "stops the deploy",
                       "`infra-deploy` GitHub Environment", "default branch",
                       "environment:infra-deploy", "no other", "DeltaSolv's `release.sh`",
                       "OIDC token", "Keel", "DRE-10149", "RELEASE_SHA",
                       "no other workflow in the repo"):
            assert needle in text, needle

    def test_it_says_a_missing_nested_change_set_stops_the_deploy(self):
        text = " ".join(STANDARD.read_text(encoding="utf-8").split())
        assert re.search(r"nested change set[^.]*(?:not write|missing)[^.]*stops the deploy",
                         text), "the missing-nested sentence"

    def test_it_says_what_the_plan_writes_when_there_is_nothing_to_change(self):
        text = " ".join(STANDARD.read_text(encoding="utf-8").split())
        assert re.search(r"nothing to change[^.]*writes no file", text), "the empty-plan sentence"
        assert "infra-deploy: [<surface>] nothing to apply" in text


# --------------------------------------------------------------------------- #
# the acts, the log line and the lane contract                                 #
# --------------------------------------------------------------------------- #

ROWS = {
    "infra-deploy-ask": {"tag": "infra-deploy-asked", "kind": "hold", "state": "escalated",
                         "next_actor": "operator", "subscriber": "reconcile.yml",
                         "cadence_s": None},
    "infra-deploy-failure": {"tag": "infra-deploy-failed", "kind": "hold",
                             "state": "unchanged", "next_actor": "operator",
                             "subscriber": "release-train.yml", "cadence_s": None},
}


class TestTheActs:
    def test_the_two_rows_are_declared_as_the_console_declares_them(self):
        source = (ROOT / "scripts" / "infra_deploy.py").read_text(encoding="utf-8")
        for name, want in ROWS.items():
            row = pipeline_act.record(name)
            for key, value in want.items():
                assert row[key] == value, (name, key)
            assert row["discharges"] is None
            assert row["emits"]["file"] == "scripts/infra_deploy.py"
            assert source.count(row["emits"]["anchor"]) == 1
            assert row["cadence_why"].startswith("Null")

    def test_they_sit_before_the_last_two_rows(self):
        names = list(pipeline_act.acts())
        assert names[-2:] == ["hand-work-overdue", "promotion-stalled"]
        ask = names.index("infra-deploy-ask")
        assert names[ask + 1] == "infra-deploy-failure"
        assert names.index("infra-delete-supersede") < ask < names.index("hand-work-overdue")

    def test_the_registry_has_no_problem(self):
        assert pipeline_act.problems() == []

    def test_the_failure_row_names_the_operator_now_after_any_refusal_at_the_tag(self):
        """A refusal at the tag leaves a live change unrecorded, and no later
        try records it, so the row names the operator now for every one."""
        row = pipeline_act.record("infra-deploy-failure")
        for field in ("means", "cadence_why"):
            text = row[field]
            assert "the release tag failed the train's tag check" in text, field
            assert "`tag-not-pushed`" in text, field
            assert "`tag-origin-unread`" in text, field
        assert "nobody on try 1" in row["means"]

    def test_the_log_line_is_declared(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        rows = [r for r in doc["log_lines"] if r["tag"] == "infra-deploy:"]
        assert len(rows) == 1
        assert rows[0]["printed_by"] == "scripts/infra_deploy.py"
        assert rows[0]["constant"] == "TAG"
        assert infra_deploy.TAG == "infra-deploy:"
        assert ("`infra-deploy: [<surface>] nothing to apply — the plan holds no change set "
                "at <short sha>`") in rows[0]["when"]


class TestTheLaneContract:
    def _lane(self, name):
        return lane_contract.lane(name)["clauses"]

    def test_green_light_and_done_permit_the_workflow(self):
        for name in ("Green Light", "Done"):
            assert "infra-deploy.yml" in self._lane(name)["writers"]["who"], name
        contract = lane_contract.load()
        for lane in contract["lanes"]:
            who = ((lane.get("clauses") or {}).get("writers") or {}).get("who") or []
            if lane["name"] not in ("Green Light", "Done"):
                assert "infra-deploy.yml" not in who, lane["name"]

    def test_the_arrival_names_ask_on_stop_as_its_one_caller(self):
        records = [r for r in lane_contract.lane("Green Light")["clauses"]["entrance"]["arrivals"]
                   if r["kind"] == "infra-delete-question"]
        assert [r["callers"] for r in records] == [["infra_deploy.py#ask_on_stop"]]

    def test_the_done_entrance_names_both_classes(self):
        """The driver closes the deferral card (`release_deferral.close_deferral`)
        and the question card (`infra_question.close_released`) into Done."""
        source = (ROOT / "scripts" / "infra_deploy.py").read_text(encoding="utf-8")
        assert "release_deferral.close_deferral(" in source
        assert "infra_question.close_released(" in source
        done = self._lane("Done")
        for text in (done["entrance"]["text"], done["writers"]["text"]):
            ours = text[text.index("`infra-deploy.yml`"):]
            assert "Released as <tag>" in ours
            assert "kind (h)" in ours
            assert "deferred release" in ours
            assert "DRE-5234" in ours
        writers = done["writers"]["text"]
        ours = writers[writers.index("And `infra-deploy.yml`"):]
        assert ours.startswith("And `infra-deploy.yml`, for two classes only:")
        assert "release_deferral.close_deferral" in ours
        assert "infra_question.close_released" in ours
        what = lane_contract.load()["writers"]["infra-deploy.yml"]["what"]
        assert "deferred release" in what and "Released as <tag>" in what

    def test_the_rendered_contract_carries_it(self):
        rendered = (ROOT / "docs" / "lane-contract.md").read_text(encoding="utf-8")
        assert rendered.count("infra-deploy.yml") >= 4
        assert "infra_deploy.py#ask_on_stop" in rendered


# --------------------------------------------------------------------------- #
# DRE-10461: the surface's Node, the rollback's two lines, the tag on origin   #
# and a refused plan                                                           #
# --------------------------------------------------------------------------- #

ROLLED_BACK = ("The change was rolled back: every stack and every part of the release are "
               "as they were. A database migration that ran stays applied, as on a hand "
               "deploy.")
PARTLY_CHANGED = ("Not as it was: the rollback did not restore everything, so production "
                  "may be partly changed.")
NOTHING_APPLIED = "Nothing was applied, so production is as it was."
TRAIN = ROOT / ".github" / "workflows" / "release-train.yml"


def _field(body: str, name: str) -> str:
    """The one `<name>: …` line of a failure comment."""
    found = [line for line in body.splitlines() if line.startswith(f"{name}: ")]
    assert len(found) == 1, (name, body)
    return found[0][len(name) + 2:]


class TestTheRollbackLines:
    """The driver's two lines say what is true: every step but `rollback`
    restored everything but a migration; `rollback` left something changed."""

    @pytest.mark.parametrize("step", ["release", "smoke"])
    def test_a_restored_failure_reads_rolled_back_and_names_no_operator(
            self, caller, desk, records, questions, runs, monkeypatch, step):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("APPLY_SAYS", f"infra-apply-failed: {step} — the bundle did not upload")
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        body = desk.on(card)[0]
        assert _field(body, "Production") == ROLLED_BACK
        assert _field(body, "What failed") == (
            f"`infra-apply-failed: {step} — the bundle did not upload`")
        assert "operator" not in _field(body, "Who acts next")
        assert _field(body, "Who acts next").startswith("nobody yet")
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at {step} — try 1 of 2"
        assert records.calls == []

    def test_a_rollback_that_left_a_stack_changed_reads_partly_changed_and_names_the_operator(
            self, caller, desk, records, questions, runs, monkeypatch):
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("APPLY_SAYS",
                           "infra-apply-failed: rollback — smoke failed; left applied: AppStack")
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        body = desk.on(card)[0]
        assert _field(body, "Production") == PARTLY_CHANGED
        assert "left applied: AppStack" in _field(body, "What failed")
        assert _field(body, "Who acts next").startswith("the operator")
        assert "read the linked run" in _field(body, "Who acts next")
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at rollback — try 1 of 2"

    def test_the_constants_are_the_contract_s_words(self):
        assert infra_deploy._ROLLED_BACK == ROLLED_BACK
        assert infra_deploy._ROLLBACK_FAILED == PARTLY_CHANGED

    def test_the_docstring_says_what_each_line_means(self):
        doc = " ".join((infra_deploy.__doc__ or "").split())
        failure = doc[doc.index("FAILURE:"):doc.index("THE RETRY RULE")]
        assert "every stack and every part of the release" in failure
        assert "migration" in failure
        assert "`rollback`" in failure
        assert "did not restore everything" in failure
        assert "`infra-needs:`" in failure


def _bare_origin(caller, tmp_path) -> Path:
    """A bare repository holding the default branch, set as the checkout's
    `origin` — where the train reads the tag."""
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    _git(caller.root, "push", "-q", str(bare), "main", FIRST_TAG)
    _git(caller.root, "remote", "set-url", "origin", str(bare))
    return bare


class TestTheTagOnOrigin:
    """`verify_tag` reads the tag on `origin`: a tag the infra script cut and
    never pushed is no release."""

    def _refused(self, caller, desk, records, questions, card, lines):
        body = desk.on(card)[0]
        assert body.startswith("❌ infra-deploy-failed:")
        assert _field(body, "Production") == infra_deploy._APPLIED_UNTAGGED
        assert ("console-v1.1.0 is not on origin — the tag IS the deployment record, and "
                "the train reads it there") in _field(body, "What failed")
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at tag — try 1 of 2"
        assert records.calls == []
        assert questions.closed == []
        assert "Released as console-v1.1.0" not in desk.on(card)
        assert (card, "Done") not in desk.moves
        decision = infra_deploy.verify_tag(
            release_train.surface(SURFACE, caller.data["surfaces"][SURFACE]),
            repo_root=caller.root, sha=caller.c2, before=FIRST_TAG)
        assert decision.act == release_train.REFUSE
        assert decision.code == "tag-not-pushed"

    def test_a_tag_pushed_to_origin_releases_and_closes_the_deferral(
            self, caller, desk, records, questions, runs, monkeypatch, tmp_path):
        bare = _bare_origin(caller, tmp_path)
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("PUSH_TAG", "1")
        lines: list = []
        assert deploy(caller, lines=lines) == 0, lines
        assert _git(bare, "tag", "-l", "console-v*").split() == [FIRST_TAG, "console-v1.1.0"]
        assert desk.on(card)[-1] == "Released as console-v1.1.0"
        assert (card, "Done") in desk.moves
        assert records.names() == ["whats_new", "linear", "decision"]
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] released console-v1.1.0"

    def test_a_tag_left_only_in_the_checkout_is_refused_tag_not_pushed(
            self, caller, desk, records, questions, runs, tmp_path):
        bare = _bare_origin(caller, tmp_path)
        caller.plans(change_set(ADD))
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert caller.tags() == [FIRST_TAG, "console-v1.1.0"]
        assert _git(bare, "tag", "-l", "console-v*").split() == [FIRST_TAG]
        self._refused(caller, desk, records, questions, card, lines)

    def test_origin_holding_the_name_at_another_object_is_refused_the_same_way(
            self, caller, desk, records, questions, runs, tmp_path):
        bare = _bare_origin(caller, tmp_path)
        _git(bare, "-c", "user.name=t", "-c", "user.email=t@example.com",
             "tag", "-a", "console-v1.1.0", "-m", "another", caller.c0)
        caller.plans(change_set(ADD))
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert (_git(bare, "rev-parse", "refs/tags/console-v1.1.0")
                != _git(caller.root, "rev-parse", "refs/tags/console-v1.1.0"))
        self._refused(caller, desk, records, questions, card, lines)

    def test_an_origin_that_cannot_be_read_is_not_known_never_not_pushed(self, caller, tmp_path):
        """Unreadable is not absent: its own code, and the read is asked
        `ORIGIN_READS` times, paused between, before it says so."""
        _git(caller.root, "tag", "-a", "console-v1.1.0", "-m", "release", caller.c2)
        _git(caller.root, "remote", "set-url", "origin", str(tmp_path / "no-such-origin"))
        paused: list = []
        decision = infra_deploy.verify_tag(
            release_train.surface(SURFACE, caller.data["surfaces"][SURFACE]),
            repo_root=caller.root, sha=caller.c2, before=FIRST_TAG, sleep=paused.append)
        assert decision.act == release_train.REFUSE
        assert decision.code == infra_deploy.TAG_ORIGIN_UNREAD == "tag-origin-unread"
        assert decision.reason.startswith("whether console-v1.1.0 is on origin is not known")
        assert "is not on origin" not in decision.reason
        assert "no-such-origin" in decision.reason
        assert f"in {infra_deploy.ORIGIN_READS} tries" in decision.reason
        assert len(paused) == infra_deploy.ORIGIN_READS - 1
        assert infra_deploy.ORIGIN_READS > 1

    def test_a_read_that_fails_once_and_then_answers_releases(self, caller, tmp_path):
        """A brief hiccup reading origin is asked again, not refused."""
        bare = _bare_origin(caller, tmp_path)
        _git(caller.root, "tag", "-a", "console-v1.1.0", "-m", "release", caller.c2)
        _git(caller.root, "push", "-q", "origin", "refs/tags/console-v1.1.0")
        _git(caller.root, "remote", "set-url", "origin", str(tmp_path / "no-such-origin"))

        def mend(_seconds):
            _git(caller.root, "remote", "set-url", "origin", str(bare))

        decision = infra_deploy.verify_tag(
            release_train.surface(SURFACE, caller.data["surfaces"][SURFACE]),
            repo_root=caller.root, sha=caller.c2, before=FIRST_TAG, sleep=mend)
        assert decision.act == release_train.RELEASE, decision
        assert decision.tag == "console-v1.1.0"

    def test_an_unreadable_origin_and_a_missing_tag_render_differently(
            self, caller, desk, records, questions, runs, monkeypatch, tmp_path):
        """The comment for an origin that could not be read says the tag's
        whereabouts are not known; the one for a tag origin lacks says it is
        not there. Both name the operator now, each with its own words."""
        monkeypatch.setattr(infra_deploy, "ORIGIN_READ_PAUSES", (0.0, 0.0))
        _bare_origin(caller, tmp_path)
        caller.plans(change_set(ADD))
        missing_card = desk.deferral()
        assert deploy(caller, lines=[]) != 0
        missing = desk.on(missing_card)[0]

        _git(caller.root, "tag", "-d", "console-v1.1.0")
        lines: list = []
        passed = gate(caller, caller.c2, lines=lines)
        assert passed.ok, lines
        # origin goes unreadable after the gate read it, as an expiring
        # credential does late in the job.
        _git(caller.root, "remote", "set-url", "origin", str(tmp_path / "no-such-origin"))
        assert infra_deploy.deploy(repo=REPO, surface=SURFACE, sha=caller.c2,
                                   base=passed.base, repo_root=caller.root,
                                   data=caller.data, out=lines.append) != 0
        unread = [body for body in desk.on(missing_card)
                  if body.startswith("❌ infra-deploy-failed:")][-1]
        assert unread != missing

        assert _field(missing, "Production") == infra_deploy._APPLIED_UNTAGGED
        assert "is not on origin" in _field(missing, "What failed")
        who_missing = _field(missing, "Who acts next")
        assert who_missing.startswith("the operator, now: read the linked run")
        assert "no run records this release by itself" in who_missing
        assert "nobody" not in who_missing
        assert "whether the tag reached origin" not in who_missing

        assert _field(unread, "Production") == infra_deploy._TAG_NOT_KNOWN
        assert "not known" in _field(unread, "Production")
        assert "whether console-v1.1.0 is on origin is not known" in _field(
            unread, "What failed")
        assert "is not on origin" not in _field(unread, "What failed")
        who = _field(unread, "Who acts next")
        assert who.startswith("the operator, now: read the linked run")
        assert "no run records this release by itself" in who
        assert "whether the tag reached origin" in who
        assert who != who_missing
        assert decisions(lines)[-1].startswith(f"infra-deploy: [{SURFACE}] failed at tag")
        assert records.calls == []
        assert questions.closed == []

    @pytest.mark.parametrize("earlier", [[], [_bad(1, "2026-12-13T10:00:00Z")]])
    @pytest.mark.parametrize("refusal", ["no-tag", "tag-not-pushed"])
    def test_a_live_change_whose_tag_failed_names_the_operator_now_on_every_try(
            self, caller, desk, records, questions, runs, monkeypatch, tmp_path,
            refusal, earlier):
        """Every refusal at the tag comes after the apply succeeded: the
        change is live and a later try finds nothing to apply, so the comment
        names the operator now — never "nobody yet", never "nobody at this
        commit"."""
        runs.extend(earlier)
        _bare_origin(caller, tmp_path)
        if refusal == "no-tag":
            monkeypatch.setenv("NO_TAG", "1")
        caller.plans(change_set(ADD))
        card = desk.deferral()
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        body = desk.on(card)[0]
        assert f"· try {len(earlier) + 1} of 2" in body.splitlines()[0]
        assert _field(body, "Production") == infra_deploy._APPLIED_UNTAGGED
        who = _field(body, "Who acts next")
        assert who.startswith("the operator, now: read the linked run")
        assert "no run records this release by itself" in who
        assert "nobody" not in who
        assert "by hand" not in body.lower() and "redeploy" not in body.lower()
        assert pipeline_act.read_trailer(body)["next"] == "operator"
        assert records.calls == []

    def test_a_tag_refusal_on_the_question_card_offers_no_further_try(
            self, caller, desk, records, questions, runs, tmp_path):
        """His yes applied the change, so the comment on his card at try 2
        never offers one more try at this commit: that try finds nothing to
        apply and posts nothing. It says what his yes bought instead."""
        _bare_origin(caller, tmp_path)
        runs.extend([_ok(1, "2026-12-13T10:00:00Z"), _bad(2, "2026-12-13T11:00:00Z")])
        caller.plans(change_set(REMOVE))
        desk.deferral()
        questions.answer = ("deploy", False, "Green Light")
        assert deploy(caller, lines=[]) != 0
        body = desk.on("DRE-900")[0]
        assert "· try 2 of 2" in body.splitlines()[0]
        assert _field(body, "Production") == infra_deploy._APPLIED_UNTAGGED
        assert "still stands" not in body
        assert "reply deploy again" not in body.lower()
        assert "one more try" not in body
        assert "the change you approved is live" in body

    @pytest.mark.parametrize("production", ["_APPLIED_UNTAGGED", "_TAG_NOT_KNOWN"])
    def test_a_live_change_never_offers_the_ceo_another_try(self, production):
        line = getattr(infra_deploy, production)
        body = infra_deploy._failure_detail(
            surface=SURFACE, repo=REPO, sha="9536f39" * 6, n=infra_deploy.TRIES,
            what="the release tag", production=line, branch="main",
            run_url="https://example.invalid/run", for_question=True)
        assert "still stands" not in body
        assert "reply deploy again" not in body.lower()
        assert "the change you approved is live" in body
        assert _field(body, "Who acts next").startswith("the operator, now")

    def test_the_next_try_on_a_live_untagged_release_ends_green_and_records_nothing(
            self, caller, desk, records, questions, runs, tmp_path):
        """Why the operator is named: the next try's plan holds no change
        set, so it ends green on `nothing to apply` — no tag, no records, no
        comment, the deferral card still open."""
        _bare_origin(caller, tmp_path)
        caller.plans(change_set(ADD))
        card = desk.deferral()
        assert deploy(caller, lines=[]) != 0
        assert len(desk.on(card)) == 1
        _git(caller.root, "tag", "-d", "console-v1.1.0")  # a fresh checkout has no local tag
        caller.plans()
        lines: list = []
        assert deploy(caller, lines=lines) == 0, lines
        assert decisions(lines)[-1] == (f"infra-deploy: [{SURFACE}] nothing to apply — the "
                                        f"plan holds no change set at {caller.c2[:7]}")
        assert len(desk.on(card)) == 1
        assert records.calls == []
        assert questions.closed == []
        assert (card, "Done") not in desk.moves
        assert caller.tags() == [FIRST_TAG]

    def test_the_premortem_answers_q3_and_q5_for_the_read_on_origin(self):
        doc = " ".join((infra_deploy.__doc__ or "").split())
        premortem = doc[doc.index("VENDOR PREMORTEM"):doc.index("CLI:")]
        q3 = premortem[premortem.index("Q3:"):premortem.index("Q4:")]
        q5 = premortem[premortem.index("Q5:"):]
        assert "`git ls-remote`" in q3
        assert "`ORIGIN_READS`" in q3
        assert "`tag-origin-unread`" in q3
        assert "nothing to apply" in q5
        assert "No run recovers that release's record by itself" in q5
        assert "every refusal at the tag names the operator, now" in q5
        assert "`whats_new_release.py publish`" in q5

    def test_the_three_older_refusals_come_first(self, caller, tmp_path):
        """A lightweight tag is still `tag-not-annotated`, not `tag-not-pushed`."""
        _git(caller.root, "tag", "console-v1.1.0", caller.c2)
        _git(caller.root, "remote", "set-url", "origin", str(tmp_path / "no-such-origin"))
        decision = infra_deploy.verify_tag(
            release_train.surface(SURFACE, caller.data["surfaces"][SURFACE]),
            repo_root=caller.root, sha=caller.c2, before=FIRST_TAG)
        assert decision.code == "tag-not-annotated"


EXPORT_SPLIT = ("infra-apply-failed: change-set BackendStack — imports X, which this release "
                "adds in NetworkStack and which does not exist until that stack's change "
                "executes; ship the export and its import in two releases")
DNS_BOUND = ("infra-apply-failed: change-set BureauConsoleDns — this release changes more "
             "stacks than the deploy job's hour can apply and restore")


class TestARefusedPlan:
    """A plan mode that refuses reaches the comment in the script's own words,
    and a refusal retrying cannot clear names who acts next on every try."""

    EARLIER = [[], [_bad(1, "2026-12-13T10:00:00Z")]]

    def _plan_refuses(self, caller, desk, runs, monkeypatch, says, earlier):
        runs.extend(earlier)
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("PLAN_SAYS", "\n".join(says))
        lines: list = []
        assert deploy(caller, lines=lines) != 0
        assert [c[0] for c in caller.calls()] == ["--plan"]
        n = len(earlier) + 1
        assert decisions(lines)[-1] == f"infra-deploy: [{SURFACE}] failed at plan — try {n} of 2"
        on = desk.on(card)
        assert len(on) == 1
        assert f"· try {n} of 2" in on[0].splitlines()[0]
        return on[0], n

    def test_the_marker_is_named(self):
        assert infra_deploy.NEEDS == "infra-needs:"

    @pytest.mark.parametrize("earlier", EARLIER)
    def test_a_code_change_refusal_names_the_operator_to_file_it_on_every_try(
            self, caller, desk, records, questions, runs, monkeypatch, earlier):
        body, _ = self._plan_refuses(caller, desk, runs, monkeypatch, [
            "synthesizing the app", EXPORT_SPLIT,
            "infra-needs: code-change — add X in one release and its import in the next"],
            earlier)
        assert _field(body, "What failed") == f"planning the change — `{EXPORT_SPLIT}`"
        assert _field(body, "Production") == NOTHING_APPLIED
        who = _field(body, "Who acts next")
        assert who.startswith("the operator, to file this code change as a card: add X in one "
                              "release and its import in the next")
        assert "cannot deploy at this commit or at any later commit that carries the same change" in who
        assert not who.startswith("nobody")
        assert records.calls == [] and questions.asked == []

    @pytest.mark.parametrize("earlier", EARLIER)
    def test_an_operator_refusal_quotes_what_the_operator_does_on_every_try(
            self, caller, desk, records, questions, runs, monkeypatch, earlier):
        body, _ = self._plan_refuses(caller, desk, runs, monkeypatch, [
            DNS_BOUND, "infra-needs: operator — deploy this release with make deploy-console"],
            earlier)
        assert _field(body, "What failed") == f"planning the change — `{DNS_BOUND}`"
        assert _field(body, "Production") == NOTHING_APPLIED
        who = _field(body, "Who acts next")
        assert who.startswith("the operator: deploy this release with make deploy-console")
        assert "every later commit that carries the same change fails here the same way" in who

    @pytest.mark.parametrize("earlier", EARLIER)
    @pytest.mark.parametrize("needs", [[], ["infra-needs: someone — wait for a while"]])
    def test_no_marker_or_a_misspelled_one_reads_as_today(
            self, caller, desk, records, questions, runs, monkeypatch, earlier, needs):
        body, n = self._plan_refuses(caller, desk, runs, monkeypatch,
                                     [EXPORT_SPLIT, *needs], earlier)
        assert _field(body, "What failed") == f"planning the change — `{EXPORT_SPLIT}`"
        assert _field(body, "Who acts next") == infra_deploy._who_next(
            n=n, production=infra_deploy._NOTHING_APPLIED, branch="main")
        assert _field(body, "Who acts next").startswith("nobody")

    def test_neither_line_says_the_plan_mode_exited_with_no_failure_line(
            self, caller, desk, records, questions, runs, monkeypatch):
        body, _ = self._plan_refuses(caller, desk, runs, monkeypatch,
                                     ["something went wrong"], [])
        assert _field(body, "What failed") == (
            "planning the change — the infra script's plan mode exited 1 with no "
            "`infra-apply-failed:` line")
        assert _field(body, "Production") == NOTHING_APPLIED

    def test_the_needs_marker_on_an_apply_failure_changes_nothing(
            self, caller, desk, records, questions, runs, monkeypatch):
        """The marker is plan mode's; an apply failure reads as before."""
        caller.plans(change_set(ADD))
        card = desk.deferral()
        monkeypatch.setenv("APPLY_SAYS", "infra-apply-failed: smoke — red\n"
                                         "infra-needs: operator — deploy by yourself")
        assert deploy(caller) != 0
        assert _field(desk.on(card)[0], "Who acts next").startswith("nobody yet")


def _job_steps():
    return _deploy_job(_workflow())["steps"]


def _named(steps, name):
    found = [i for i, s in enumerate(steps) if s.get("name") == name]
    assert len(found) == 1, name
    return found[0]


def _train_step(name):
    doc = yaml.safe_load(TRAIN.read_text(encoding="utf-8"))
    found = [s for job in doc["jobs"].values() for s in job.get("steps") or []
             if s.get("name") == name]
    assert len(found) == 1, name
    return found[0]


class TestTheSurfaceNode:
    """The deploy job puts the surface's Node on the runner as the train's
    release job does, and installs nothing."""

    def test_the_two_steps_sit_after_the_gate_and_before_the_role(self):
        steps = _job_steps()
        gate_at = _named(steps, "Pass the train's gates")
        read_at = _named(steps, "Read the surface's node")
        setup_at = _named(steps, "Set up the surface's node")
        role_at = _named(steps, "Assume the caller's infrastructure deploy role")
        assert gate_at < read_at < setup_at < role_at
        assert setup_at == read_at + 1

    def test_both_are_continue_on_error(self):
        steps = _job_steps()
        for name in ("Read the surface's node", "Set up the surface's node"):
            assert steps[_named(steps, name)]["continue-on-error"] is True, name

    def test_the_setup_is_the_train_s(self):
        steps = _job_steps()
        setup = steps[_named(steps, "Set up the surface's node")]
        assert setup["uses"] == "./.bureau-pipeline/.github/actions/setup-node-cached"
        assert setup["with"]["install"] == "false"
        assert setup["if"] == ("steps.node_decl.outputs.node_dir != '' && "
                               "steps.node_decl.outputs.setup == 'true'")
        assert setup["with"]["working-directory"] == "${{ steps.node_decl.outputs.node_dir }}"
        assert setup["with"]["node-version"] == "${{ steps.node_decl.outputs.node-version }}"
        assert setup["with"]["node-version-file"] == (
            "${{ steps.node_decl.outputs.node-version-file }}")
        train = _train_step("Set up the surface's node")
        assert setup["uses"] == train["uses"] and setup["with"] == train["with"]
        assert setup["if"] == train["if"]

    def test_no_node_version_in_the_job_is_a_literal_number(self):
        for step in _job_steps():
            for key, value in (step.get("with") or {}).items():
                if "node" in key:
                    assert str(value).startswith("${{"), (step.get("name"), key)
        text = WORKFLOW.read_text(encoding="utf-8")
        assert not re.search(r"node-version[-a-z]*:\s*['\"]?v?\d", text)

    def test_the_read_names_the_surface_only_through_env_and_runs_the_train_s_read(self):
        steps = _job_steps()
        read = steps[_named(steps, "Read the surface's node")]
        assert read["id"] == "node_decl"
        assert read["env"]["SURFACE"] == "${{ inputs.surface }}"
        run = read["run"]
        assert "${{" not in run and "inputs.surface" not in run
        assert 'release_train.py \\\n  --repo "$GITHUB_REPOSITORY" node-dir --surface "$SURFACE"' \
            in run
        assert 'consumer_node.py "$NODE_DIR"' in run
        train = _train_step("Read the surface's node")
        assert read["env"]["NODE_ACTION"] == train["env"]["NODE_ACTION"]

        def commands(text):
            return [line for line in text.splitlines() if not line.strip().startswith("echo ")]

        assert commands(run) == commands(train["run"])


def _section(n: int) -> str:
    text = STANDARD.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^## ", text)
    found = [p for p in parts if p.startswith(f"{n}. ")]
    assert len(found) == 1, n
    return " ".join(found[0].split())


class TestTheStandardOwesMore:
    """Sections 2, 5 and 6 say what the infra script owns: its installs, the
    rest of the release, the rollback, the tag on origin and `infra-needs:`."""

    def test_section_6_states_the_node_bullet(self):
        six = _section(6)
        assert re.search(r"sets up the surface's Node from its `node_dir` in release\.json, "
                         r"as the train's release job does, and installs nothing", six), six

    def test_section_2_states_the_installs_and_the_rest_of_the_release(self):
        two = _section(2)
        assert "runs on a clean checkout" in two
        assert "dependencies of every directory it synthesizes or builds" in two
        assert "private registry" in two and "section 3" in two
        assert re.search(r"before it cuts the tag, apply mode ships everything else the "
                         r"surface's own release script ships", two, re.I), two
        assert "by calling that same code" in two
        assert "the whole release at `RELEASE_SHA` is live" in two

    def test_the_failure_line_s_step_list_names_release(self):
        two = _section(2)
        assert ("`<step>` is `migrations`, `change-set <stack>`, `release`, `smoke`, `tag` "
                "or `rollback`") in two

    def test_section_2_says_what_the_rollback_restores(self):
        text = STANDARD.read_text(encoding="utf-8")
        assert text.count("### What the rollback restores") == 1
        two = _section(2)
        sub = two[two.index("### What the rollback restores"):]
        assert "`<dir>.previous/`" in sub
        assert "get-template --template-stage Original" in sub and "describe-stacks" in sub
        assert "never inside it" in sub
        assert "reverse of the order it changed things" in sub
        assert ("`python3 .bureau-pipeline/scripts/infra_stop_rule.py classify "
                "<dir>.rollback/<stack>`") in sub
        assert "is not executed" in sub
        assert "never deleted by a rollback" in sub
        assert "No migration is undone" in sub
        assert "`infra-apply-failed: rollback — <step> failed; left applied: <what>`" in sub
        assert "rolls back on any failure" not in two

    def test_section_2_lets_the_migrations_own_stack_execute_first(self):
        two = _section(2)
        assert re.search(r"executes that one change set first, runs the migrations, and "
                         r"executes the rest", two), two
        assert "A failure in it is `change-set <stack>`" in two

    def test_section_2_names_the_operator_now_for_every_refusal_at_the_tag(self):
        two = _section(2)
        assert "asked `ORIGIN_READS` times" in two
        assert "asked three times" not in two
        sentence = two[two.index("Every refusal at the tag"):]
        sentence = sentence[:sentence.index("by itself.") + len("by itself.")]
        for code in ("`no-tag`", "`tag-not-annotated`", "`tag-elsewhere`",
                     "`tag-not-pushed`", "`tag-origin-unread`"):
            assert code in sentence, code
        assert "names the operator now, on every try" in sentence
        assert "a later try finds nothing to apply" in sentence

    def test_section_2_says_the_tag_s_version_and_its_push(self):
        two = _section(2)
        assert ("picks the tag's version with the same code the surface's own release "
                "script picks it with") in two
        assert "pushes the tag to `origin` before it exits 0" in two

    def test_section_2_states_the_needs_line_and_section_6_its_exception(self):
        two = _section(2)
        assert "`infra-needs: code-change — <the change to make>`" in two
        assert "`infra-needs: operator — <what the operator does>`" in two
        assert "retrying at a later commit cannot clear" in two
        six = _section(6).replace("`", "")
        assert ("No comment tells anyone to deploy by hand, except when the infra script's "
                "own infra-needs: operator line names a hand step: plan mode then applied "
                "nothing, and the comment passes on the script's words.") in six
        assert "DRE-10489" in six

    def test_section_5_reads_the_stub_s_ref_from_the_channel_file(self):
        five = _section(5)
        assert ("A repository whose other stubs ride a ref other than `stable` writes that "
                "ref in both `uses:` and `pipeline_ref`. The ref a repository rides is its "
                "`expected_ref` in agent-bureau's `config/pipeline-channel.json`, never a ref "
                "this page names.") in five, five
        assert "agent-bureau rides" not in five
        assert "`@main`" not in five

    def test_section_6_names_the_console_s_three_operator_lines(self):
        six = _section(6)
        assert ("The section names agent-bureau's three such lines today, all printed by the "
                "console's plan mode (DRE-10489): a release that changes the console's network "
                "or database (`NetworkStack` or `BureauConsoleData`), which goes out alone in "
                "a window chosen for it (DRE-7474); a release that changes more stacks than "
                "one deploy can apply and restore within the hour; and a release the train's "
                "CloudFormation read says changes a stack while CloudFormation makes no change "
                "set for it.") in six, six
        assert "The one such line today" not in six

    def test_no_page_says_agent_bureau_rides_main(self):
        # DRE-10502's premise: agent-bureau's `expected_ref` is `stable`. A page
        # that still puts it on `@main`, or calls it the canary, would teach a
        # stub writer the wrong ref. The check is a shape, not a list of
        # spellings: no sentence that names agent-bureau as a repo (not as the
        # owner of `agent-bureau's config/pipeline-channel.json`) may also say
        # `@main` or canary, in any case, across line breaks and `#` comments.
        root = Path(__file__).resolve().parent.parent
        pages = ["docs/self-hosting.md", "docs/parts-check-stub.md", "README.md",
                 ".github/actions/setup-node-cached/action.yml",
                 ".github/actions/setup-python-cached/action.yml",
                 ".github/actions/tdd-commit-check/action.yml"]
        pages += sorted(str(p.relative_to(root)) for p in (root / "standards").glob("*.md"))
        assert "standards/architecture.md" in pages and "standards/README.md" in pages
        found = []
        for page in pages:
            flat = " ".join((root / page).read_text().replace("#", " ").split())
            for sentence in _sentences_naming_agent_bureau_on_main(flat):
                found.append((page, sentence[:160]))
        assert not found, found
        doc = " ".join((root / "docs/self-hosting.md").read_text().split())
        assert "**bureau-pipeline itself rides `@main`**" in doc
        assert "`expected_ref` in agent-bureau's `config/pipeline-channel.json`" in doc

    def test_the_rides_main_guard_catches_every_wording_found_so_far(self):
        # Each wording below shipped on a page here, and a list of exact
        # phrases missed four of them (DRE-10502 review round 2). The guard
        # must catch each one, and must not catch the corrected sentence.
        stale = [
            "# .github/workflows/ci.yml — CANARY REPOS ONLY (agent-bureau, bureau-pipeline)",
            "**Canary**: **agent-bureau is the designated canary and stays on `@main`** "
            "(no `pipeline_ref`), so every merge here soaks.",
            "only `agent-bureau` and `bureau-pipeline` ride\n  `@main`, as the canary.",
            "- **agent-bureau and bureau-pipeline itself ride `@main`** — the canary channel.",
            "Only bureau-pipeline rides @main, as does agent-bureau.",
        ]
        for text in stale:
            flat = " ".join(text.replace("#", " ").split())
            assert list(_sentences_naming_agent_bureau_on_main(flat)), text
        fixed = ("never this repo's live `main` — bureau-pipeline itself rides `@main` as the "
                 "canary channel, and every other repo rides the `expected_ref` agent-bureau's "
                 "`config/pipeline-channel.json` gives it.")
        assert not list(_sentences_naming_agent_bureau_on_main(fixed))


def _sentences_naming_agent_bureau_on_main(flat):
    """The sentences of `flat` that name agent-bureau as a repo and also say
    `@main` or canary. A clause break (`.`, `;`, `?`, `!`, or a spaced dash)
    ends a sentence, so one sentence about bureau-pipeline's canary and the
    next about agent-bureau's channel file do not join."""
    repo = re.compile(r"agent-bureau(?![\'’]s|/|-)", re.I)
    claim = re.compile(r"@main|canary", re.I)
    for sentence in re.split(r"(?<=[.;!?])\s+|\s[—–]\s", flat):
        if repo.search(sentence.replace("`", "")) and claim.search(sentence):
            yield sentence
