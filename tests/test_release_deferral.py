"""A deferred release is loud (DRE-5235, epic DRE-5234).

THE GAP THIS CLOSES. A surface script that exits 0 printing `deferred: …` is a
no-op, and a no-op concludes the job green. On 2026-09-22 Portico's `portals`
surface deferred seven times, every run green, and the CEO found out by asking
why a portal was behind. The surface script cannot file anything itself;
the train's process still holds the Linear key.

WHAT IT DOES. `scripts/release_deferral.py`, called from `_cmd_release` once
the decision is final:

  * a deferral with no re-arm minute prints a `Release deferred` warning, a
    `## Deferred` block on the summary page and one `release-deferred:` log
    line, then files ONE card per repo and surface in Green Light — or
    comments on the open one when the reason's fingerprint changed, or files
    nothing when an open `RELEASE ROLLED BACK:` / `RELEASE BROKEN:` card on the
    repo already speaks for it;
  * a verified tag closes the open card `Done` under `Released as <tag>`.

AND WHAT IT MAY NEVER DO. Change the decision, the receipt, the decision
record or the job's conclusion.

Run: python3 -m pytest tests/test_release_deferral.py -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import linear_ops  # noqa: E402
import release_decision  # noqa: E402
import release_deferral  # noqa: E402
import release_train  # noqa: E402

PORTICO = "dreadnought-foundry/portico"
RUN_URL = "https://github.com/dreadnought-foundry/portico/actions/runs/38415883166"
SHA = "3f2a1bc" + "0" * 33

#: The deferred line the epic's proof makes the train meet.
LINE = ("deferred: portals at 3f2a1bc — deployed and published, but the "
        "document half is unproven…")
REASON = LINE[len("deferred: "):]
#: The same reason at another commit: the same fingerprint.
LINE_NEXT_COMMIT = LINE.replace("3f2a1bc", "9c8d7e6")
#: Another reason.
LINE_OTHER = ("deferred: portals at 9c8d7e6 — the documents arm refused "
              "d-portico-brand-guide")

#: DRE-5464's two deferrals, which Portico's own train already files a card for.
ROLLED_BACK = ("deferred: dreadnought rolled-back at 3f2a1bc — fleet hold until "
               "the rollback card is closed")
HELD = "deferred: fleet hold — dreadnought rolled back at 3f2a1bc"

PREFIX = "portico: portals release deferred"


# --------------------------------------------------------------------------
# The fake Linear: the five reads and writes the module makes, and a ledger.
# --------------------------------------------------------------------------

class FakeLinear:
    """`linear_ops` as `release_deferral` reaches it: every call recorded."""

    window_nodes = staticmethod(linear_ops.window_nodes)
    TERMINAL = ("Done", "Canceled", "Duplicate")

    def __init__(self, *, fail: Exception | None = None):
        self.cards: list[dict] = []
        self.calls: list[tuple] = []
        self.created: list[dict] = []
        self.comments: list[tuple] = []
        self.moves: list[tuple] = []
        self.descriptions: list[tuple] = []
        self.fail = fail
        self._next = 9000

    def add(self, title, *, repo="portico", state="Green Light",
            created="2026-10-10T12:00:00.000Z", description="", comments=()):
        self._next += 1
        card = {"identifier": f"DRE-{self._next}", "title": title,
                "repo": repo, "state": state, "createdAt": created,
                "description": description, "comments": list(comments)}
        self.cards.append(card)
        return card["identifier"]

    def card(self, ident):
        return next(c for c in self.cards if c["identifier"] == ident)

    def _raise(self):
        if self.fail is not None:
            raise self.fail

    def _node(self, card):
        return {"identifier": card["identifier"], "createdAt": card["createdAt"],
                "description": card["description"],
                "url": f"https://linear.app/x/issue/{card['identifier']}",
                # Linear answers newest first; window_nodes turns it round.
                "comments": {"pageInfo": {"hasNextPage": False},
                             "nodes": [{"body": b} for b in reversed(card["comments"])]}}

    def find_open_prefix(self, prefix):
        self.calls.append(("find_open_prefix", prefix))
        self._raise()
        found = sorted((c for c in self.cards
                        if c["title"].startswith(prefix)
                        and c["state"] not in self.TERMINAL),
                       key=lambda c: c["createdAt"])
        if not found:
            return None
        return {**self._node(found[0]),
                "duplicates": [self._node(c) for c in found[1:]]}

    def repo_cards_by_title_prefix(self, prefix, *, repo_slug, since):
        self.calls.append(("repo_cards_by_title_prefix", prefix, repo_slug, since))
        self._raise()
        return [{"identifier": c["identifier"], "description": c["description"],
                 "state": c["state"], "createdAt": c["createdAt"]}
                for c in self.cards
                if c["title"].startswith(prefix) and c["repo"] == repo_slug
                and datetime.fromisoformat(c["createdAt"].replace("Z", "+00:00")) >= since]

    def create_card(self, title, description, *, repo_slug, labels=(),
                    lane="Intake"):
        self.calls.append(("create_card", title))
        self._raise()
        ident = self.add(title, repo=repo_slug, state=lane,
                         created="2026-10-13T20:00:00.000Z",
                         description=description)
        self.created.append({"identifier": ident, "title": title,
                             "description": description, "repo_slug": repo_slug,
                             "labels": tuple(labels), "lane": lane})
        return {"identifier": ident, "url": f"https://linear.app/x/issue/{ident}"}

    def cmd_comment(self, ident, body, *flags):
        self.calls.append(("cmd_comment", ident))
        self._raise()
        self.comments.append((ident, body))
        self.card(ident)["comments"].append(body)
        return None

    def cmd_state(self, ident, state, *flags, **kw):
        self.calls.append(("cmd_state", ident, state))
        self._raise()
        self.moves.append((ident, state))
        self.card(ident)["state"] = state
        return True

    def set_description(self, ident, body):
        self.calls.append(("set_description", ident))
        self._raise()
        self.descriptions.append((ident, body))
        self.card(ident)["description"] = body

    def writes(self):
        return [c for c in self.calls
                if c[0] in ("create_card", "cmd_comment", "cmd_state",
                            "set_description")]


@pytest.fixture
def fake(monkeypatch):
    linear = FakeLinear()
    monkeypatch.setattr(release_deferral, "linear_ops", linear)
    return linear


@pytest.fixture
def summary(tmp_path, monkeypatch):
    path = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(path))
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", PORTICO)
    monkeypatch.setenv("GITHUB_RUN_ID", "38415883166")
    return path


def deferred(line, **over):
    return release_train.Decision(release_train.NO_OP, "deferred", line, **over)


def released(tag="portals/v1.4.0"):
    return release_train.Decision(release_train.RELEASE, "released",
                                  f"portals released at 3f2a1bc as {tag}",
                                  tag=tag)


def report(decision, *, repo=PORTICO, surface="portals", sha=SHA):
    """One lap through the module, its printed lines returned."""
    lines: list[str] = []
    release_deferral.report(decision, repo=repo, surface=surface, sha=sha,
                            warning=release_train._warning,
                            step_summary=release_train._step_summary,
                            out=lines.append)
    return lines


def tagged(lines):
    return [l for l in lines if l.startswith("release-deferred: ")]


def warnings(lines, title=None):
    out = [l for l in lines if l.startswith("::warning")]
    if title is not None:
        out = [l for l in out if l.startswith(f"::warning title={title}::")]
    return out


def blocks(path):
    if not Path(path).exists():
        return []
    return [b for b in Path(path).read_text().split("## ")[1:]
            if b.startswith("Deferred\n")]


# --------------------------------------------------------------------------
# 1. The deferred path is loud: a warning, a block, a log line.
# --------------------------------------------------------------------------

def test_a_deferral_warns_writes_the_block_and_prints_the_line(fake, summary):
    lines = report(deferred(LINE))

    assert warnings(lines, "Release deferred") == [
        f"::warning title=Release deferred::portals release deferred — {REASON}"]
    assert len(blocks(summary)) == 1
    block = blocks(summary)[0]
    for fact in ("portals", SHA, REASON, RUN_URL):
        assert fact in block, block
    assert tagged(lines)[0] == (
        f"release-deferred: portico portals at 3f2a1bc — {REASON} — {RUN_URL}")


def test_the_module_states_its_tag_and_title():
    assert release_deferral.TAG == "release-deferred"
    assert release_deferral.WARNING_TITLE == "Release deferred"
    assert release_deferral.DEFERRAL_LANE == "Green Light"
    assert release_deferral.CLOSED_LANE == "Done"


def test_the_strings_shared_with_the_train_are_the_trains():
    """No import of `release_train` (it imports this): the shared strings are
    bound here instead."""
    assert release_deferral.DEFERRAL_PREFIX == release_train.DEFERRAL_PREFIX
    assert release_deferral.DEFERRED_CODE == "deferred"
    assert release_deferral.RELEASE_ACT == release_train.RELEASE


# --------------------------------------------------------------------------
# 2. The decision, the receipt and the record are what they were.
# --------------------------------------------------------------------------

def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def _caller(tmp_path, script):
    repo = tmp_path / "caller"
    (repo / "infra").mkdir(parents=True)
    (repo / "portals").mkdir()
    (repo / ".github" / "bureau").mkdir(parents=True)
    (repo / "portals" / "app.txt").write_text("v1\n")
    (repo / "infra" / "release-portals.sh").write_text(script)
    (repo / "infra" / "release-portals.sh").chmod(0o755)
    (repo / ".github" / "bureau" / "release.json").write_text(json.dumps({
        "surfaces": {"portals": {
            "tag_series": ["portals/v*"], "paths": ["portals/"],
            "script": "infra/release-portals.sh",
            "rollback": "make rollback-portals VERSION=<tag>",
            "spacing_minutes": 30, "window": "always", "auto": True,
            "identity": "portals-release", "record": "tag",
        }}}) + "\n")
    _git(repo.parent, "init", "-q", "-b", "main", str(repo))
    _git(repo, "config", "user.email", "train@example.com")
    _git(repo, "config", "user.name", "Release Train")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "the caller")
    return repo


def _deferring(line):
    return f"#!/usr/bin/env bash\necho {json.dumps(line, ensure_ascii=False)}\n"


RELEASING = """#!/usr/bin/env bash
set -euo pipefail
git tag -a "portals/v1.4.0" -m "portals release of $RELEASE_SHA" "$RELEASE_SHA"
"""


def test_run_surface_still_returns_the_deferral_byte_for_byte(tmp_path):
    repo = _caller(tmp_path, _deferring(LINE))
    data = release_train.load(repo / ".github" / "bureau" / "release.json")
    entry = release_train.surfaces(data)["portals"]
    sha = _git(repo, "rev-parse", "HEAD")

    decision = release_train.run_surface(entry, repo_root=repo, sha=sha,
                                         out=lambda _l: None)

    assert decision == release_train.Decision(release_train.NO_OP, "deferred", LINE)
    assert decision.re_arm_at is None
    assert decision.receipt(PORTICO, "portals", sha) == (
        f"release-train: no-op {PORTICO} portals — {LINE}")
    record = release_decision.record(
        decision, repo=PORTICO, surface=entry, phase="release", sha=sha,
        head=sha, deployed=None, now=datetime(2026, 10, 13, 10, tzinfo=release_train.PT),
        env={})
    assert (record["act"], record["code"], record["reason"]) == (
        "no-op", "deferred", LINE)
    assert record["hand_act"].startswith(release_decision.DEFERRAL_PREFIX)


_GH_OK = """#!/usr/bin/env bash
cat > /dev/null
case "$2" in
  *statuses) echo '{}' ;;
  *) echo '{"id": 5235}' ;;
