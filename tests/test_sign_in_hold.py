"""RED-first tests: the sweep promotes no build in a repo whose Claude sign-in
is refused, and resumes by itself once it works (DRE-9341).

THE HOLE. On 2026-11-30 the Claude token held by one account's repos expired
at about 6:30 AM PT, and every build in those repos kept being dispatched into
a 401 until the sign-in was reconnected at 4:50 PM. Nothing on the dispatch
path asked whether a repo's sign-in still worked before it started a build.

WHAT IS UNDER TEST, and every one of these fails before the fix:

  * `sign_in_health.probe(env)` answers `refused` only on HTTP 401 or 403,
    `healthy` on 429 (a subscription token's answer on the raw Messages API at
    any load), 2xx, 400 and 5xx, and `unknown` on a 404 (the probe's model is
    gone — said once on stderr), any other status, a network error, a timeout
    or no token. `unknown` never holds anything;
  * the probe signs in with `CLAUDE_CODE_OAUTH_TOKEN` alone, never through
    `model_fallback.auth_headers()`, which prefers an API key no build uses;
  * `PROBE_MODEL` is a catalog model, so a catalog that drops it fails here;
  * `promote_ready` asks the probe at most once per pass, lazily, only when a
    FLEET card is about to go to In Progress — and on `refused` moves no FLEET
    card while still carrying every hand-built card to Hand-work;
  * the Sweep step, and only it, is handed the OAuth token.

Run: cd bureau-pipeline && python3 -m pytest tests/test_sign_in_hold.py -v
"""
from __future__ import annotations

import io
import json
import os
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import model_fallback  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402
import sign_in_health  # noqa: E402

SLUG = "bureau-pipeline"
TOKEN = "sk-ant-oat01-the-oauth-token"
API_KEY = "sk-ant-api03-a-key-no-build-uses"
OAUTH_ENV = {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}


# --------------------------------------------------------------------------
# The HTTP stub: one recorded request, one canned answer
# --------------------------------------------------------------------------
class _Response:
    def __init__(self, status: int):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b"{}"


class _Wire:
    """`urllib.request.urlopen` stood in for: it records every request it is
    handed and answers with `status` — a 2xx as a response, anything else as
    the `HTTPError` urllib raises — or raises `exc`."""

    def __init__(self, status: int | None = None, exc: BaseException | None = None):
        self.status = status
        self.exc = exc
        self.requests: list = []

    def __call__(self, req, timeout=None):
        self.requests.append((req, timeout))
        if self.exc is not None:
            raise self.exc
        if 200 <= self.status < 300:
            return _Response(self.status)
        raise urllib.error.HTTPError(
            req.full_url, self.status, "stubbed", {}, io.BytesIO(b"{}"))


def _probe(env, wire: _Wire) -> str:
    with patch.object(sign_in_health.urllib.request, "urlopen", wire):
        return sign_in_health.probe(env)


