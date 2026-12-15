"""The per-repo merge slot (DRE-10711).

At most one pull request in a repo holds the slot, and only the holder may be
refreshed onto `main` or merged by the gate. The slot is a numbered series of
git refs, `refs/bureau/merge-slot/<generation>`; the newest is the slot, and
every change of holder is one create of the next number, which GitHub answers
422 when another writer got there first.

These tests drive `scripts/merge_slot.py` against `FakeGitHub`: a stand-in for
`gh api` that keeps refs, tag objects, pull requests and commits between
calls, answers 422 to a second create of one ref name, and records every call
so a test can say exactly which writes happened.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import merge_slot  # noqa: E402

REPO = "acme/widget"
H = "a" * 40
H2 = "b" * 40
OTHER = "c" * 40
MAIN = "d" * 40
NEW = "e" * 40
NOW = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
TEN_MIN_AGO = "2026-12-14T11:50:00Z"
PREFIX = "refs/bureau/merge-slot/"


def held(pr, head=H, claimed=TEN_MIN_AGO):
    return f"merge-slot pr={pr} head={head} claimed={claimed}"


def free(after, released=TEN_MIN_AGO):
    return f"merge-slot free after={after} released={released}"


class FakeGitHub:
    """`gh api` over an in-memory repository.

    `fail` holds (method, path prefix) pairs that answer HTTP 502. `on_ref_create`
    is a list of callables run, in order, one per ref create, BEFORE the create
    is applied — the seam that lets a second writer move the slot between this
    writer's read and its write."""

    def __init__(self):
        self.refs: dict[str, str] = {}
        self.tags: dict[str, dict] = {}
        self.pulls: dict[int, dict] = {}
        self.commits: dict[str, dict] = {}
        self.calls: list[tuple[str, str, dict]] = []
        self.fail: set[tuple[str, str]] = set()
        self.on_ref_create: list = []
        self._n = 0

    # -- seeding -------------------------------------------------------------
    def _sha(self) -> str:
        self._n += 1
        return hashlib.sha1(f"obj-{self._n}".encode()).hexdigest()

    def put(self, generation, message, obj=H) -> str:
        tag_sha = self._sha()
        # GitHub returns a tag message with the newline git stores after it.
        self.tags[tag_sha] = {"sha": tag_sha, "message": message + "\n",
                              "object": {"sha": obj, "type": "commit"}}
        self.refs[f"{PREFIX}{generation}"] = tag_sha
        return tag_sha

    def pull(self, number, head=H, state="open", merged=False):
        self.pulls[number] = {"number": number, "state": state,
                              "merged": merged, "head": {"sha": head}}

    def commit(self, sha, *parents):
        self.commits[sha] = {"sha": sha,
                             "parents": [{"sha": p} for p in parents]}

    # -- reading the record --------------------------------------------------
    def generations(self) -> list[int]:
        return sorted(int(r[len(PREFIX):]) for r in self.refs)

    def record_at(self, generation) -> str:
        return self.tags[self.refs[f"{PREFIX}{generation}"]]["message"]

    def writes(self, method=None) -> list:
        return [c for c in self.calls if c[0] != "GET"
                and (method is None or c[0] == method)]

    # -- the seam --------------------------------------------------------------
    def __call__(self, args):
        assert args[0] == "api", args
        method, path, fields = "GET", None, {}
        rest = list(args[1:])
        while rest:
            a = rest.pop(0)
            if a in ("--method", "-X"):
                method = rest.pop(0)
            elif a in ("-f", "--raw-field", "-F", "--field"):
                k, _, v = rest.pop(0).partition("=")
                fields[k] = v
            elif a.startswith("-"):
                raise AssertionError(f"unexpected flag {a}")
            else:
                assert path is None, args
                path = a
        self.calls.append((method, path, fields))
        for m, prefix in self.fail:
            if m == method and path.startswith(prefix):
                return 1, "", "gh: Server Error (HTTP 502)"
        return self._answer(method, path, fields)

    def _ok(self, payload):
        return 0, json.dumps(payload), ""

    def _answer(self, method, path, fields):
        base = f"repos/{REPO}/"
        assert path.startswith(base), path
        tail = path[len(base):]
        if method == "GET" and tail == "git/matching-refs/bureau/merge-slot/":
            return self._ok([
                {"ref": ref, "object": {"sha": sha, "type": "tag"}}
                for ref, sha in self.refs.items()
            ])
        if method == "GET" and tail.startswith("git/tags/"):
            tag = self.tags.get(tail[len("git/tags/"):])
            return self._ok(tag) if tag else (1, "", "gh: Not Found (HTTP 404)")
        if method == "GET" and tail.startswith("pulls/"):
            pr = self.pulls.get(int(tail[len("pulls/"):]))
            return self._ok(pr) if pr else (1, "", "gh: Not Found (HTTP 404)")
        if method == "GET" and tail.startswith("commits/"):
            c = self.commits.get(tail[len("commits/"):])
            return self._ok(c) if c else (1, "", "gh: Not Found (HTTP 404)")
        if method == "POST" and tail == "git/tags":
            assert fields["type"] == "commit"
            assert set(fields) >= {"tag", "message", "object", "type"}
            sha = self._sha()
            self.tags[sha] = {"sha": sha, "message": fields["message"] + "\n",
                              "object": {"sha": fields["object"],
                                         "type": "commit"}}
            return self._ok({"sha": sha})
        if method == "POST" and tail == "git/refs":
            if self.on_ref_create:
                self.on_ref_create.pop(0)()
            ref = fields["ref"]
            if ref in self.refs:
                return 1, "", "gh: Reference already exists (HTTP 422)"
            assert fields["sha"] in self.tags
            self.refs[ref] = fields["sha"]
            return self._ok({"ref": ref, "object": {"sha": fields["sha"]}})
        if method == "DELETE" and tail.startswith("git/refs/"):
            ref = "refs/" + tail[len("git/refs/"):]
            if ref not in self.refs:
                return 1, "", "gh: Reference does not exist (HTTP 422)"
            del self.refs[ref]
            return 0, "", ""
        raise AssertionError(f"unexpected call {method} {path}")