esac
"""


def _release_cli(repo, tmp_path, monkeypatch, capsys):
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    (binary / "gh").write_text(_GH_OK)
    (binary / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary}:{os.environ['PATH']}")
    monkeypatch.delenv(release_train.ENV_HOLD, raising=False)
    monkeypatch.setattr(release_train, "fetch_checks",
                        lambda _repo, _sha: release_train.read_checks(
                            [{"name": "ci", "status": "completed",
                              "conclusion": "success"}]))
    monkeypatch.setattr(release_train, "_now",
                        lambda: datetime(2026, 10, 13, 10, tzinfo=release_train.PT))
    # The publish and the Linear release are not this card's.
    monkeypatch.setattr(release_train.whats_new_release, "write",
                        lambda **_kw: {})
    monkeypatch.setattr(release_train.release_linear, "write",
                        lambda **_kw: None)
    code = release_train.main([
        "--repo", PORTICO, "--repo-root", str(repo),
        "--file", str(repo / ".github" / "bureau" / "release.json"),
        "release", "--sha", _git(repo, "rev-parse", "HEAD"),
        "--surface", "portals",
    ])
    return code, capsys.readouterr().out.splitlines()


def test_the_release_job_files_the_card_and_keeps_its_receipt_last(
        tmp_path, monkeypatch, capsys, fake, summary):
    repo = _caller(tmp_path, _deferring(LINE))
    code, lines = _release_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert len(warnings(lines, "Release deferred")) == 1
    assert len(blocks(summary)) == 1
    assert [c["title"] for c in fake.created] == [f"{PREFIX} — {REASON[:80]}"]
    assert lines[-1] == f"release-train: no-op {PORTICO} portals — {LINE}"


def test_the_release_job_closes_the_card_on_the_verified_tag(
        tmp_path, monkeypatch, capsys, fake, summary):
    ident = fake.add(f"{PREFIX} — {REASON[:80]}")
    repo = _caller(tmp_path, RELEASING)
    code, lines = _release_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert fake.comments == [(ident, "Released as portals/v1.4.0")]
    assert fake.moves == [(ident, "Done")]
    assert lines[-1].startswith(f"release-train: released {PORTICO} portals as portals/v1.4.0")


def test_a_linear_failure_leaves_the_release_jobs_return_code(
        tmp_path, monkeypatch, capsys, summary):
    monkeypatch.setattr(release_deferral, "linear_ops",
                        FakeLinear(fail=linear_ops.LinearError("budget spent")))
    repo = _caller(tmp_path, _deferring(LINE))
    code, lines = _release_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert len(warnings(lines, "Release deferred")) == 1
    not_filed = [l for l in lines if l.startswith("release-deferred: card not filed — ")]
    assert len(not_filed) == 1 and "budget spent" in not_filed[0]
    assert len(warnings(lines)) == 2
    assert lines[-1] == f"release-train: no-op {PORTICO} portals — {LINE}"


# --------------------------------------------------------------------------
# 3. A no-op the train made itself, and a deferral that re-arms, are quiet.
# --------------------------------------------------------------------------

@pytest.mark.parametrize("decision", [
    release_train.Decision(release_train.NO_OP, "window",
                           "outside the window 06:00-18:00 PT",
                           re_arm_at=datetime(2026, 10, 14, 6, tzinfo=release_train.PT)),
    release_train.Decision(release_train.NO_OP, "spacing",
                           "the newest tag is 4 minutes old",
                           re_arm_at=datetime(2026, 10, 13, 10, 26, tzinfo=release_train.PT)),
    deferred("deferred: another writer is mid-release — re-arm in 5 minutes",
             re_arm_at=datetime(2026, 10, 13, 10, 5, tzinfo=release_train.PT)),
], ids=["window", "spacing", "re-arm"])
def test_a_no_op_the_train_owns_is_quiet(decision, fake, summary):
    lines = report(decision)
    assert warnings(lines) == []
    assert blocks(summary) == []
    assert tagged(lines) == []
    assert fake.calls == []


# --------------------------------------------------------------------------
# 4. One card per repo and surface, however many laps defer.
# --------------------------------------------------------------------------

def test_three_deferrals_in_a_row_file_one_card_and_one_comment(fake, summary):
    first = tagged(report(deferred(LINE)))
    assert len(fake.created) == 1
    made = fake.created[0]
    ident = made["identifier"]
    assert made["title"] == f"{PREFIX} — {REASON[:80]}"
    assert made["labels"] == ("repo:portico", "no-code", "needs-human", "agent:ops")
    assert made["lane"] == "Green Light"
    assert made["repo_slug"] == "portico"
    assert LINE in made["description"] and SHA in made["description"]
    assert RUN_URL in made["description"]
    assert fake.comments == []          # no routing verdict, nothing at all
    assert first[1:] == [
        "release-deferred: open cards for portico portals — none",
        "release-deferred: surface-card check — none open on repo:portico",
        f'release-deferred: card {ident} created in Green Light — title '
        f'"{made["title"]}" — labels {", ".join(made["labels"])}',
    ]

    fake.calls.clear()
    second = tagged(report(deferred(LINE_NEXT_COMMIT)))
    assert fake.writes() == []
    assert [c[0] for c in fake.calls] == ["find_open_prefix"]
    assert second[1:] == [
        f"release-deferred: open cards for portico portals — {ident}",
        f"release-deferred: card {ident} already open — same reason",
    ]

    third = tagged(report(deferred(LINE_OTHER)))
    assert len(fake.created) == 1
    assert len(fake.comments) == 1
    assert fake.comments[0][0] == ident and LINE_OTHER in fake.comments[0][1]
    assert third[-1] == f"release-deferred: card {ident} commented — the reason changed"

    # The comment is the card's newest reason: the same line again is quiet.
    again = tagged(report(deferred(LINE_OTHER)))
    assert len(fake.comments) == 1
    assert again[-1] == f"release-deferred: card {ident} already open — same reason"


def test_two_open_cards_act_on_the_older_alone(fake, summary):
    newer = fake.add(f"{PREFIX} — second", created="2026-10-12T00:00:00.000Z",
                     description=f"Deferred line: {LINE}")
    older = fake.add(f"{PREFIX} — first", created="2026-10-11T00:00:00.000Z",
                     description=f"Deferred line: {LINE}")

    lines = tagged(report(deferred(LINE_OTHER)))
    assert lines[1] == (
        f"release-deferred: open cards for portico portals — {older}, {newer}")
    assert [c[0] for c in fake.comments] == [older]

    closed = tagged(report(released()))
    assert closed[0] == (
        f"release-deferred: open cards for portico portals — {older}, {newer}")
    assert fake.moves == [(older, "Done")]


# --------------------------------------------------------------------------
# 5. A deferral the surface's own train already filed a card for.
# --------------------------------------------------------------------------

@pytest.mark.parametrize("surface_prefix", ["RELEASE ROLLED BACK:", "RELEASE BROKEN:"])
@pytest.mark.parametrize("line", [ROLLED_BACK, HELD], ids=["rolled-back", "held"])
def test_an_open_surface_card_is_loud_and_files_nothing(surface_prefix, line,
                                                        fake, summary):
    hold = fake.add(f"{surface_prefix} dreadnought — 3f2a1bc put back after "
                    "migrate failed at 9c8d7e6", state="Hand-work",
                    created="2026-10-02T09:00:00.000Z")
    lines = report(deferred(line))

    assert len(warnings(lines, "Release deferred")) == 1
    assert len(warnings(lines)) == 1        # a decision, not a failure
    assert len(blocks(summary)) == 1
    assert tagged(lines)[0].startswith("release-deferred: portico portals at 3f2a1bc — ")
    assert fake.writes() == []
    assert tagged(lines)[-1] == (
        f"release-deferred: card not filed — {hold} (Hand-work) is open for "
        "this deferral")


def test_a_held_line_adds_no_comment_to_an_open_notice(fake, summary):
    notice = fake.add(f"{PREFIX} — {REASON[:80]}",
                      description=f"Deferred line: {LINE}")
    fake.add("RELEASE ROLLED BACK: dreadnought — 3f2a1bc put back after "
             "migrate failed at 9c8d7e6", created="2026-10-02T09:00:00.000Z")
    lines = tagged(report(deferred(HELD)))
    assert fake.writes() == []
    assert lines[1] == f"release-deferred: open cards for portico portals — {notice}"
    assert lines[-1].startswith("release-deferred: card not filed — ")


@pytest.mark.parametrize("setup", ["none", "Done", "Canceled", "Duplicate",
                                   "other-repo", "RELEASE HOLD:",
                                   "RELEASE UNCHECKED:"])
@pytest.mark.parametrize("line", [ROLLED_BACK, HELD], ids=["rolled-back", "held"])
def test_with_no_open_surface_card_the_deferral_files_its_notice(setup, line,
                                                                 fake, summary):
    title = "RELEASE ROLLED BACK: dreadnought — 3f2a1bc put back"
    if setup in ("Done", "Canceled", "Duplicate"):
        fake.add(title, state=setup, created="2026-10-02T09:00:00.000Z")
    elif setup == "other-repo":
        fake.add(title, repo="agent-bureau", created="2026-10-02T09:00:00.000Z")
    elif setup.startswith("RELEASE"):
        fake.add(f"{setup} dreadnought — drop table pending",
                 created="2026-10-02T09:00:00.000Z")
    lines = tagged(report(deferred(line)))
    assert len(fake.created) == 1
    assert fake.created[0]["title"].startswith(f"{PREFIX} — ")
    assert "release-deferred: surface-card check — none open on repo:portico" in lines


def test_the_surface_card_read_is_both_titles_back_to_their_day(fake, summary):
    assert release_deferral.SURFACE_CARD_PREFIXES == (
        "RELEASE ROLLED BACK:", "RELEASE BROKEN:")
    assert release_deferral.SURFACE_CARD_SINCE == datetime(2026, 10, 1, tzinfo=UTC)
    report(deferred(LINE))
    reads = [c for c in fake.calls if c[0] == "repo_cards_by_title_prefix"]
    assert reads == [
        ("repo_cards_by_title_prefix", p, "portico", release_deferral.SURFACE_CARD_SINCE)
        for p in release_deferral.SURFACE_CARD_PREFIXES]


# --------------------------------------------------------------------------
# 6. The fingerprint: numbers, times and commit ids aside.
# --------------------------------------------------------------------------

@pytest.mark.parametrize("a,b", [
    ("1 of 4 comment rows missing after the lap: d-portico-design-system",
     "3 of 4 comment rows missing after the lap: d-portico-design-system"),
    ("held since 2026-10-13T14:44:16Z: the documents arm is held",
     "held since 2026-10-13T16:02:51Z: the documents arm is held"),
    ("staged since 2026-10-13T14:44:16Z by run 38415883166: rows not yet compared",
     "staged since 2026-10-13T14:44:16Z by run 38420017745: rows not yet compared"),
    ("the documents arm gave up after 12m", "the documents arm gave up after 45m"),
    (LINE[len("deferred: "):], LINE_NEXT_COMMIT[len("deferred: "):]),
])
def test_a_reason_differing_only_in_a_number_a_time_or_a_commit_is_one(a, b):
    assert release_deferral.deferral_fingerprint(a) == \
        release_deferral.deferral_fingerprint(b)


@pytest.mark.parametrize("a,b", [
    ("refused d-portico-design-system", "refused d-portico-brand-guide"),
    ("refused d-2024-plan", "refused d-2025-plan"),
])
def test_two_documents_are_two_reasons(a, b):
    assert release_deferral.deferral_fingerprint(a) != \
        release_deferral.deferral_fingerprint(b)


def test_a_count_that_changed_adds_no_comment(fake, summary):
    ident = fake.add(f"{PREFIX} — 1 of 4", description=(
        "Deferred line: deferred: 1 of 4 comment rows missing after the lap: d-x"))
    lines = tagged(report(deferred(
        "deferred: 3 of 4 comment rows missing after the lap: d-x")))
    assert fake.writes() == []
    assert lines[-1] == f"release-deferred: card {ident} already open — same reason"


# --------------------------------------------------------------------------
# 6b. Linear's markdown escapes aside (DRE-7744).
#
# Linear stores a card's description as markdown and escapes it: DRE-7494's
# description, read back, says `/home/runner/\_work/…` where the train wrote
# `/home/runner/_work/…`. Its comments come back as written. On 2026-10-18
# the lap at 2bc36122 (portico run 39106743803) compared the escaped line
# with its own and commented "The reason changed" on a reason that differed
# only by its commit id.
# --------------------------------------------------------------------------

#: The reason both of DRE-7494's laps share, around its commit and status words.
_DRE_7494 = (
    "deferred: portals at {sha} — the document half is unproven for at least "
    "one account (engine: {engine}); dreadnought next: bash "
    "/home/runner/{work}/portico/portico/infra/scripts/republish-app-doc.sh "
    "portico. A document refused by name is republished once by hand from its "
    "stored original (DRE-5296); one held because its rows did not survive is "
    "cleared by a person, after looking, with the re-ingest tool's "
    "`--clear-hold <docId>` (DRE-5297). No tag.")
_COMPLETE = "everybite=complete dreadnought=complete-reingest-blocked"
_CURRENT = "everybite=documents-current dreadnought=documents-unproven"
#: DRE-7494's description as Linear returns it: the line at 96f691d7, escaped.
DRE_7494_DESCRIPTION = (
    "Deferred line: "
    + _DRE_7494.format(sha="96f691d7", engine=_COMPLETE, work="\\_work")
    + "\nCommit: 96f691d709bcedb3be1cec1c28438af56f925f22\n"
    "Run: [https://github.com/dreadnought-foundry/portico/actions/runs/"
    "39100946445](<https://github.com/dreadnought-foundry/portico/actions/"
    "runs/39100946445>)\n\n"
    "Read the reason, run the tool it names, and the next lap releases.\n\n"
    "The release train closes this card itself on the next verified tag.")
#: The lap at 2bc36122 (run 39106743803): the same reason, unescaped.
DRE_7494_SAME = _DRE_7494.format(sha="2bc36122", engine=_COMPLETE, work="_work")
#: The lap at 2bc36122 (run 39117685490): the status words changed.
DRE_7494_CHANGED = _DRE_7494.format(sha="2bc36122", engine=_CURRENT, work="_work")


def test_an_escaped_description_is_the_same_reason(fake, summary):
    ident = fake.add(f"{PREFIX} — the document half is unproven",
                     description=DRE_7494_DESCRIPTION)
    lines = tagged(report(deferred(DRE_7494_SAME)))
    assert fake.writes() == []
    assert lines[-1] == f"release-deferred: card {ident} already open — same reason"


def test_changed_status_words_still_comment_on_an_escaped_description(
        fake, summary):
    ident = fake.add(f"{PREFIX} — the document half is unproven",
                     description=DRE_7494_DESCRIPTION)
    lines = tagged(report(deferred(DRE_7494_CHANGED)))
    assert fake.comments and fake.comments[0][0] == ident
    assert DRE_7494_CHANGED in fake.comments[0][1]
    assert lines[-1] == f"release-deferred: card {ident} commented — the reason changed"


# Linear escapes a description the way prosemirror-markdown does: `\`, `` ` ``,
# `*`, `_`, `~`, `[` and `]` wherever they stand (an `_` between two word
# characters is left alone), and `#`, `+`, `-`, `>` and a numbered list's `.`
# only at the start of a line or a table cell. A survey of 1,000 descriptions
# on 2026-10-20 found `~`, `*`, `[`, `]`, `_`, `#` and `.` escaped and nothing
# else. The line-start escapes never reach a reason: the row it is read off
# opens with `Deferred line: `. The seven a reason can carry are below.
@pytest.mark.parametrize("raw,stored", [
    ("bash /home/runner/_work/portico/x.sh", "bash /home/runner/\\_work/portico/x.sh"),
    ("refused *.pdf uploads", "refused \\*.pdf uploads"),
    ("the arm waited ~100 s", "the arm waited \\~100 s"),
    ("psycopg[binary] missing", "psycopg\\[binary\\] missing"),
    ("a lone ` in the name", "a lone \\` in the name"),
    ("C:\\docs is not a path", "C:\\\\docs is not a path"),
    ("see a\\_b path", "see a\\\\\\_b path"),
], ids=["underscore", "asterisk", "tilde", "brackets", "backtick", "backslash",
        "backslash-before-punctuation"])
def test_each_character_linear_escapes_is_the_same_reason(raw, stored, fake,
                                                         summary):
    ident = fake.add(f"{PREFIX} — x",
                     description=f"Deferred line: deferred: {stored}")
    lines = tagged(report(deferred(f"deferred: {raw}")))
    assert fake.writes() == []
    assert lines[-1] == f"release-deferred: card {ident} already open — same reason"


def test_a_comment_carrying_the_reason_as_written_is_still_the_same_reason(
        fake, summary):
    # A comment is stored as written: the lap after a comment matches it.
    ident = fake.add(f"{PREFIX} — the document half is unproven",
                     description=DRE_7494_DESCRIPTION,
                     comments=[f"The reason changed.\n\nDeferred line: "
                               f"{DRE_7494_CHANGED}"])
    lines = tagged(report(deferred(DRE_7494_CHANGED.replace("2bc36122",
                                                            "5e4d3c2b"))))
    assert fake.writes() == []
    assert lines[-1] == f"release-deferred: card {ident} already open — same reason"


#: A reason with literal backslashes before punctuation and before a letter.
_BACKSLASHED = "deferred: at {sha} see C:\\a\\_b\\[x] path"
#: That reason at 96f691d7 as Linear stores a description: every `\`, `_`,
#: `[` and `]` escaped.
_BACKSLASHED_STORED = "deferred: at 96f691d7 see C:\\\\a\\\\\\_b\\\\\\[x\\] path"


@pytest.mark.parametrize("where", ["description", "comment"])
def test_a_backslash_before_punctuation_is_the_same_reason(where, fake,
                                                           summary):
    # The description comes back escaped, a comment as written: the next
    # lap matches whichever the card recorded last.
    comments = [] if where == "description" else [
        "The reason changed.\n\nDeferred line: "
        + _BACKSLASHED.format(sha="96f691d7")]
    ident = fake.add(f"{PREFIX} — x",
                     description=f"Deferred line: {_BACKSLASHED_STORED}",
                     comments=comments)
    lines = tagged(report(deferred(_BACKSLASHED.format(sha="2bc36122"))))
    assert fake.writes() == []
    assert lines[-1] == f"release-deferred: card {ident} already open — same reason"


# --------------------------------------------------------------------------
# 7. The next verified tag closes the card, wherever it sits.
# --------------------------------------------------------------------------

@pytest.mark.parametrize("lane", ["Green Light", "Hand-work"])
def test_a_verified_tag_closes_the_open_card(lane, fake, summary):
    ident = fake.add(f"{PREFIX} — {REASON[:80]}", state=lane)
    lines = report(released("portals/v1.4.0"))
    assert tagged(lines) == [
        f"release-deferred: open cards for portico portals — {ident}",
        f"release-deferred: card {ident} closed — Released as portals/v1.4.0",
    ]
    assert fake.comments == [(ident, "Released as portals/v1.4.0")]
    assert fake.moves == [(ident, "Done")]
    assert warnings(lines) == [] and blocks(summary) == []


def test_a_verified_tag_with_no_open_card_writes_nothing(fake, summary):
    lines = report(released())
    assert tagged(lines) == ["release-deferred: open cards for portico portals — none"]
    assert fake.writes() == []
    assert [c[0] for c in fake.calls] == ["find_open_prefix"]


# --------------------------------------------------------------------------
# 8. A card that cannot be filed says so once, and changes nothing else.
# --------------------------------------------------------------------------

def test_a_linear_exception_is_one_warning_and_one_line(monkeypatch, summary):
    monkeypatch.setattr(release_deferral, "linear_ops",
                        FakeLinear(fail=RuntimeError("Linear answered 500")))
    lines = report(deferred(LINE))
    assert len(warnings(lines, "Release deferred")) == 1
    assert len(warnings(lines)) == 2
    not_filed = [l for l in tagged(lines) if l.startswith("release-deferred: card not filed — ")]
    assert len(not_filed) == 1 and "Linear answered 500" in not_filed[0]


def test_a_repository_the_map_does_not_name_files_nothing(fake, summary):
    lines = report(deferred(LINE), repo="someone-else/elsewhere")
    assert fake.calls == []
    assert len(warnings(lines, "Release deferred")) == 1
    assert len(warnings(lines)) == 2
    not_filed = [l for l in tagged(lines) if l.startswith("release-deferred: card not filed — ")]
    assert len(not_filed) == 1 and "someone-else/elsewhere" in not_filed[0]


def test_the_repo_is_the_maps_key():
    assert release_deferral.repo_key(PORTICO) == "portico"
    assert release_deferral.repo_key("EveryBite/atlas") == "atlas"
    assert release_deferral.repo_key("someone-else/elsewhere") is None


# --------------------------------------------------------------------------
# 9. The declarations that ride with the site.
# --------------------------------------------------------------------------

def test_the_log_tag_is_declared_where_a_proof_reads_it():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
    entry = next(e for e in doc["log_lines"] if e["tag"] == "release-deferred:")
    assert entry["printed_by"] == "scripts/release_deferral.py"
    assert entry["constant"] == "TAG"


def test_the_green_light_arrival_is_declared_at_the_site():
    contract = json.loads((ROOT / "config" / "lane-contract.json").read_text())
    green = next(l for l in contract["lanes"] if l["name"] == "Green Light")
    records = [r for r in green["clauses"]["entrance"]["arrivals"]
               if r["kind"] == "deferred-release"]
    assert len(records) == 1
    record = records[0]
    assert record["writer"] == "release-train.yml"
    assert record["where"] == "release_deferral.py#file_deferral"
    assert record["card"] == "DRE-5235"
    for word in ("release deferred", "repo:<repo>", "no-code", "needs-human",
                 "agent:ops"):
        assert word in record["evidence"], word


def test_the_standard_and_the_document_say_the_train_files_the_card():
    standard = " ".join((ROOT / "standards" / "release-train.md").read_text().split())
    rendered = " ".join(release_train.render_markdown().split())
    for text in (standard, rendered):
        assert "RELEASE ROLLED BACK:" in text and "RELEASE BROKEN:" in text
        assert "Released as <tag>" in text
        assert "`## Deferred`" in text


def test_the_document_names_no_roster_file():
    # The train's document describes no roster sweep (DRE-6025's guard in
    # tests/test_fleet_default_window.py), so it never names the map's file.
    assert "repo-map.json" not in release_train.render_markdown()


def test_the_card_filed_held_has_its_row_in_the_hold_registry():
    import hold
    doc = json.loads((ROOT / "config" / "holds.json").read_text())
    sites = [s for s in hold.discover() if s.file == "scripts/release_deferral.py"]
    # The card filed held, and (DRE-11538) the hold a turn to a hand card
    # puts on, in `file_deferral`.
    assert [s.scope for s in sites] == ["<module>", "file_deferral"]
    rows = [r for r in doc["sites"] if hold.row_matches(r, sites[0])]
    assert len(rows) == 1
    assert [e["reason"] for e in rows[0]["reasons"]] == ["manual"]
    assert [p for p in hold.problems() if "release_deferral" in p] == []


def test_both_card_comments_are_declared_not_composed():
    import check_act_receipts
    sites = [s for s in check_act_receipts.sites()
             if s.path == "scripts/release_deferral.py"]
    assert len(sites) == 2
    declared = check_act_receipts.declarations()
    for site in sites:
        rows = [d for d in declared if check_act_receipts._matches(d, site)]
        assert [d["kind"] for d in rows] == ["not-an-act"], site.line
    assert [p for p in check_act_receipts.problems()
            if "release_deferral" in p] == []


# --------------------------------------------------------------------------
# 10. A lap that reads the surface current closes the card when its newest
#     tag released the deferred commit (DRE-7900).
#
# DRE-7897's shape, 2026-10-24: the console deferred at d1f0476 and filed its
# card; the CEO ran `make deploy-console`, which cut
# `agent-bureau-console-v1.6.599` at a commit containing d1f0476 by hand; the
# next lap read the console current, so no `Release console` job ran, and the
# card sat in Green Light until the operator closed it.
# --------------------------------------------------------------------------

AGENT_BUREAU = "dreadnought-foundry/agent-bureau"
CONSOLE_PREFIX = "agent-bureau: console release deferred"
CONSOLE_TITLE = (f"{CONSOLE_PREFIX} — infra changed since "
                 "agent-bureau-console-v1.6.598 — run make deploy-console")
CONSOLE_LINE = ("deferred: infra changed since agent-bureau-console-v1.6.598 "
                "— run make deploy-console")
CONSOLE_RUN = "https://github.com/dreadnought-foundry/agent-bureau/actions/runs/40129148962"


def _console(tmp_path):
    """agent-bureau's console surface: tagged v1.6.598, then a commit `A`
    under `infra/` — the one the deferral recorded — and a later commit `B`."""
    repo = tmp_path / "agent-bureau"
    for folder in ("console", "infra", ".github/bureau"):
        (repo / folder).mkdir(parents=True)
    (repo / "console" / "app.txt").write_text("v1\n")
    (repo / "infra" / "stack.txt").write_text("v1\n")
    (repo / "infra" / "deploy-console.sh").write_text("#!/usr/bin/env bash\n")
    (repo / "infra" / "deploy-console.sh").chmod(0o755)
    (repo / ".github" / "bureau" / "release.json").write_text(json.dumps({
        "surfaces": {"console": {
            "tag_series": ["agent-bureau-console-v*"],
            "paths": ["console/", "infra/"],
            "script": "infra/deploy-console.sh",
            "rollback": "make rollback-console VERSION=<tag>",
            "spacing_minutes": 0, "window": "always", "auto": True,
            "identity": "console-release", "record": "tag",
        }}}) + "\n")
    _git(repo.parent, "init", "-q", "-b", "main", str(repo))
    _git(repo, "config", "user.email", "train@example.com")
    _git(repo, "config", "user.name", "Release Train")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "the console")
    _tag(repo, "agent-bureau-console-v1.6.598", "2026-10-24T10:00:00-07:00")
    return repo


def _tag(repo, name, when="2026-10-24T14:42:00-07:00"):
    """An annotated tag, dated: the newest tag is read by its date, and two
    tags cut in the same second would sort either way."""
    subprocess.run(["git", "-C", str(repo), "tag", "-a", name, "-m", name],
                   check=True, capture_output=True,
                   env={**os.environ, "GIT_COMMITTER_DATE": when})


def _change(repo, path, text, message):
    (repo / path).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


def _console_card(fake, commit, *, comments=()):
    return fake.add(CONSOLE_TITLE, repo="agent-bureau",
                    description=release_deferral.body(CONSOLE_LINE, commit,
                                                      CONSOLE_RUN),
                    comments=comments)


def _plan_cli(repo, tmp_path, monkeypatch, capsys):
    """One plan lap, the way the workflow's `Decide every surface` step runs
    it, with `gh` faked so the decision record posts nowhere."""
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    (binary / "gh").write_text(_GH_OK)
    (binary / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary}:{os.environ['PATH']}")
    monkeypatch.delenv(release_train.ENV_HOLD, raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github_output"))
    monkeypatch.setattr(release_train, "_now",
                        lambda: datetime(2026, 10, 24, 14, 42, tzinfo=release_train.PT))
    code = release_train.main([
        "--repo", AGENT_BUREAU, "--repo-root", str(repo),
        "--file", str(repo / ".github" / "bureau" / "release.json"),
        "plan", "--head", _git(repo, "rev-parse", "HEAD"),
    ])
    return code, capsys.readouterr().out.splitlines()


CURRENT_RECEIPT = (f"release-train: no-op {AGENT_BUREAU} console — console reads "
                   "current: nothing under console/, infra/ has changed since "
                   "its newest tag")


def test_a_hand_cut_tag_that_released_the_deferred_commit_closes_the_card(
        tmp_path, monkeypatch, capsys, fake, summary):
    """The replay: DRE-7897, closed by the lap that read the console current."""
    repo = _console(tmp_path)
    deferred_at = _change(repo, "infra/stack.txt", "v2\n", "A: infra changed")
    _change(repo, "console/app.txt", "v2\n", "B: the hand release's commit")
    _tag(repo, "agent-bureau-console-v1.6.599")
    ident = _console_card(fake, deferred_at)

    code, lines = _plan_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert fake.comments == [(ident, "Released as agent-bureau-console-v1.6.599")]
    assert fake.moves == [(ident, "Done")]
    assert (f"release-deferred: card {ident} closed — Released as "
            "agent-bureau-console-v1.6.599") in lines
    assert warnings(lines) == []
    # The receipt is what it was, and still the surface's last line.
    assert lines[-1] == CURRENT_RECEIPT


def test_a_current_lap_at_the_tag_the_deferral_named_leaves_the_card_open(
        tmp_path, monkeypatch, capsys, fake, summary):
    """Must not: the newest tag is still v1.6.598, whose commit does not
    contain `A`. The lap reads current (nothing under the paths changed), and
    the card stays open — no comment, no state write."""
    repo = _console(tmp_path)
    outside = _change(repo, "README.md", "notes\n", "A: outside the paths")
    ident = _console_card(fake, outside)

    code, lines = _plan_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert lines[-1] == CURRENT_RECEIPT
    assert fake.writes() == []
    assert fake.card(ident)["state"] == "Green Light"
    assert warnings(lines) == []
    # The card was read, and the lap says why it stays.
    assert tagged(lines) == [
        f"release-deferred: open cards for agent-bureau console — {ident}",
        f"release-deferred: card {ident} left open — "
        f"agent-bureau-console-v1.6.598 does not contain {outside[:7]}",
    ]


def test_the_newest_commit_the_card_records_is_the_one_read(
        tmp_path, monkeypatch, capsys, fake, summary):
    """A later "The reason changed" comment carries a newer `Commit:`; the
    tag contains the description's commit but not that one, so it stays open."""
    repo = _console(tmp_path)
    first = _change(repo, "infra/stack.txt", "v2\n", "A: infra changed")
    _tag(repo, "agent-bureau-console-v1.6.599")
    # A commit the tag does not contain, on a branch the head is not on.
    _git(repo, "checkout", "-qb", "elsewhere")
    later = _change(repo, "infra/stack.txt", "v3\n", "C: the newer deferral")
    _git(repo, "checkout", "-q", "main")
    ident = _console_card(fake, first, comments=[
        f"The reason changed.\n\n{release_deferral._facts(CONSOLE_LINE, later, CONSOLE_RUN)}"])

    code, lines = _plan_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0 and lines[-1] == CURRENT_RECEIPT
    assert fake.writes() == []
    assert fake.card(ident)["state"] == "Green Light"
    assert (f"release-deferred: card {ident} left open — "
            f"agent-bureau-console-v1.6.599 does not contain {later[:7]}") in lines