class TestTheAnswersByStatus:
    @pytest.mark.parametrize("status", [401, 403])
    def test_only_a_401_or_a_403_is_refused(self, status):
        assert _probe(OAUTH_ENV, _Wire(status)) == "refused"

    @pytest.mark.parametrize("status", [429, 200, 400, 529, 500])
    def test_a_rate_limit_a_success_a_bad_request_and_an_overload_are_healthy(self, status):
        """429 is what a subscription OAuth token answers on the raw Messages
        API at any load (DRE-3074) — it signed in, so it is healthy."""
        assert _probe(OAUTH_ENV, _Wire(status)) == "healthy"

    def test_a_404_is_unknown_and_names_the_probe_model_on_stderr(self, capsys):
        assert _probe(OAUTH_ENV, _Wire(404)) == "unknown"
        err = capsys.readouterr().err.strip().splitlines()
        assert len(err) == 1, err
        assert "claude-haiku-4-5-20251001" in err[0]
        assert "404" in err[0]

    @pytest.mark.parametrize("status", [302, 402, 418])
    def test_any_other_status_is_unknown(self, status):
        assert _probe(OAUTH_ENV, _Wire(status)) == "unknown"

    def test_a_network_error_is_unknown(self):
        wire = _Wire(exc=urllib.error.URLError("name or service not known"))
        assert _probe(OAUTH_ENV, wire) == "unknown"

    def test_a_timeout_is_unknown(self):
        assert _probe(OAUTH_ENV, _Wire(exc=TimeoutError("timed out"))) == "unknown"

    @pytest.mark.parametrize("env", [{}, {"CLAUDE_CODE_OAUTH_TOKEN": ""},
                                     {"CLAUDE_CODE_OAUTH_TOKEN": "   "},
                                     {"ANTHROPIC_API_KEY": API_KEY}])
    def test_no_oauth_token_is_unknown_and_sends_nothing(self, env):
        """A repo that builds on the API key hands the probe an empty token —
        and a key alone is not what a build signs in with."""
        wire = _Wire(401)
        assert _probe(env, wire) == "unknown"
        assert wire.requests == []

    def test_check_carries_the_status_the_answer_was_read_from(self):
        with patch.object(sign_in_health.urllib.request, "urlopen", _Wire(403)):
            assert sign_in_health.check(OAUTH_ENV) == ("refused", 403)
        with patch.object(sign_in_health.urllib.request, "urlopen", _Wire(429)):
            assert sign_in_health.check(OAUTH_ENV) == ("healthy", 429)
        with patch.object(sign_in_health.urllib.request, "urlopen",
                          _Wire(exc=TimeoutError())):
            assert sign_in_health.check(OAUTH_ENV) == ("unknown", None)


class TestTheRequest:
    def _sent(self, env):
        wire = _Wire(200)
        with patch.object(model_fallback, "auth_headers",
                          side_effect=AssertionError("auth_headers was called")):
            _probe(env, wire)
        assert len(wire.requests) == 1
        return wire.requests[0]

    def test_one_minimal_post_to_the_messages_api(self):
        req, timeout = self._sent(OAUTH_ENV)
        assert req.get_method() == "POST"
        assert req.full_url == "https://api.anthropic.com/v1/messages"
        body = json.loads(req.data)
        assert body["model"] == "claude-haiku-4-5-20251001"
        assert body["max_tokens"] == 1
        assert timeout is not None

    def test_the_oauth_token_signs_in_even_beside_an_api_key(self):
        req, _ = self._sent({"ANTHROPIC_API_KEY": API_KEY,
                             "CLAUDE_CODE_OAUTH_TOKEN": TOKEN})
        headers = {k.lower(): v for k, v in req.header_items()}
        assert headers["authorization"] == f"Bearer {TOKEN}"
        assert headers["anthropic-beta"] == "oauth-2025-04-20" == model_fallback.OAUTH_BETA
        assert headers["anthropic-version"] == model_fallback.ANTHROPIC_VERSION
        assert "x-api-key" not in headers
        assert API_KEY not in json.dumps(headers)

    def test_the_constants_are_imported_never_copied(self):
        source = (ROOT / "scripts" / "sign_in_health.py").read_text(encoding="utf-8")
        assert model_fallback.OAUTH_BETA not in source
        assert model_fallback.ANTHROPIC_VERSION not in source


class TestTheProbeModel:
    def test_the_probe_model_is_the_named_haiku(self):
        assert sign_in_health.PROBE_MODEL == "claude-haiku-4-5-20251001"

    def test_the_probe_model_is_in_the_catalog(self):
        doc = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
        in_catalog = {m["id"] for m in doc["models"] if m.get("in_catalog") is True}
        assert sign_in_health.PROBE_MODEL in in_catalog


class TestTheLines:
    def test_the_held_line(self):
        assert sign_in_health.held_line(SLUG, 401) == (
            "sign-in-hold: bureau-pipeline — Claude sign-in refused (HTTP 401) "
            "— no build promoted this pass")

    @pytest.mark.parametrize("answer", ["healthy", "unknown"])
    def test_the_none_line(self, answer):
        assert sign_in_health.none_line(SLUG, answer) == (
            f"sign-in-hold: bureau-pipeline — none ({answer})")

    def test_the_not_probed_line(self):
        assert sign_in_health.not_probed_line(SLUG) == (
            "sign-in-hold: bureau-pipeline — none (not probed: no build to promote)")

    def test_the_tag(self):
        assert sign_in_health.TAG == "sign-in-hold:"


