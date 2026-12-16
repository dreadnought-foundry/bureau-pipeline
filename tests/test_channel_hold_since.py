"""`channel_hold.py since` — how long the oldest unpromoted change has waited,
read through GitHub's API (DRE-10930).

Promote Channel goes red when `stable` has stood more than a day behind
`main` with no proven commit. Its job checks out bureau-pipeline at depth 1
with no tags, so `stable` is not a ref there and no git command can read the
hold. The reading is `read_hold`'s, the one Channel Watch already takes: the
`stable` tag and `main`'s head through `git/ref`, the compare `stable...main`
paged, and `main`'s first parents walked in the answer. `since` prints it as
one line:

    channel-hold-since: since=<ISO-8601 UTC> ahead=<n>
    channel-hold-since: since=none ahead=0
    channel-hold-since: since=unknown ahead=unknown

and exits 0 on all three. It never calls the notice door and reads no run log.

`proven` is its companion for the verdict's last question — does any commit
on `main` newer than `stable` carry a green `integration-harness` status? —
read off the Integration Harness's successful runs on `main` and each such
commit's own combined status, one line:

    channel-hold-proven: proven=<sha>|none|unknown

And `watch`'s reading of the newest Promote Channel decision is unchanged by
a run that now concludes `failure`: it reads the decision line whatever the
run concluded.
"""
from __future__ import annotations

import io
import os
import re
import sys
import urllib.parse
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import channel_hold  # noqa: E402
import promote_channel  # noqa: E402
from test_channel_hold import (  # noqa: E402
    REPO, SITE, FakeGitHub, commit, promotion,
)

NOW = datetime(2026, 12, 16, 18, 0, tzinfo=timezone.utc)

STABLE = "48fafde000000000000000000000000000000001"
#: A pull request's own commit, made the day before it merged. A hold read
#: off the oldest commit `stable` lacks, rather than the oldest FIRST-PARENT
#: one, would start here.
BRANCH_OLD = "b0000000000000000000000000000000000000b1"
BRANCH_NEW = "b0000000000000000000000000000000000000b2"
#: The merge that brought it in — the oldest first-parent commit `stable`
#: lacks, at 10:21 AM PT on 2026-12-14.
MERGE = "e1000000000000000000000000000000000000e1"
SQUASH = "e2000000000000000000000000000000000000e2"
HEAD = "e3000000000000000000000000000000000000e3"

BRANCH_OLD_AT = "2026-12-13T09:00:00Z"
MERGE_AT = "2026-12-14T18:21:00Z"


def held(**kw) -> "ProvingGitHub":
    """`stable` at 48fafde; `main` three first-parent commits past it, the
    first a merge whose branch carries two older commits of its own."""
    return ProvingGitHub(
        stable=kw.pop("stable", STABLE), main=kw.pop("main", HEAD),
        commits=[
            commit(STABLE, "2026-12-13T23:22:00Z", "4000000000000000000000000000000000000000"),
            commit(BRANCH_OLD, BRANCH_OLD_AT, STABLE),
            commit(BRANCH_NEW, "2026-12-14T02:00:00Z", BRANCH_OLD),
            commit(MERGE, MERGE_AT, STABLE, BRANCH_NEW),
            commit(SQUASH, "2026-12-15T04:00:00Z", MERGE),
            commit(HEAD, "2026-12-16T01:00:00Z", SQUASH),
        ],
        **kw,
    )


def harness_run(id_, sha, conclusion, created, *, branch="main"):
    return {"id": id_, "name": "Integration Harness", "head_sha": sha,
            "head_branch": branch, "event": "push", "status": "completed",
            "conclusion": conclusion, "created_at": created,
            "html_url": f"{SITE}/actions/runs/{id_}"}


def stamp(state, description=None):
    return {"state": state, "statuses": [{
        "context": promote_channel.STATUS_CONTEXT, "state": state,
        "description": description or f"integration harness: {state}",
        "target_url": f"{SITE}/actions/runs/1"}]}


class ProvingGitHub(FakeGitHub):
    """`FakeGitHub`, plus the two reads `proven` makes: the Integration
    Harness's runs, filtered as GitHub filters them (`status=success` is a
    conclusion), and a commit's combined status."""

    def __init__(self, *, harness=(), statuses=None, **kw):
        super().__init__(**kw)
        self.harness = list(harness)
        self.statuses = dict(statuses or {})

    def _route(self, path):
        bare, _, query = path.partition("?")
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        rest = bare[len(f"repos/{REPO}/"):]
        if rest == f"actions/workflows/{channel_hold.HARNESS_FILE}/runs":
            listed = list(self.harness)
            if "branch" in q:
                listed = [r for r in listed if r["head_branch"] == q["branch"]]
            if "status" in q:
                listed = [r for r in listed
                          if q["status"] in (r["status"], r["conclusion"])]
            listed.sort(key=lambda r: r["created_at"], reverse=True)
            total = len(listed)
            listed = listed[:int(q.get("per_page", "30"))]
            return {"total_count": total, "workflow_runs": listed}
        m = re.fullmatch(r"commits/([0-9a-f]+)/status", rest)
        if m:
            return self.statuses.get(m.group(1), {"state": "pending",
                                                  "statuses": []})
        return super()._route(path)