def test_a_current_lap_with_no_open_card_writes_nothing(
        tmp_path, monkeypatch, capsys, fake, summary):
    repo = _console(tmp_path)
    _change(repo, "infra/stack.txt", "v2\n", "A")
    _tag(repo, "agent-bureau-console-v1.6.599")

    code, lines = _plan_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0 and lines[-1] == CURRENT_RECEIPT
    assert fake.writes() == []
    # The one read the close path already makes, once for the one surface.
    assert fake.calls == [("find_open_prefix", CONSOLE_PREFIX)]
    assert warnings(lines) == []


def _no_key(monkeypatch):
    """The real `linear_ops`, inside Actions, with no key: a `KeyError`."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    monkeypatch.delenv(linear_ops.FALLBACK_ENV, raising=False)


@pytest.mark.parametrize("failure", ["linear-error", "no-key"])
def test_a_close_that_fails_leaves_the_plans_code_and_receipt(
        failure, tmp_path, monkeypatch, capsys, summary):
    if failure == "no-key":
        _no_key(monkeypatch)
        why = "LINEAR_API_KEY"
    else:
        monkeypatch.setattr(release_deferral, "linear_ops",
                            FakeLinear(fail=linear_ops.LinearError("budget spent")))
        why = "budget spent"
    repo = _console(tmp_path)
    _change(repo, "infra/stack.txt", "v2\n", "A")
    _tag(repo, "agent-bureau-console-v1.6.599")

    code, lines = _plan_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert lines[-1] == CURRENT_RECEIPT
    assert len(warnings(lines)) == 1
    assert len(warnings(lines, "Release deferred card not closed")) == 1
    not_closed = [l for l in lines
                  if l.startswith("release-deferred: card not closed — ")]
    assert len(not_closed) == 1 and why in not_closed[0]


def test_a_lap_that_reads_no_surface_current_reads_no_card(fake, summary):
    """Only a `current` lap looks: every other no-op is quiet, as before."""
    for decision in (deferred("deferred: a reason — re-arm in 5 minutes",
                              re_arm_at=datetime(2026, 10, 24, 15, tzinfo=release_train.PT)),
                     release_train.Decision(release_train.NO_OP, "auto-false",
                                            "console is `auto: false`")):
        lines: list[str] = []
        release_deferral.report_current(
            decision, repo=AGENT_BUREAU, surface="console",
            tag="agent-bureau-console-v1.6.599", released=lambda _sha: True,
            warning=release_train._warning, out=lines.append)
        assert lines == []
    assert fake.calls == []


def test_the_shared_current_code_is_the_trains():
    reason = release_train.current_reason(
        release_train.surface("console", {"tag_series": ["x-v*"]}))
    decision = release_train.decide(
        release_train.surface("console", {"tag_series": ["x-v*"],
                                          "script": "s.sh", "auto": True}),
        datetime(2026, 10, 24, 14, tzinfo=release_train.PT), None, "current",
        True, None)
    assert decision.code == release_deferral.CURRENT_CODE
    assert decision.reason == reason


def test_the_workflow_passes_the_linear_key_to_the_plan_step_and_nothing_else():
    """On a `current` lap the `Release <surface>` job is skipped, so the plan
    step is the only one that runs: it carries the key, and no other secret."""
    import re
    import yaml
    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "release-train.yml")
                         .read_text(encoding="utf-8"))
    plan_job = doc["jobs"]["plan"]
    decide = next(s for s in plan_job["steps"] if s.get("id") == "plan")
    assert "release_train.py" in decide["run"] and " plan " in decide["run"]
    assert decide["env"]["LINEAR_API_KEY"] == "${{ secrets.LINEAR_API_KEY }}"
    named = set(re.findall(r"secrets\.([A-Z_]+)", yaml.dump(decide)))
    assert named == {"LINEAR_API_KEY"}
    # The rest of the plan job names only the worker App pair, for the
    # sandbox read token's mint (DRE-9832): the id as the job's presence
    # mirror, the key in that mint's inputs and nowhere else.
    others = [s for s in plan_job["steps"] if s is not decide]
    named = set(re.findall(r"secrets\.([A-Z_]+)",
                           yaml.dump([plan_job.get("env"), others])))
    assert named == {"BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"}
    (mint,) = [s for s in others if "BUREAU_APP_PRIVATE_KEY" in yaml.dump(s)]
    assert mint["id"] == "sandbox_app"


def test_the_card_and_the_document_say_a_hand_cut_tag_closes_it():
    text = release_deferral.body(CONSOLE_LINE, SHA, CONSOLE_RUN)
    assert "The release train closes this card itself on the next verified tag" in text
    assert "a tag cut by hand" in text
    rendered = release_train.render_markdown()
    section = rendered.split("\n## A deferral is loud, and owes one card\n")[1]
    section = " ".join(section.split("\n## ")[0].split())
    assert "`current`" in section and "released the deferred commit" in section
    on_disk = (ROOT / "docs" / "release-train.md").read_text(encoding="utf-8")
    assert on_disk == release_train.render_markdown()


# --------------------------------------------------------------------------
# 11. An infrastructure deferral on a surface that declares `infra` deploys
#     itself (DRE-10151): its card tells no one to deploy by hand and holds
#     no one. Every other deferral is filed exactly as before.
# --------------------------------------------------------------------------

INFRA_LINE = ("deferred: infrastructure-changed: PortalsStack would update 2 "
              "resources at 3f2a1bc — run deploy.sh")
INFRA_REASON = INFRA_LINE[len("deferred: "):]


def report_infra(decision, *, infra, repo=PORTICO, surface="portals", sha=SHA):
    lines: list[str] = []
    release_deferral.report(decision, repo=repo, surface=surface, sha=sha,
                            warning=release_train._warning,
                            step_summary=release_train._step_summary,
                            out=lines.append, infra=infra)
    return lines


def test_the_infra_labels_are_declared_beside_the_unchanged_card_labels():
    assert release_deferral.CARD_LABELS == (
        linear_ops.NO_CODE_LABEL, "needs-human", "agent:ops")
    assert release_deferral.INFRA_CARD_LABELS == (linear_ops.NO_CODE_LABEL, "agent:ops")
    assert "needs-human" not in release_deferral.INFRA_CARD_LABELS
    assert release_deferral.INFRA_OPENER == "deferred: infrastructure-changed:"


def test_the_infra_keyword_defaults_off_on_both_entry_points():
    import inspect
    for fn in (release_deferral.report, release_deferral.file_deferral):
        param = inspect.signature(fn).parameters["infra"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is False


def test_an_infra_deferral_on_an_infra_surface_files_a_card_nobody_finishes(
        fake, summary):
    lines = report_infra(deferred(INFRA_LINE), infra=True)

    assert len(fake.created) == 1, lines
    card = fake.created[0]
    assert card["labels"] == ("repo:portico", "no-code", "agent:ops")
    assert "needs-human" not in card["labels"]
    assert card["lane"] == "Green Light"
    assert card["description"] == release_deferral.infra_body(INFRA_LINE, SHA, RUN_URL)
    created = [l for l in tagged(lines) if " created in " in l]
    assert created and "needs-human" not in created[0], lines


def test_the_infra_body_says_it_deploys_itself_and_sends_no_one_to_deploy():
    text = release_deferral.infra_body(INFRA_LINE, SHA, RUN_URL)

    assert text.startswith(release_deferral._facts(INFRA_LINE, SHA, RUN_URL) + "\n\n")
    assert "deploys itself from GitHub Actions" in text
    assert "No one should run a hand deploy for it" in text
    assert "same stacks the automatic deploy is changing" in text
    assert release_deferral.INFRA_STOPS in text and "CEO" in text
    assert release_deferral.HAND_TOOL not in text
    assert "run the tool it names" not in text
    # The closing sentence is body()'s own.
    assert text.endswith(release_deferral.body(INFRA_LINE, SHA, RUN_URL)
                         .split("\n\n")[-1])
    # The ordinary body still carries the instruction, word for word.
    assert ("Read the reason, run the tool it names, and the next lap releases."
            in release_deferral.body(INFRA_LINE, SHA, RUN_URL))


@pytest.mark.parametrize("line,infra", [
    (INFRA_LINE, False),
    (LINE, True),
    (LINE, False),
], ids=["infra-line-no-infra-surface", "other-opener-infra-surface",
        "other-opener-no-infra-surface"])
def test_every_other_deferral_is_filed_exactly_as_before(line, infra, fake, summary):
    report_infra(deferred(line), infra=infra)

    assert len(fake.created) == 1
    card = fake.created[0]
    assert card["labels"] == ("repo:portico", *release_deferral.CARD_LABELS)
    assert card["description"] == release_deferral.body(line, SHA, RUN_URL)


def test_the_release_job_files_the_infra_card_for_a_surface_declaring_infra(
        tmp_path, monkeypatch, capsys, fake, summary):
    """The train reads `infra` off the surface's release.json entry and hands
    it to `report`; the deploy it starts is stubbed here, never run."""
    repo = _caller(tmp_path, _deferring(INFRA_LINE))
    data_path = repo / ".github" / "bureau" / "release.json"
    data = json.loads(data_path.read_text())
    data["surfaces"]["portals"]["infra"] = {"script": "infra/release-portals.sh"}
    data_path.write_text(json.dumps(data) + "\n")
    _git(repo, "commit", "-qam", "declare infra")
    monkeypatch.setattr(release_train, "linear_ops", fake)
    started: list[tuple] = []
    monkeypatch.setattr(release_train, "dispatch_infra_deploy",
                        lambda *a, **kw: started.append((a, kw)) or "https://x/runs/1")
    import infra_deploy
    monkeypatch.setattr(infra_deploy, "read_runs", lambda *_a: [])

    code, lines = _release_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    assert [c["labels"] for c in fake.created] == [
        ("repo:portico", "no-code", "agent:ops")]
    assert len(started) == 1
    assert lines[-1] == f"release-train: no-op {PORTICO} portals — {INFRA_LINE}"


def test_a_failed_infra_dispatch_leaves_the_release_jobs_return_code(
        tmp_path, monkeypatch, capsys, fake, summary):
    repo = _caller(tmp_path, _deferring(INFRA_LINE))
    data_path = repo / ".github" / "bureau" / "release.json"
    data = json.loads(data_path.read_text())
    data["surfaces"]["portals"]["infra"] = {"script": "infra/release-portals.sh"}
    data_path.write_text(json.dumps(data) + "\n")
    _git(repo, "commit", "-qam", "declare infra")
    monkeypatch.setattr(release_train, "linear_ops", fake)

    def refused(*_a, **_kw):
        raise RuntimeError("HTTP 403: Resource not accessible by integration")
    monkeypatch.setattr(release_train, "dispatch_infra_deploy", refused)
    import infra_deploy
    monkeypatch.setattr(infra_deploy, "read_runs", lambda *_a: [])

    code, lines = _release_cli(repo, tmp_path, monkeypatch, capsys)

    assert code == 0
    not_started = [l for l in lines
                   if l.startswith("release-train: [portals] infra deploy not started — ")]
    assert len(not_started) == 1, lines
    assert "caller stub lacks actions: write" in not_started[0]
    assert len(warnings(lines, "Infra deploy not started")) == 1
    assert lines[-1] == f"release-train: no-op {PORTICO} portals — {INFRA_LINE}"


def test_the_infra_body_says_what_stops_the_deploy_and_names_no_surfaces_tool():
    """DRE-11538: a delete is not the only stop, and `deploy.sh` is one
    surface's tool. The words after the facts name neither."""
    line = ("deferred: infrastructure-changed: ConsoleStack would update 2 "
            "resources at 3f2a1bc")
    text = release_deferral.infra_body(line, SHA, RUN_URL)
    words = text[len(release_deferral._facts(line, SHA, RUN_URL)):]

    assert release_deferral.INFRA_STOPS in words
    assert ("No one should run a hand deploy for it, because that would change "
            "the same stacks the automatic deploy is changing.") in words
    assert "Only a delete" not in text
    assert "deploy.sh" not in text