# --------------------------------------------------------------------------
# promote_ready over a board — the shape of tests/test_operator_card_promotion.py
# --------------------------------------------------------------------------
GREEN_LIGHT = "2026-08-01T00:00:00.000Z"
CREATED = "2026-07-01T00:00:00.000Z"
EPIC = "DRE-9300"

FLEET = routing_verdict.verdict_comment("FLEET", "the acceptance criteria are unit-testable")
WORKBENCH = routing_verdict.verdict_comment("WORKBENCH", "it drives a live auth flow")
OPERATOR = routing_verdict.verdict_comment("OPERATOR", "it is a deploy, not a diff")


def _card(identifier, verdict, *, title="Build the thing",
          labels=("repo:bureau-pipeline", "agent:engineer")):
    return {
        "id": f"uuid-{identifier}",
        "identifier": identifier,
        "title": title,
        "description": "Build it.",
        "createdAt": CREATED,
        "parent": {"identifier": EPIC, "state": {"name": "In Progress"}},
        "labels": {"nodes": [{"name": n} for n in labels]},
        "comments": {"nodes": [{"body": verdict}]},
        "inverseRelations": {"nodes": []},
    }


def _fleet(identifier):
    return _card(identifier, FLEET)


def _operator():
    return _card("DRE-9351", OPERATOR, title="Rotate the relay secret",
                 labels=("repo:bureau-pipeline", "agent:ops"))


def _workbench():
    return _card("DRE-9352", WORKBENCH, title="Drive the live sign-in flow")


def _proof():
    return _card("DRE-9353", OPERATOR, title="PROOF: the hold held on the live board",
                 labels=("repo:bureau-pipeline", "agent:ops"))


class _Probe:
    """`sign_in_health.check` stood in for, counting its calls. `answer` None
    means a probe that must never be asked: calling it fails the test."""

    def __init__(self, answer: str | None, status: int | None = None):
        self.answer = answer
        self.status = status
        self.calls = 0

    def __call__(self, env):
        self.calls += 1
        if self.answer is None:
            raise AssertionError("the sign-in probe was called on a pass with no build")
        return self.answer, self.status


class _Board:
    def __init__(self, *cards):
        self.cards = list(cards)
        self.posted: list[tuple[str, str]] = []
        self.labelled: list[tuple[str, str]] = []
        self.moves: list[tuple[str, str]] = []

    def promote(self, probe: _Probe, *, active_count=0, max_wip=12) -> int:
        def advance(ident, to_state, from_states):
            self.moves.append((ident, to_state))

        with patch.object(reconcile, "REPO_SLUG", SLUG), patch.object(
            reconcile, "MAX_WIP", max_wip
        ), patch.object(
            reconcile, "backlog_children", return_value=self.cards
        ), patch.object(
            reconcile, "epic_blockers_unmet", return_value=False
        ), patch.object(
            reconcile.mid_epic, "last_green_light", return_value=GREEN_LIGHT
        ), patch.object(
            reconcile, "epic_thread", return_value=[]
        ), patch.object(
            reconcile.plan_critic, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile.epic_cap, "promotion_refusal", return_value=None
        ), patch.object(
            reconcile, "card_state", return_value="Done"
        ), patch.object(
            reconcile.linear_ops, "cmd_advance", side_effect=advance
        ), patch.object(
            reconcile.linear_ops, "add_label",
            side_effect=lambda i, l: self.labelled.append((i, l)),
        ), patch.object(
            reconcile.linear_ops, "cmd_comment",
            side_effect=lambda i, b: self.posted.append((i, b)),
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda i, needle, **kw: sum(
                1 for pi, pb in self.posted if pi == i and needle in pb),
        ), patch.object(
            reconcile.linear_ops, "first_comment_at", return_value=None
        ), patch.object(
            reconcile.sign_in_health, "check", side_effect=probe
        ):
            return reconcile.promote_ready(active_count=active_count)

    def moved(self, identifier):
        return [to for i, to in self.moves if i == identifier]

    def labels_on(self, identifier):
        return [l for i, l in self.labelled if i == identifier]