@pytest.fixture
def gh(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(merge_slot, "_run_gh", fake)
    monkeypatch.setattr(merge_slot, "_now", lambda: NOW)
    return fake


def run(*argv) -> dict:
    """Run the CLI, assert it exits 0, and return its `key=value` lines."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = merge_slot.main(list(argv))
    assert rc == 0, out.getvalue()
    lines = out.getvalue().splitlines()
    answer = {}
    for line in lines:
        k, sep, v = line.partition("=")
        assert sep, f"not a key=value line: {line!r}"
        answer[k] = v
    return answer


def claim(pr, head=H):
    return run("claim", "--repo", REPO, "--pr", str(pr), "--head", head)


def release(pr):
    return run("release", "--repo", REPO, "--pr", str(pr))


# ---------------------------------------------------------------------------
# The pure readers
# ---------------------------------------------------------------------------

class TestParseRecord:
    def test_held(self):
        assert merge_slot.parse_record(
            f"merge-slot pr=245 head={H} claimed=2026-12-14T10:00:00Z"
        ) == {"held": True, "pr": 245, "head": H,
              "claimed": "2026-12-14T10:00:00Z"}

    def test_free(self):
        assert merge_slot.parse_record(
            "merge-slot free after=245 released=2026-12-14T10:30:00Z"
        ) == {"held": False, "after": 245, "released": "2026-12-14T10:30:00Z"}

    def test_the_newline_git_stores_after_the_message_is_read_through(self):
        assert merge_slot.parse_record(held(245) + "\n")["pr"] == 245

    @pytest.mark.parametrize("message", [
        held(245) + "\nsecond line",
        f"merge-slot pr=245 head={H[:12]} claimed=2026-12-14T10:00:00Z",
        f"merge-slot head={H} claimed=2026-12-14T10:00:00Z",
        f"merge-slot held pr=245 head={H} claimed=2026-12-14T10:00:00Z",
        "merge-slot free after=245 released=yesterday",
        "",
        None,
    ])
    def test_anything_else_is_unreadable(self, message):
        assert merge_slot.parse_record(message) is None


class TestCurrent:
    def listing(self, *names):
        return [{"ref": f"{PREFIX}{n}", "object": {"sha": f"sha-{n}",
                                                   "type": "tag"}}
                for n in names]

    def test_highest_generation_numerically(self):
        assert merge_slot.current(self.listing("9", "10", "abc")) == (
            10, "sha-10")

    def test_no_ref_is_a_free_slot_at_generation_zero(self):
        assert merge_slot.current([]) == (0, None)

    def test_a_segment_that_is_not_a_generation_is_ignored(self):
        assert merge_slot.current(self.listing("07", "0", "-3", "3")) == (
            3, "sha-3")

    def test_a_listing_that_is_not_a_list_raises(self):
        with pytest.raises(ValueError):
            merge_slot.current({"message": "Not Found"})

    def test_importable_and_callable_with_no_gh(self, monkeypatch):
        def boom(*a, **k):
            raise AssertionError("a pure reader ran gh")
        monkeypatch.setattr(merge_slot, "_run_gh", boom)
        monkeypatch.setattr(merge_slot.subprocess, "run", boom)
        assert merge_slot.current([]) == (0, None)
        assert merge_slot.parse_record(free(1))["after"] == 1


class TestHoldsAt:
    record = {"held": True, "pr": 246, "head": H, "claimed": TEN_MIN_AGO}

    def test_the_recorded_head(self):
        assert merge_slot.holds_at(self.record, 246, H, None)

    def test_a_merge_onto_the_recorded_head(self):
        assert merge_slot.holds_at(self.record, 246, H2, H)

    def test_a_merge_onto_another_commit(self):
        assert not merge_slot.holds_at(self.record, 246, H2, OTHER)

    def test_a_record_naming_another_pull_request(self):
        assert not merge_slot.holds_at(self.record, 245, H, None)

    def test_a_free_record(self):
        assert not merge_slot.holds_at(
            {"held": False, "after": 246, "released": TEN_MIN_AGO},
            246, H, None)

    def test_no_record(self):
        assert not merge_slot.holds_at(None, 246, H, None)


# ---------------------------------------------------------------------------
# claim
# ---------------------------------------------------------------------------

class TestClaim:
    def test_no_slot_refs_one_tag_one_ref_generation_one(self, gh):
        answer = claim(245)
        assert answer["slot"] == "claimed"
        assert answer["generation"] == "1"
        writes = gh.writes()
        assert [(m, p) for m, p, _ in writes] == [
            ("POST", f"repos/{REPO}/git/tags"),
            ("POST", f"repos/{REPO}/git/refs"),
        ]
        assert writes[1][2]["ref"] == f"{PREFIX}1"
        assert writes[0][2]["object"] == H
        assert gh.record_at(1).strip() == held(245, claimed="2026-12-14T12:00:00Z")

    def test_a_free_record_is_claimed_as_the_next_generation(self, gh):
        gh.put(4, free(200))
        answer = claim(245)
        assert answer == {"slot": "claimed", "generation": "5"}
        assert gh.generations() == [4, 5]

    def test_a_fresh_slot_held_by_another_open_pull_request(self, gh):
        gh.put(7, held(300))
        gh.pull(300, head=H)
        answer = claim(245, head=H2)
        assert answer["slot"] == "held"
        assert answer["holder"] == "300"
        assert gh.writes() == []

    def test_own_slot_is_re_pointed_by_a_new_generation(self, gh):
        gh.put(7, held(245, head=H))
        answer = claim(245, head=H2)
        assert answer == {"slot": "claimed", "generation": "8"}
        assert gh.record_at(8).strip() == held(
            245, head=H2, claimed="2026-12-14T12:00:00Z")
        assert gh.writes("DELETE") == []

    def test_422_then_another_holder_is_held_with_no_further_write(self, gh):
        gh.put(3, free(100))
        gh.on_ref_create.append(lambda: gh.put(4, held(300)))
        answer = claim(245)
        assert answer["slot"] == "held"
        assert answer["holder"] == "300"
        assert [(m, p) for m, p, _ in gh.writes()] == [
            ("POST", f"repos/{REPO}/git/tags"),
            ("POST", f"repos/{REPO}/git/refs"),
        ]

    def test_422_then_a_free_record_tries_once_more(self, gh):
        gh.put(3, held(100))
        gh.pull(100, state="closed", merged=True)
        gh.on_ref_create.append(lambda: gh.put(4, free(100)))
        answer = claim(245)
        assert answer["slot"] == "claimed"
        assert answer["generation"] == "5"
        refs = [f["ref"] for m, p, f in gh.writes("POST")
                if p.endswith("git/refs")]
        assert refs == [f"{PREFIX}4", f"{PREFIX}5"]

    def test_a_second_422_answers_held(self, gh):
        gh.put(3, free(100))
        gh.on_ref_create.append(lambda: gh.put(4, free(101)))
        gh.on_ref_create.append(lambda: gh.put(5, held(300)))
        answer = claim(245)
        assert answer["slot"] == "held"
        assert answer["holder"] == "300"
        refs = [f["ref"] for m, p, f in gh.writes("POST")
                if p.endswith("git/refs")]
        assert refs == [f"{PREFIX}4", f"{PREFIX}5"]

    def test_a_201_whose_read_back_shows_a_higher_generation(self, gh):
        """The writer's number was a pruned one, below the real slot."""
        gh.put(3, free(100))
        gh.on_ref_create.append(lambda: gh.put(9, held(300)))
        answer = claim(245)
        assert answer["slot"] != "claimed"
        assert answer["slot"] == "held"
        assert answer["holder"] == "300"
        assert gh.writes("DELETE") == []


class TestStaleBreakRace:
    def test_two_claimants_on_one_stale_slot(self, gh):
        gh.put(5, held(250))
        gh.pull(250, state="closed")
        outcome = {}

        def first_claimant_wins():
            # #302 has read generation 5 and decided it is stale; #301,
            # having read the same slot, claims before #302's create lands.
            outcome[301] = claim(301, head=H2)

        gh.on_ref_create.append(first_claimant_wins)
        outcome[302] = claim(302, head=OTHER)

        assert outcome[301]["slot"] == "claimed"
        assert outcome[301]["generation"] == "6"
        assert outcome[301]["broke"] == "250"
        assert outcome[301]["because"] == "holder-closed"
        assert outcome[302]["slot"] == "held"
        assert outcome[302]["holder"] == "301"

        refs = [f["ref"] for m, p, f in gh.writes("POST")
                if p.endswith("git/refs")]
        assert refs == [f"{PREFIX}6", f"{PREFIX}6"]
        top = max(gh.generations())
        assert top == 6
        assert merge_slot.parse_record(gh.record_at(top)) == {
            "held": True, "pr": 301, "head": H2,
            "claimed": "2026-12-14T12:00:00Z"}
        for method, path, _ in gh.calls:
            if method == "DELETE":
                n = int(path.rsplit("/", 1)[1])
                assert n < 5, path


class TestStaleness:
    @pytest.mark.parametrize("setup, because", [
        (lambda gh: gh.pull(300, state="closed"), "holder-closed"),
        (lambda gh: gh.pull(300, state="closed", merged=True), "holder-merged"),
        (lambda gh: gh.pull(300), "claim-expired"),
        (lambda gh: (gh.pull(300, head=H2), gh.commit(H2, OTHER, MAIN)),
         "holder-head-moved"),
    ])
    def test_each_case_is_broken_by_the_next_generation(self, gh, setup,
                                                         because):
        claimed = ("2026-12-14T09:59:00Z" if because == "claim-expired"
                   else TEN_MIN_AGO)
        gh.put(7, held(300, claimed=claimed))
        setup(gh)
        answer = claim(245, head=NEW)
        assert answer["slot"] == "claimed"
        assert answer["generation"] == "8"
        assert answer["broke"] == "300"
        assert answer["because"] == because
        assert gh.writes("DELETE") == []
        assert merge_slot.parse_record(gh.record_at(8))["pr"] == 245

    def test_exactly_the_ttl_is_not_stale(self, gh):
        gh.put(7, held(300, claimed="2026-12-14T10:00:00Z"))
        gh.pull(300)
        assert claim(245, head=NEW)["slot"] == "held"

    def test_a_merge_onto_the_recorded_head_is_not_stale(self, gh):
        gh.put(7, held(300, head=H))
        gh.pull(300, head=H2)
        gh.commit(H2, H, MAIN)
        answer = claim(245, head=NEW)
        assert answer["slot"] == "held"
        assert answer["holder"] == "300"
        assert gh.writes() == []

    def test_the_first_parent_is_read_only_when_the_head_moved(self, gh):
        gh.put(7, held(300, head=H))
        gh.pull(300, head=H)
        claim(245, head=NEW)
        assert not [c for c in gh.calls if "/commits/" in c[1]]

    def test_ttl_is_120_minutes(self):
        assert merge_slot.SLOT_TTL_MINUTES == 120
        assert merge_slot.SLOT_REF_PREFIX == PREFIX


class TestPruning:
    def test_a_claim_at_25_prunes_at_most_ten_at_or_below_15(self, gh):
        for n in range(3, 25):
            gh.put(n, free(n))
        answer = claim(245)
        assert answer["generation"] == "25"
        deleted = [int(p.rsplit("/", 1)[1]) for m, p, _ in gh.writes("DELETE")]
        assert len(deleted) == 10
        assert all(n <= 15 for n in deleted)
        assert gh.generations() == [13, 14, 15] + list(range(16, 26))

    def test_a_claim_at_25_deletes_the_ones_that_exist(self, gh):
        for n in range(12, 25):
            gh.put(n, free(n))
        claim(245)
        deleted = sorted(int(p.rsplit("/", 1)[1])
                         for m, p, _ in gh.writes("DELETE"))
        assert deleted == [12, 13, 14, 15]
        for m, p, _ in gh.writes("DELETE"):
            assert p.startswith(f"repos/{REPO}/git/refs/bureau/merge-slot/")

    def test_a_held_answer_prunes_nothing(self, gh):
        for n in range(1, 30):
            gh.put(n, free(n))
        gh.put(30, held(300))
        gh.pull(300)
        claim(245, head=NEW)
        assert gh.writes() == []

    def test_release_and_holder_prune_nothing(self, gh):
        for n in range(1, 30):
            gh.put(n, free(n))
        gh.put(30, held(245))
        gh.pull(245)
        run("holder", "--repo", REPO)
        release(245)
        assert gh.writes("DELETE") == []


# ---------------------------------------------------------------------------
# release and holder
# ---------------------------------------------------------------------------

class TestRelease:
    def test_not_the_holder_writes_nothing(self, gh):
        gh.put(4, held(300))
        assert release(245) == {"slot": "not-held"}
        assert gh.writes() == []

    def test_a_free_slot_writes_nothing(self, gh):
        gh.put(4, free(245))
        assert release(245)["slot"] == "not-held"
        assert gh.writes() == []

    def test_no_slot_writes_nothing(self, gh):
        assert release(245)["slot"] == "not-held"
        assert gh.writes() == []

    def test_the_holder_writes_a_free_record_as_the_next_generation(self, gh):
        gh.put(4, held(245, head=H))
        assert release(245) == {"slot": "released", "generation": "5"}
        assert gh.record_at(5).strip() == free(
            245, released="2026-12-14T12:00:00Z")
        tag_post = [f for m, p, f in gh.writes("POST") if p.endswith("git/tags")]
        assert tag_post[0]["object"] == H
        assert gh.writes("DELETE") == []
        assert run("holder", "--repo", REPO) == {"holder": "none"}

    def test_a_422_because_a_claimant_broke_it(self, gh):
        gh.put(4, held(245))
        gh.on_ref_create.append(lambda: gh.put(5, held(301)))
        assert release(245)["slot"] == "not-held"
        assert len(gh.writes("POST")) == 2
        assert gh.writes("DELETE") == []


class TestHolder:
    def test_a_held_slot(self, gh):
        gh.put(6, held(245))
        gh.pull(245)
        assert run("holder", "--repo", REPO) == {
            "holder": "245", "head": H, "claimed": TEN_MIN_AGO,
            "generation": "6"}

    def test_a_stale_slot_says_why(self, gh):
        gh.put(6, held(245))
        gh.pull(245, state="closed")
        assert run("holder", "--repo", REPO)["stale"] == "holder-closed"

    def test_no_slot(self, gh):
        assert run("holder", "--repo", REPO) == {"holder": "none"}

    def test_an_unreadable_record(self, gh):
        gh.put(6, "merge-slot something else")
        assert run("holder", "--repo", REPO)["holder"] == "unreadable"


class TestReadFailures:
    @pytest.mark.parametrize("fail", [
        ("GET", f"repos/{REPO}/git/matching-refs"),
        ("GET", f"repos/{REPO}/git/tags/"),
        ("GET", f"repos/{REPO}/pulls/"),
        ("GET", f"repos/{REPO}/commits/"),
    ])
    def test_claim_answers_unreadable_and_writes_nothing(self, gh, fail):
        gh.put(7, held(300, head=H))
        gh.pull(300, head=H2)
        gh.commit(H2, OTHER, MAIN)
        gh.fail.add(fail)
        answer = claim(245, head=NEW)
        assert answer["slot"] == "unreadable"
        assert answer["reason"]
        assert gh.writes() == []

    def test_an_unreadable_record_is_unreadable_for_claim(self, gh):
        gh.put(7, f"merge-slot pr=300 head={H[:7]} claimed={TEN_MIN_AGO}")
        assert claim(245)["slot"] == "unreadable"
        assert gh.writes() == []

    @pytest.mark.parametrize("fail", [
        ("GET", f"repos/{REPO}/git/matching-refs"),
        ("GET", f"repos/{REPO}/git/tags/"),
    ])
    def test_release_answers_unreadable_and_writes_nothing(self, gh, fail):
        gh.put(7, held(245))
        gh.fail.add(fail)
        answer = release(245)
        assert answer["slot"] == "unreadable"
        assert gh.writes() == []

    @pytest.mark.parametrize("fail", [
        ("GET", f"repos/{REPO}/git/matching-refs"),
        ("GET", f"repos/{REPO}/git/tags/"),
    ])
    def test_holder_answers_unreadable(self, gh, fail):
        gh.put(7, held(245))
        gh.fail.add(fail)
        assert run("holder", "--repo", REPO)["holder"] == "unreadable"
        assert gh.writes() == []

    def test_a_failed_tag_create_changes_no_ref(self, gh):
        gh.fail.add(("POST", f"repos/{REPO}/git/tags"))
        assert claim(245)["slot"] == "unreadable"
        assert gh.refs == {}


# ---------------------------------------------------------------------------
# waiting-note
# ---------------------------------------------------------------------------

def _one_line(*argv) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert merge_slot.main(list(argv)) == 0
    text = out.getvalue()
    assert text.count("\n") == 1 and text.endswith("\n"), repr(text)
    return text[:-1]


class TestWaitingNote:
    def test_held_by(self):
        line = _one_line("waiting-note", "--head", H, "--holder", "245")
        assert line == (
            f"⏳ Merge gate: waiting for the merge slot @{H} — held by #245")
        assert line == merge_slot.waiting_note(H, 245)

    def test_main_unreadable(self):
        line = _one_line("waiting-note", "--head", H, "--holder", "none")
        assert line == (
            f"⏳ Merge gate: waiting for the merge slot @{H} — main could not "
            "be read after the slot was claimed")
        assert line == merge_slot.waiting_note(H, None)

    def test_the_marker_is_the_opener_up_to_the_head(self):
        assert merge_slot.WAITING_OPENER == (
            "⏳ Merge gate: waiting for the merge slot @")
        assert merge_slot.waiting_marker(H) == merge_slot.WAITING_OPENER + H
        assert merge_slot.waiting_note(H, 245).startswith(
            merge_slot.waiting_marker(H))

    def test_waiting_head_reads_both_lines_back(self):
        assert merge_slot.waiting_head(merge_slot.waiting_note(H, 245)) == H
        assert merge_slot.waiting_head(merge_slot.waiting_note(H, None)) == H

    @pytest.mark.parametrize("line", [
        f"⏳ Merge gate: waiting for the merge slot @{H[:7]} — held by #245",
        f"⏳ Merge gate: waiting for human merge @{H}",
        f"♻️ Merge gate: refreshed @{H}",
        f"The gate said ⏳ Merge gate: waiting for the merge slot @{H} — "
        "held by #245",
        f"⏳ Merge gate: waiting for the merge slot @{H}ff — held by #245",
        "",
    ])
    def test_waiting_head_refuses_anything_else(self, line):
        assert merge_slot.waiting_head(line) is None


# ---------------------------------------------------------------------------
# merged-prs
# ---------------------------------------------------------------------------

class TestMergedPrs:
    def compare(self, tmp_path, *messages):
        path = tmp_path / "compare.json"
        path.write_text(json.dumps({"commits": [
            {"sha": f"{i:040x}", "commit": {"message": m}}
            for i, m in enumerate(messages)
        ]}))
        return str(path)

    def test_merge_and_squash_shapes_in_order(self, tmp_path):
        path = self.compare(
            tmp_path,
            "Merge pull request #245 from acme/agent/DRE-1-x\n\nbody",
            "Tidy the readme",
            "Fix the clock (#246)\n\n* squashed (#999)",
            "Fix the clock again (#246)",
        )
        assert run("merged-prs", "--compare-file", path) == {"prs": "245,246"}

    def test_no_pull_request_named(self, tmp_path):
        path = self.compare(tmp_path, "Tidy the readme", "Mention #12 here")
        assert run("merged-prs", "--compare-file", path) == {"prs": ""}

    def test_the_pure_reader(self):
        payload = {"commits": [
            {"commit": {"message": "Merge pull request #7 from a/b"}},
            {"commit": {"message": "x (#8)"}},
            {"commit": {"message": "Merge pull request #7 from a/c"}},
        ]}
        assert merge_slot.merged_prs(payload) == [7, 8]


# ---------------------------------------------------------------------------
# clash
# ---------------------------------------------------------------------------

REVIEW = ".github/workflows/qa-review.yml"


def check_files(tmp_path, runs):
    """Write a check-runs and a workflow-runs file. Each run is
    (name, status, conclusion, workflow path)."""
    check_runs, workflow_runs, suites = [], [], {}
    for name, status, conclusion, wf in runs:
        suite = suites.setdefault(wf, 100 + len(suites))
        check_runs.append({"name": name, "status": status,
                           "conclusion": conclusion,
                           "check_suite": {"id": suite}})
    for wf, suite in suites.items():
        workflow_runs.append({"path": wf, "check_suite_id": suite,
                              "event": "pull_request", "status": "completed"})
    cr = tmp_path / "check-runs.json"
    wr = tmp_path / "workflow-runs.json"
    cr.write_text(json.dumps({"total_count": len(check_runs),
                              "check_runs": check_runs}))
    wr.write_text(json.dumps({"total_count": len(workflow_runs),
                              "workflow_runs": workflow_runs}))
    return str(cr), str(wr)


def clash(tmp_path, pr, head, runs):
    cr, wr = check_files(tmp_path, runs)
    return run("clash", "--repo", REPO, "--pr", str(pr), "--head", head,
               "--check-runs-file", cr, "--workflow-runs-file", wr,
               "--review-workflows",
               ".github/workflows/qa-review.yml,.github/workflows/pr-review.yml")


TESTS_WF = ".github/workflows/tests.yml"
LINT_WF = ".github/workflows/lint.yml"


class TestClash:
    def test_holder_at_head_every_check_finished_one_red(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF),
            ("lint", "completed", "success", LINT_WF),
            ("docs", "completed", "skipped", LINT_WF),
        ])
        assert answer == {"clash": "yes", "checks": "unit"}
        assert gh.writes() == []

    def test_two_red_checks_are_both_named(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF),
            ("lint", "completed", "timed_out", LINT_WF),
        ])
        assert answer["clash"] == "yes"
        assert answer["checks"] == "unit,lint"

    def test_a_check_still_running(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF),
            ("lint", "in_progress", None, LINT_WF),
        ])
        assert answer["clash"] == "no"
        assert answer["reason"]

    def test_another_pull_request_holds_the_slot(self, gh, tmp_path):
        gh.put(4, held(300, head=H))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF)])
        assert answer["clash"] == "no"
        assert answer["reason"]

    def test_the_slot_is_free(self, gh, tmp_path):
        gh.put(4, free(246))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF)])
        assert answer["clash"] == "no"

    def test_no_slot_at_all(self, gh, tmp_path):
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF)])
        assert answer["clash"] == "no"

    def test_the_only_red_check_is_the_review_suites(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "success", TESTS_WF),
            ("call / review", "completed", "failure", REVIEW),
        ])
        assert answer["clash"] == "no"

    def test_all_green(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "success", TESTS_WF)])
        assert answer["clash"] == "no"

    def test_after_the_gates_refresh(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        gh.commit(H2, H, MAIN)
        answer = clash(tmp_path, 246, H2, [
            ("unit", "completed", "failure", TESTS_WF)])
        assert answer == {"clash": "yes", "checks": "unit"}

    def test_a_head_whose_first_parent_is_another_commit(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        gh.commit(H2, OTHER, MAIN)
        answer = clash(tmp_path, 246, H2, [
            ("unit", "completed", "failure", TESTS_WF)])
        assert answer["clash"] == "no"
        assert re.search(r"not held at", answer["reason"])

    def test_an_unreadable_slot_is_no_clash(self, gh, tmp_path):
        gh.put(4, held(246, head=H))
        gh.fail.add(("GET", f"repos/{REPO}/git/matching-refs"))
        answer = clash(tmp_path, 246, H, [
            ("unit", "completed", "failure", TESTS_WF)])
        assert answer["clash"] == "no"