def test_infra_stops_names_a_replacement_and_the_failed_comment():
    stops = release_deferral.INFRA_STOPS
    assert stops == (
        "A delete, or a replacement that is not routine, stops it, and then the "
        "CEO is asked on a card of its own. When the deploy fails, or the "
        "surface's own deploy script refuses the release before applying "
        "anything, a comment on this card opening `❌ infra-deploy-failed:` says "
        "what failed and who acts next, which may be a person deploying it by "
        "hand.")
    import infra_deploy
    assert f"`{infra_deploy.FAILED_OPENER}`" in stops
    assert "deploy.sh" not in stops and "Only a delete" not in stops


# --------------------------------------------------------------------------
# 12. An open card follows its newest line (DRE-11538). On a surface that
#     declares `infra`, a changed reason that changes the card's kind — a
#     hand card meeting a routed line, or an automatic card meeting a hand
#     line — turns the card: its labels and description become those of a
#     card newly filed for the line, and the one "The reason changed"
#     comment says which way it turned.
# --------------------------------------------------------------------------

#: A routed line at a later commit, a reason no open card records.
ROUTED_LINE = ("deferred: infrastructure-changed: PortalsStack would update 3 "
               "resources and add a grant at 9c8d7e6")
#: A hand line on the same surface: a stack only a person can create.
HAND_LINE = "deferred: portals at 9c8d7e6 — EdgeStack would be created"
OLD_SHA = "1" * 40
OLD_URL = "https://github.com/dreadnought-foundry/portico/actions/runs/1"
OLD_INFRA_LINE = ("deferred: infrastructure-changed: PortalsStack would update "
                  "1 resource at 1111111 — the bucket policy")