def _sign_in_lines(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith("sign-in-hold:")]


@pytest.fixture(autouse=True)
def _clear_write_failures():
    reconcile._write_failures.clear()
    yield
    reconcile._write_failures.clear()


class TestARefusedPassHoldsEveryBuild:
    def test_no_fleet_card_moves_and_the_probe_is_asked_once(self, capsys):
        board = _Board(_fleet("DRE-9341"), _fleet("DRE-9342"))
        probe = _Probe("refused", 401)
        assert board.promote(probe) == 0
        assert board.moves == []
        assert probe.calls == 1
        out = capsys.readouterr().out
        assert _sign_in_lines(out) == [
            "sign-in-hold: bureau-pipeline — Claude sign-in refused (HTTP 401) "
            "— no build promoted this pass"]
        # And each held card is named in the log, as every exit is (DRE-2918).
        for ident in ("DRE-9341", "DRE-9342"):
            assert any(line.startswith(f"promotion: {ident} is held")
                       and "sign-in is refused" in line for line in out.splitlines())

    def test_a_held_fleet_card_is_left_untouched(self):
        board = _Board(_fleet("DRE-9341"))
        board.promote(_Probe("refused", 403))
        assert board.moves == []
        assert board.labelled == []
        assert [b for i, b in board.posted if i == "DRE-9341"] == []

    def test_every_hand_built_card_still_goes_to_hand_work(self):
        board = _Board(_fleet("DRE-9341"), _operator(), _workbench(), _proof(),
                       _fleet("DRE-9342"))
        probe = _Probe("refused", 401)
        assert board.promote(probe) == 3
        hand_work = routing_verdict.destination("OPERATOR")
        assert board.moved("DRE-9351") == [hand_work]
        assert board.moved("DRE-9352") == [hand_work]
        assert board.moved("DRE-9353") == [hand_work]
        assert board.moved("DRE-9341") == board.moved("DRE-9342") == []
        assert "In Progress" not in [to for _, to in board.moves]
        # Their marks, exactly as without a hold.
        assert set(board.labels_on("DRE-9351")) == set(
            routing_verdict.card_marks("OPERATOR", "Rotate the relay secret"))
        assert board.labels_on("DRE-9352") == []
        assert board.labels_on("DRE-9353") == list(
            routing_verdict.card_marks("OPERATOR", "PROOF: the hold held on the live board"))
        assert probe.calls == 1

    def test_the_next_pass_with_a_working_sign_in_promotes_them(self, capsys):
        board = _Board(_fleet("DRE-9341"), _fleet("DRE-9342"))
        board.promote(_Probe("refused", 401))
        assert board.moves == []
        capsys.readouterr()
        assert board.promote(_Probe("healthy", 429)) == 2
        assert board.moved("DRE-9341") == board.moved("DRE-9342") == ["In Progress"]


class TestAWorkingOrUnknownSignInHoldsNothing:
    @pytest.mark.parametrize("answer,status", [("healthy", 429), ("unknown", None),
                                               ("unknown", 404)])
    def test_every_card_promotes_as_today(self, answer, status, capsys):
        board = _Board(_fleet("DRE-9341"), _operator(), _workbench(), _proof(),
                       _fleet("DRE-9342"))
        probe = _Probe(answer, status)
        assert board.promote(probe) == 5
        assert board.moved("DRE-9341") == board.moved("DRE-9342") == ["In Progress"]
        hand_work = routing_verdict.destination("OPERATOR")
        for ident in ("DRE-9351", "DRE-9352", "DRE-9353"):
            assert board.moved(ident) == [hand_work]
        assert probe.calls == 1
        assert _sign_in_lines(capsys.readouterr().out) == [
            f"sign-in-hold: bureau-pipeline — none ({answer})"]