def run_cli(reader, command, door=None):
    """`channel_hold.py <command> --repo …` against `reader`, with the notice
    client stubbed; returns (exit code, stdout, stderr, door)."""
    door = door or SimpleNamespace(raise_notice=mock.MagicMock(),
                                   resolve_notice=mock.MagicMock())
    out, err = io.StringIO(), io.StringIO()
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(channel_hold, "pipeline_notice", door))
        stack.enter_context(mock.patch.object(channel_hold, "_now", return_value=NOW))
        stack.enter_context(redirect_stdout(out))
        stack.enter_context(redirect_stderr(err))
        code = channel_hold.main([command, "--repo", REPO], reader=reader)
    return code, out.getvalue(), err.getvalue(), door


# ── since ───────────────────────────────────────────────────────────────────


class TestSince:
    def test_the_fixture_really_has_an_older_branch_commit(self):
        fake = held()
        assert BRANCH_OLD_AT < MERGE_AT
        assert fake.commits[MERGE]["parents"] == [STABLE, BRANCH_NEW]

    def test_since_is_the_oldest_first_parent_commit_not_the_older_branch_one(self):
        code, out, _err, _door = run_cli(held(), "since")
        assert code == 0
        assert out == f"channel-hold-since: since={MERGE_AT} ahead=3\n"
        assert BRANCH_OLD_AT not in out

    def test_ahead_counts_first_parent_commits_only(self):
        """Five commits `stable` lacks, two of them the branch's own: the
        count is the three on `main`'s first-parent chain."""
        fake = held()
        lacking = fake._compare(STABLE, HEAD, {})["total_commits"]
        assert lacking == 5
        _code, out, _err, _door = run_cli(fake, "since")
        assert out.strip().endswith("ahead=3")

    def test_stable_carrying_mains_head_prints_none(self):
        code, out, _err, _door = run_cli(held(stable=HEAD), "since")
        assert code == 0
        assert out == "channel-hold-since: since=none ahead=0\n"

    def test_stable_past_mains_head_prints_none(self):
        _code, out, _err, _door = run_cli(held(main=SQUASH, stable=HEAD), "since")
        assert out == "channel-hold-since: since=none ahead=0\n"

    def test_a_compare_read_that_raises_prints_unknown_and_exits_zero(self):
        fake = held()
        fake.broken = ("/compare/",)
        code, out, err, _door = run_cli(fake, "since")
        assert code == 0
        assert out == "channel-hold-since: since=unknown ahead=unknown\n"
        assert "stable...main" in err
        assert "HTTP 502" in err

    def test_an_unread_tag_prints_unknown(self):
        fake = held()
        fake.broken = ("git/ref/tags/stable",)
        code, out, err, _door = run_cli(fake, "since")
        assert (code, out) == (0, "channel-hold-since: since=unknown ahead=unknown\n")
        assert "stable tag" in err

    def test_it_reads_only_read_holds_reads(self):
        fake = held()
        run_cli(fake, "since")
        assert fake.calls[:2] == [f"repos/{REPO}/git/ref/tags/stable",
                                  f"repos/{REPO}/git/ref/heads/main"]
        assert all(re.match(rf"repos/{REPO}/(git/ref/|compare/)", c)
                   for c in fake.calls), fake.calls

    def test_it_never_calls_the_door_and_reads_no_run_log(self):
        fake = held(promotions=[promotion(
            49651061039, "2026-12-16T17:00:00Z", "2026-12-16T17:01:00Z",
            f"no-harness-stamp: not promoting {HEAD}: the integration-harness "
            "stamp reports failure.")])
        with mock.patch.object(fake, "read_text",
                               side_effect=AssertionError("a log read")) as text:
            code, _out, _err, door = run_cli(fake, "since")
        assert code == 0
        text.assert_not_called()
        door.raise_notice.assert_not_called()
        door.resolve_notice.assert_not_called()
        assert not any("/logs" in c or "/actions/" in c for c in fake.calls)

    def test_watch_is_unchanged_by_it(self):
        """`watch` still takes `--interval-minutes`; `since` takes no such
        thing and needs no `--apply`."""
        code, out, _err, _door = run_cli(held(stable=HEAD), "since")
        assert code == 0
        assert not out.startswith(channel_hold.TAG)


# ── proven ──────────────────────────────────────────────────────────────────