TO_AUTOMATIC = "This card now deploys itself:"
TO_HAND = "This card now needs a person:"


@pytest.fixture
def holds(monkeypatch):
    """`hold.apply` and `hold.lift` as `release_deferral` calls them, recorded
    instead of reaching Linear."""
    import hold
    made: list[tuple] = []
    monkeypatch.setattr(hold, "apply",
                        lambda card, reason, at, by: made.append(
                            ("apply", card, reason, at, by)))
    monkeypatch.setattr(hold, "lift",
                        lambda card, because, by, *, reason=None: made.append(
                            ("lift", card, because, by, reason)))
    return made


def _file(line, *, infra):
    lines: list[str] = []
    release_deferral.file_deferral(repo="portico", surface="portals", line=line,
                                   sha=SHA, url=RUN_URL, out=lines.append,
                                   infra=infra)
    return lines


def _hand_card(fake):
    return fake.add(f"{PREFIX} — the documents arm refused",
                    description=release_deferral.body(LINE, OLD_SHA, OLD_URL))


def _automatic_card(fake):
    return fake.add(f"{PREFIX} — infrastructure-changed",
                    description=release_deferral.infra_body(OLD_INFRA_LINE,
                                                            OLD_SHA, OLD_URL))


def _paragraphs(text):
    return text.split("\n\n")