class TestAPassWithNoBuildNeverProbes:
    NOT_PROBED = ("sign-in-hold: bureau-pipeline — none "
                  "(not probed: no build to promote)")

    def test_an_empty_queue(self, capsys):
        _Board().promote(_Probe(None))
        assert _sign_in_lines(capsys.readouterr().out) == [self.NOT_PROBED]

    def test_another_repos_fleet_card_is_no_build_of_this_repo(self, capsys):
        other = _card("DRE-9360", FLEET, labels=("repo:atlas", "agent:engineer"))
        board = _Board(other)
        board.promote(_Probe(None))
        assert board.moves == []
        assert _sign_in_lines(capsys.readouterr().out) == [self.NOT_PROBED]

    def test_a_full_wip_cap(self, capsys):
        board = _Board(_fleet("DRE-9341"), _fleet("DRE-9342"))
        board.promote(_Probe(None), active_count=2, max_wip=2)
        assert board.moves == []
        assert _sign_in_lines(capsys.readouterr().out) == [self.NOT_PROBED]

    def test_only_an_operator_and_a_proof_card(self, capsys):
        board = _Board(_operator(), _proof())
        assert board.promote(_Probe(None)) == 2
        hand_work = routing_verdict.destination("OPERATOR")
        assert board.moved("DRE-9351") == board.moved("DRE-9353") == [hand_work]
        assert _sign_in_lines(capsys.readouterr().out) == [self.NOT_PROBED]

    def test_the_probe_reads_the_process_environment(self):
        board = _Board(_fleet("DRE-9341"))
        seen = []
        probe = _Probe("healthy", 200)

        def spy(env):
            seen.append(dict(env))  # read while the patched env stands
            return probe(env)

        with patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}):
            board.promote(spy)
        assert seen and seen[0].get("CLAUDE_CODE_OAUTH_TOKEN") == TOKEN


# --------------------------------------------------------------------------
# The Sweep step, and only it, is handed the OAuth token
# --------------------------------------------------------------------------
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"
EXPRESSION = ("${{ vars.CLAUDE_AUTH_MODE == 'subscription' && "
              "secrets.CLAUDE_CODE_OAUTH_TOKEN || '' }}")


def _steps():
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    for job_name, job in (doc.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            yield job_name, job, step


class TestTheWorkflow:
    def test_the_sweep_step_carries_the_token_expression(self):
        sweep = [s for _, _, s in _steps() if s.get("name") == "Sweep"]
        assert len(sweep) == 1
        assert sweep[0]["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == EXPRESSION

    def test_no_other_step_or_job_is_handed_it(self):
        doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        assert "CLAUDE_CODE_OAUTH_TOKEN" not in (doc.get("env") or {})
        holders = []
        for job_name, job, step in _steps():
            assert "CLAUDE_CODE_OAUTH_TOKEN" not in (job.get("env") or {}), job_name
            if "CLAUDE_CODE_OAUTH_TOKEN" in (step.get("env") or {}):
                holders.append(step.get("name"))
        assert holders == ["Sweep"]
        # And the secret is named in the file only where it is declared and
        # where the Sweep step reads it.
        text = WORKFLOW.read_text(encoding="utf-8")
        assert text.count("secrets.CLAUDE_CODE_OAUTH_TOKEN") == 1


class TestTheProofReachRow:
    def test_the_row_is_declared_after_plan_restart(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text(encoding="utf-8"))
        tags = [e["tag"] for e in doc["log_lines"]]
        assert "sign-in-hold:" in tags
        assert tags.index("sign-in-hold:") == tags.index("plan-restart:") + 1
        row = doc["log_lines"][tags.index("sign-in-hold:")]
        assert row["printed_by"] == "scripts/sign_in_health.py"
        assert row["constant"] == "TAG"
        assert "every full reconcile pass" in row["when"]