class TestProven:
    def test_a_green_stamp_on_a_first_parent_commit_newer_than_stable(self):
        fake = held(
            harness=[harness_run(3, SQUASH, "success", "2026-12-15T04:01:00Z"),
                     harness_run(1, STABLE, "success", "2026-12-13T23:23:00Z")],
            statuses={SQUASH: stamp("success"), STABLE: stamp("success")})
        code, out, _err, _door = run_cli(fake, "proven")
        assert code == 0
        assert out == f"channel-hold-proven: proven={SQUASH}\n"

    def test_only_stables_own_commit_proven_is_none(self):
        fake = held(
            harness=[harness_run(4, HEAD, "failure", "2026-12-16T01:01:00Z"),
                     harness_run(1, STABLE, "success", "2026-12-13T23:23:00Z")],
            statuses={HEAD: stamp("failure"), STABLE: stamp("success")})
        code, out, _err, _door = run_cli(fake, "proven")
        assert (code, out) == (0, "channel-hold-proven: proven=none\n")

    def test_a_blocked_green_is_not_proven(self):
        fake = held(
            harness=[harness_run(3, SQUASH, "success", "2026-12-15T04:01:00Z")],
            statuses={SQUASH: stamp("success", f"{promote_channel.BLOCKED_MARKER} "
                                               "the sandbox was down")})
        _code, out, _err, _door = run_cli(fake, "proven")
        assert out == "channel-hold-proven: proven=none\n"

    def test_a_pull_requests_own_proven_commit_is_not_on_mains_chain(self):
        """A pull request's head carries a green stamp from its PR run; it
        is newer than `stable` and on `main` through the merge, and still not
        a commit the trunk's harness proved."""
        fake = held(
            harness=[harness_run(2, BRANCH_NEW, "success", "2026-12-14T02:05:00Z",
                                 branch="agent/DRE-1-x")],
            statuses={BRANCH_NEW: stamp("success")})
        _code, out, _err, _door = run_cli(fake, "proven")
        assert out == "channel-hold-proven: proven=none\n"

    def test_stable_carrying_main_is_none(self):
        _code, out, _err, _door = run_cli(held(stable=HEAD), "proven")
        assert out == "channel-hold-proven: proven=none\n"

    def test_an_unread_read_is_unknown_and_exits_zero(self):
        for broken in ("/compare/", "/runs", "/status"):
            fake = held(
                harness=[harness_run(3, SQUASH, "success", "2026-12-15T04:01:00Z")],
                statuses={SQUASH: stamp("success")})
            fake.broken = (broken,)
            code, out, err, _door = run_cli(fake, "proven")
            assert (code, out) == (0, "channel-hold-proven: proven=unknown\n"), broken
            assert err.strip(), broken

    def test_it_never_calls_the_door_and_reads_no_run_log(self):
        fake = held(harness=[harness_run(3, SQUASH, "success", "2026-12-15T04:01:00Z")],
                    statuses={SQUASH: stamp("success")})
        with mock.patch.object(fake, "read_text",
                               side_effect=AssertionError("a log read")) as text:
            _code, _out, _err, door = run_cli(fake, "proven")
        text.assert_not_called()
        door.raise_notice.assert_not_called()
        door.resolve_notice.assert_not_called()


# ── watch reads a red run's decision ────────────────────────────────────────


class FailedPromoteGitHub(FakeGitHub):
    """Every Promote Channel run, and its one job, concluded `failure` — a
    stale channel's red run."""

    def _runs(self, workflow, q):
        answer = super()._runs(workflow, q)
        for r in answer["workflow_runs"]:
            if r.get("name") == "Promote Channel":
                r["conclusion"] = "failure"
        return answer

    def _route(self, path):
        answer = super()._route(path)
        if re.fullmatch(rf"repos/{REPO}/actions/runs/\d+/jobs", path.partition("?")[0]):
            for j in answer["jobs"]:
                j["conclusion"] = "failure"
        return answer


class TestTheNewestDecisionOfARedRun:
    LINE = (f"no-harness-stamp: not promoting {HEAD}: the integration-harness "
            "stamp reports failure. Only a green harness run against this "
            "exact sha may move stable.")

    def _fake(self):
        return FailedPromoteGitHub(
            stable=STABLE, main=HEAD,
            commits=held().commits.values(),
            promotions=[promotion(49651061039, "2026-12-16T17:00:00Z",
                                  "2026-12-16T17:01:00Z", self.LINE)])

    def test_the_run_and_its_job_really_concluded_failure(self):
        fake = self._fake()
        runs = fake._runs("promote-channel.yml", {})["workflow_runs"]
        assert {r["conclusion"] for r in runs} == {"failure"}
        jobs = fake._route(f"repos/{REPO}/actions/runs/49651061039/jobs")["jobs"]
        assert {j["conclusion"] for j in jobs} == {"failure"}

    def test_the_decision_line_is_read_from_a_failed_run(self):
        decision, _stable = channel_hold.promotions(
            self._fake(), REPO, None, want_stable=False)
        assert decision is not None
        assert decision.outcome == promote_channel.OUTCOME_UNPROVEN
        assert decision.run_url == f"{SITE}/actions/runs/49651061039"

    def test_watch_names_the_failed_runs_decision(self):
        seen = channel_hold.watch(self._fake(), REPO, interval=10, now=NOW)
        assert seen.action != "unknown", seen.line
        assert "no failing job — no-harness-stamp" in seen.line
        assert "49651061039" in seen.line