def test_the_started_opener_is_the_trains_own():
    assert release_deferral.INFRA_STARTED == release_train.INFRA_STARTED_OPENER


def test_a_routed_line_turns_an_open_hand_card_automatic(fake, holds):
    ident = _hand_card(fake)

    lines = _file(ROUTED_LINE, infra=True)

    assert fake.created == []
    assert [c[0] for c in fake.writes()] == ["set_description", "cmd_comment"]
    assert len(fake.comments) == 1
    card, comment = fake.comments[0]
    assert card == ident
    assert comment.startswith("The reason changed.\n\n"
                              + release_deferral._facts(ROUTED_LINE, SHA, RUN_URL))
    turned = [p for p in _paragraphs(comment) if p.startswith(TO_AUTOMATIC)]
    assert len(turned) == 1, comment
    assert "starts the deploy at this commit" in turned[0]
    assert "no one should run a hand deploy" in turned[0]
    assert TO_HAND not in comment
    assert fake.descriptions == [
        (ident, release_deferral.infra_body(ROUTED_LINE, SHA, RUN_URL))]
    import hold
    assert holds == [("lift", ident, hold.DEFERRAL_ROUTED,
                      release_deferral.HOLD_BY, "manual")]
    # The facts the next lap reads back are the newest line and commit.
    after = {**fake._node(fake.card(ident))}
    assert release_deferral.last_line(after) == ROUTED_LINE
    assert release_deferral.last_commit(after) == SHA
    assert any("turned automatic" in l for l in tagged(lines)), lines


def test_a_hand_line_turns_an_open_automatic_card_into_a_hand_card(fake, holds):
    ident = _automatic_card(fake)

    lines = _file(HAND_LINE, infra=True)

    assert fake.created == []
    assert [c[0] for c in fake.writes()] == ["set_description", "cmd_comment"]
    assert len(fake.comments) == 1
    card, comment = fake.comments[0]
    assert card == ident
    assert comment.startswith("The reason changed.\n\n"
                              + release_deferral._facts(HAND_LINE, SHA, RUN_URL))
    turned = [p for p in _paragraphs(comment) if p.startswith(TO_HAND)]
    assert len(turned) == 1, comment
    assert "🚀 infra-deploy-started:" in turned[0]
    assert "deployed by hand" in turned[0]
    assert "has not ended" in turned[0]
    assert TO_AUTOMATIC not in comment
    assert fake.descriptions == [
        (ident, release_deferral.body(HAND_LINE, SHA, RUN_URL))]
    assert holds == [("apply", ident, "manual", None, release_deferral.HOLD_BY)]
    assert any("turned to a person" in l for l in tagged(lines)), lines


def test_the_hold_is_written_before_the_description_and_the_comment(
        fake, monkeypatch):
    """The comment is the line's record: written last, so a write that fails
    before it leaves the next lap reading the old line and turning again."""
    import hold
    ident = _automatic_card(fake)
    order: list[str] = []
    monkeypatch.setattr(hold, "apply",
                        lambda *a, **kw: order.append("hold"))
    real_set, real_comment = fake.set_description, fake.cmd_comment
    monkeypatch.setattr(fake, "set_description",
                        lambda *a: order.append("description") or real_set(*a))
    monkeypatch.setattr(fake, "cmd_comment",
                        lambda *a: order.append("comment") or real_comment(*a))

    _file(HAND_LINE, infra=True)

    assert order == ["hold", "description", "comment"]
    assert fake.card(ident)["description"] == release_deferral.body(
        HAND_LINE, SHA, RUN_URL)


@pytest.mark.parametrize("make,line", [
    (_automatic_card, ROUTED_LINE),
    (_hand_card, LINE_OTHER),
], ids=["routed-onto-automatic", "hand-onto-hand"])
def test_a_changed_reason_of_the_same_kind_only_comments(make, line, fake, holds):
    ident = make(fake)
    before = fake.card(ident)["description"]

    _file(line, infra=True)

    assert fake.created == []
    assert [c[0] for c in fake.writes()] == ["cmd_comment"]
    assert fake.comments == [
        (ident, f"The reason changed.\n\n{release_deferral._facts(line, SHA, RUN_URL)}")]
    assert fake.descriptions == []
    assert holds == []
    assert fake.card(ident)["description"] == before


def test_without_infra_a_routed_line_on_a_hand_card_only_comments(fake, holds):
    ident = _hand_card(fake)

    _file(ROUTED_LINE, infra=False)

    assert fake.created == []
    assert fake.comments == [
        (ident, f"The reason changed.\n\n"
                f"{release_deferral._facts(ROUTED_LINE, SHA, RUN_URL)}")]
    assert fake.descriptions == []
    assert holds == []


def test_without_infra_a_hand_line_on_an_automatic_card_only_comments(fake, holds):
    _automatic_card(fake)

    _file(HAND_LINE, infra=False)

    assert len(fake.comments) == 1
    assert TO_HAND not in fake.comments[0][1]
    assert fake.descriptions == []
    assert holds == []


def test_a_turned_card_ends_as_a_card_newly_filed_for_its_line(fake, holds):
    """The contract: the turned card's labels and description are exactly
    those of a card newly filed for its newest line."""
    import hold
    hand = _hand_card(fake)
    _file(ROUTED_LINE, infra=True)
    fake.card(hand)["state"] = "Done"
    automatic = _automatic_card(fake)
    _file(HAND_LINE, infra=True)

    fresh = FakeLinear()
    for line in (ROUTED_LINE, HAND_LINE):
        release_deferral.linear_ops = fresh
        try:
            fresh.cards.clear()
            release_deferral.file_deferral(repo="portico", surface="portals",
                                           line=line, sha=SHA, url=RUN_URL,
                                           out=lambda _l: None, infra=True)
        finally:
            release_deferral.linear_ops = fake
    routed_new, hand_new = fresh.created

    assert fake.card(hand)["description"] == routed_new["description"]
    assert fake.card(automatic)["description"] == hand_new["description"]
    # Labels: the routed card loses only the hold; the hand card gains it.
    assert set(hand_new["labels"]) - set(routed_new["labels"]) == {hold.HOLD_LABEL}
    assert routed_new["labels"][1:] == release_deferral.INFRA_CARD_LABELS
    assert hand_new["labels"][1:] == release_deferral.CARD_LABELS
    assert [h[0] for h in holds] == ["lift", "apply"]


def test_the_hold_put_on_by_a_turn_has_its_row_in_the_hold_registry():
    import hold
    doc = json.loads((ROOT / "config" / "holds.json").read_text())
    sites = [s for s in hold.discover()
             if s.file == "scripts/release_deferral.py" and s.scope == "file_deferral"]
    assert len(sites) == 1
    rows = [r for r in doc["sites"] if hold.row_matches(r, sites[0])]
    assert len(rows) == 1
    assert rows[0]["anchor"] == TO_HAND
    assert [e["reason"] for e in rows[0]["reasons"]] == ["manual"]
    module_row = next(r for r in doc["sites"]
                      if r["file"] == "scripts/release_deferral.py"
                      and r["scope"] == "<module>")
    assert "lifts the hold" in module_row["note"]
    assert hold.lift_line("manual", hold.DEFERRAL_ROUTED, release_deferral.HOLD_BY)


def test_the_docstring_and_the_standard_say_an_open_card_follows_its_newest_line():
    standard = (ROOT / "standards" / "release-train.md").read_text()
    doc = release_deferral.__doc__
    rendered = release_train.render_markdown()
    for name, text in (("standard", standard), ("docstring", doc),
                       ("rendered", rendered)):
        flat = " ".join(text.split())
        kept = "A card already open from before keeps its words and its label" in flat
        left = "left as it is" in flat
        follows = "an open card follows its newest line" in flat.lower()
        assert (kept, left, follows) == (False, False, True), name


def test_the_started_acts_declared_meaning_names_every_stop():
    acts = json.loads((ROOT / "config" / "pipeline-acts.json").read_text())
    means = next(a["means"] for a in acts["acts"]
                 if a["name"] == "infra-deploy-start")
    assert "only a delete would stop it" not in means
    assert "a replacement that is not routine" in means
    assert "`❌ infra-deploy-failed:`" in means
