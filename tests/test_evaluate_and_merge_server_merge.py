"""The merge gate makes no server-side merge of a declared drawing both sides
changed, and sends the pull request to the conflict round (DRE-10897).

`scripts/evaluate_and_merge.sh` merges on GitHub's servers at four points:
the fork refresh's `PUT …/update-branch`, the current-main refresh's (the
same PUT, DRE-10712), the out-of-date update's (DRE-6195) and `gh pr merge`
itself. Each now asks `scripts/server_merge_check.py decide` first, through
one shell function, `server_merge_guard`. `declined` makes no server-side
merge: the reader's line is logged, the merge slot is given back where the
repo switched the current-main rule on, and the fix loop is dispatched, whose
conflict round merges by `.github/bureau/conflict-paths.json` — or, on a
`dependabot/*` branch, one note says how a person clears it. `unknown` makes
no server-side merge and dispatches nothing. `clear` goes on as before.

The harness is DRE-10712's (`tests/test_merge_gate_current_main_wiring.py`):
the real `merge_slot.py`, `order_sensitive_refresh.py` and
`server_merge_check.py`, run by the real gate, with only `gh` stubbed. The
stub keeps the slot's refs between evaluations, and is taught here the
reader's two reads that nothing else makes: the declaration at the base, and
the compare from the head to the base. The compare from the base to the head
is the gate's own head compare, which lists the fixture's `pr_files`.

Run: python3 -m pytest tests/test_evaluate_and_merge_server_merge.py -v
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "evaluate_and_merge.sh"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import merge_slot  # noqa: E402
import step_shell  # noqa: E402
from test_merge_gate_current_main_wiring import (  # noqa: E402
    BRANCHES, H, PR_FILES, REPO, WAKE, WORLD_STUB, Base, World, approve, decision,
)

H247 = "48" * 20
MERGED_IN = "49" * 20     # the conflict round's merge commit on #246
CARD_BRANCH = "agent/DRE-10897-drawing"
DECLARATION = {"design_sources": ["design/app.pen"], "generated": ["web/build/"],
               "rebuild": "make build"}
PEN_OURS = {"filename": "design/app.pen", "status": "modified", "sha": "aa" * 20}
PEN_THEIRS = {"filename": "design/app.pen", "status": "modified", "sha": "bb" * 20}
OTHER_THEIRS = {"filename": "docs/other.md", "status": "modified", "sha": "cc" * 20}
WITH_PEN = PR_FILES + [PEN_OURS]
# The declined state: the base declares design/app.pen a design source, and
# both compares list it with different blob shas.
DECLINED = {"declaration": DECLARATION, "base_files": [PEN_THEIRS]}
BOTH_SIDES = ("server-merge: PR #246 — design/app.pen, a declared design source, "
              "changed on both sides since the merge base;")
AT_CAP = "server-merge: PR #246 — GitHub lists only its first 300 changed files,"
UNREAD = "server-merge: PR #246 — the drawing declaration could not be read ("
DEPENDABOT_MARK = "Merge gate: server-side merge declined @"
MIGRATIONS = {"order_sensitive_paths": ["migrations/"]}
MIGRATION_MAIN = [{"filename": "migrations/0002_main.py", "status": "added"}]
MIGRATION_PR = [{"filename": "migrations/0002_pr.py", "status": "added", "sha": "0c" * 20}]
OUT_OF_DATE = "GraphQL: Head branch is out of date. (mergePullRequest)"
RELEASED = "current-main: released PR #246 — server-side merge declined"

# The reader's two reads nothing else in the gate makes, answered from the
# fixture's `drawing` key; without it, both fall through to the suite's own
# stub, whose contents read is a 404 — no declaration.
DRAWING_BLOCK = r'''
# ---- DRE-10897: the reader's own reads ----
_dr = fx.get("drawing")
if _dr is not None and args[:1] == ["api"] and args[1:2] != ["graphql"]:
    _path = [a for a in args[1:] if "/" in a and not a.startswith("-")][0]
    if "/contents/.github/bureau/conflict-paths.json" in _path:
        _how = _dr.get("declaration")
        if _how == "fail":
            fail("gh: Server Error (HTTP 500)")
        if _how is None:
            fail("gh: Not Found (HTTP 404)")
        import base64
        emit({"type": "file", "encoding": "base64",
              "content": base64.b64encode(json.dumps(_how).encode()).decode()})
    if "/compare/" in _path:
        _left, _right = _path.split("/compare/", 1)[1].split("...", 1)
        _w = world()
        def _base_side(c):
            p = [a for a in c[1:] if "/" in a and not a.startswith("-")] if c[:1] == ["api"] else []
            if not p or "/compare/" not in p[0]:
                return False
            l, r = p[0].split("/compare/", 1)[1].split("...", 1)
            return r == "main" and l != "main" and main_index(_w, l) is None
        if _base_side(args):
            # What main changed since the merge base: one answer per read, in
            # order, when the fixture plans them; past the plan, the last.
            _plan = _dr.get("base_plan")
            if _plan:
                _n = logged(_base_side)
                emit({"status": "ahead", "files": _plan[min(_n, len(_plan)) - 1]})
            emit({"status": "ahead", "files": _dr.get("base_files", [])})

'''
_ANCHOR = 'if args[:1] == ["api"] and args[1:2] != ["graphql"]:\n    # `api graphql`'
DRAWING_STUB = WORLD_STUB.replace(_ANCHOR, DRAWING_BLOCK + _ANCHOR, 1)
assert DRAWING_STUB != WORLD_STUB


class DrawingWorld(World):
    """DRE-10712's world, with the reader's reads answered."""

    def __init__(self, test, **kw):
        super().__init__(test, **kw)
        (self.td / "bin" / "gh").write_text(DRAWING_STUB)

    def linear(self):
        path = self.td / "linear.log"
        return [json.loads(ln) for ln in path.read_text().splitlines() if ln]


def server_merge_lines(ev):
    return [ln for ln in ev.proc.stdout.splitlines() if ln.startswith("server-merge:")]


def fix_dispatches(ev):
    return ev.index(lambda c: c[:2] == ["workflow", "run"])


def advances(world):
    return [e for e in world.linear() if e["args"][:1] == ["advance"]]


def reader_reads(ev):
    return ev.index(lambda c: "/contents/.github/bureau/conflict-paths.json" in ev.path(c))


class DeclinedAssertions(Base):
    def assert_declined(self, ev, line=BOTH_SIDES):
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(ev.updates, [], ev.explain())
        lines = server_merge_lines(ev)
        self.assertEqual(len(lines), 1, ev.explain())
        self.assertTrue(lines[0].startswith(line), lines)
        self.assertTrue(lines[0].endswith("left to the conflict round (DRE-10648)"), lines)

    def assert_fix_dispatched(self, ev, number=246):
        found = fix_dispatches(ev)
        self.assertEqual(len(found), 1, ev.explain())
        call = ev.calls[found[0]]
        self.assertEqual(call[2], "agent-fix.yml", call)
        self.assertIn(f"pr_number={number}", call, call)
        self.assertIn("--repo", call)


# ---------------------------------------------------------------------------
# 1. The three points in a repo without the current-main switch
# ---------------------------------------------------------------------------
class TheForkRefreshTest(DeclinedAssertions):
    """A `refresh` decision on an order-sensitive path, the switch off."""

    def world(self):
        w = DrawingWorld(self, declaration=MIGRATIONS)
        w.open_pr(246, H, branch=CARD_BRANCH)
        w.comment(246, approve(H))
        w.land_on_main(245, files=MIGRATION_MAIN)
        return w

    def test_a_declined_drawing_is_not_refreshed_and_goes_to_the_conflict_round(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=MIGRATION_PR + [PEN_OURS], drawing=DECLINED)
        self.assertIn("fork-refresh: decision=refresh", ev.proc.stdout, ev.explain())
        self.assert_declined(ev)
        self.assert_fix_dispatched(ev)
        self.assertEqual(ev.slot_calls, [], ev.explain())
        self.assertEqual(ev.wakes, [], ev.explain())
        self.assertEqual(w.dispatches(), [])
        self.assertEqual(ev.cm_lines, [], ev.explain())
        self.assertEqual(advances(w), [], ev.explain())

    def test_a_drawing_on_one_side_only_is_refreshed_as_before(self):
        for name, drawing in {"one side": {"declaration": DECLARATION,
                                           "base_files": [OTHER_THEIRS]},
                              "no declaration": {"declaration": None,
                                                 "base_files": [PEN_THEIRS]}}.items():
            with self.subTest(name):
                w = self.world()
                ev = w.evaluate(246, pr_files=MIGRATION_PR + [PEN_OURS], drawing=drawing)
                self.assertEqual(len(ev.updates), 1, ev.explain())
                self.assertIn(f"expected_head_sha={H}", ev.calls[ev.updates[0]])
                self.assertEqual(server_merge_lines(ev), [], ev.explain())
                self.assertEqual(fix_dispatches(ev), [], ev.explain())
                self.assertLess(reader_reads(ev)[0], ev.updates[0], ev.explain())


class TheMergeTest(DeclinedAssertions):
    """A `proceed` decision, the switch off: no merge-recheck.json at all."""

    def world(self, **kw):
        w = DrawingWorld(self, declaration=None)
        w.open_pr(246, H, **({"branch": CARD_BRANCH} | kw))
        w.comment(246, approve(H))
        return w

    def test_a_declined_drawing_is_not_merged_and_the_card_does_not_move(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assertEqual(decision(ev), "merge", ev.explain())
        self.assert_declined(ev)
        self.assert_fix_dispatched(ev)
        self.assertEqual(advances(w), [], ev.explain())
        self.assertEqual(ev.slot_calls, [], ev.explain())
        self.assertEqual(ev.wakes, [], ev.explain())

    def test_a_drawing_on_one_side_only_merges_as_before(self):
        for name, fx in {"head side only": dict(pr_files=WITH_PEN, drawing={
                             "declaration": DECLARATION, "base_files": [OTHER_THEIRS]}),
                         "base side only": dict(pr_files=PR_FILES, drawing=DECLINED),
                         "no declaration": dict(pr_files=WITH_PEN, drawing={
                             "declaration": None, "base_files": [PEN_THEIRS]})}.items():
            with self.subTest(name):
                w = self.world()
                ev = w.evaluate(246, **fx)
                self.assertEqual(len(ev.merges), 1, ev.explain())
                self.assertIn(H, ev.calls[ev.merges[0]])
                self.assertEqual(server_merge_lines(ev), [], ev.explain())
                self.assertEqual(fix_dispatches(ev), [], ev.explain())
                self.assertEqual(len(advances(w)), 1, ev.explain())
                self.assertLess(reader_reads(ev)[0], ev.merges[0], ev.explain())

    def test_an_unreadable_declaration_merges_nothing_and_dispatches_nothing(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing={"declaration": "fail"})
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(ev.updates, [], ev.explain())
        self.assertEqual(fix_dispatches(ev), [], ev.explain())
        self.assertEqual(ev.wakes, [], ev.explain())
        self.assertEqual(advances(w), [], ev.explain())
        lines = server_merge_lines(ev)
        self.assertEqual(len(lines), 1, ev.explain())
        self.assertTrue(lines[0].startswith(UNREAD), lines)
        self.assertTrue(lines[0].endswith(
            "); no server-side merge this evaluation, the next one decides again"), lines)
        self.assertIn("HTTP 500", lines[0])

    def test_a_large_pull_request_with_nothing_on_the_base_side_merges(self):
        files = [{"filename": f"src/f{i:04d}.py", "status": "modified", "sha": f"{i:040d}"}
                 for i in range(300)]
        w = self.world()
        ev = w.evaluate(246, pr_files=files, drawing={"declaration": DECLARATION,
                                                      "base_files": []})
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertEqual(server_merge_lines(ev), [], ev.explain())

    def test_a_large_pull_request_whose_base_changed_a_drawing_goes_to_the_round(self):
        files = [{"filename": f"src/f{i:04d}.py", "status": "modified", "sha": f"{i:040d}"}
                 for i in range(300)]
        w = self.world()
        ev = w.evaluate(246, pr_files=files, drawing=DECLINED)
        self.assert_declined(ev, line=AT_CAP)
        self.assert_fix_dispatched(ev)
        self.assertEqual(advances(w), [], ev.explain())


class TheOutOfDateUpdateTest(DeclinedAssertions):
    """GitHub refuses the merge as out of date with the head unmoved. The
    merge's own ask came back clear — main had changed only another file —
    and by the update's ask main has changed the drawing too."""

    def world(self):
        w = DrawingWorld(self, declaration=None)
        w.open_pr(246, H, branch=CARD_BRANCH)
        w.comment(246, approve(H))
        w.land_on_main(245)
        return w

    def test_a_declined_drawing_is_not_updated_and_goes_to_the_conflict_round(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=WITH_PEN, merge_error=OUT_OF_DATE, drawing={
            "declaration": DECLARATION, "base_plan": [[OTHER_THEIRS], [PEN_THEIRS]]})
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertEqual(ev.updates, [], ev.explain())
        reads = reader_reads(ev)
        self.assertEqual(len(reads), 2, ev.explain())
        self.assertLess(reads[0], ev.merges[0])
        self.assertLess(ev.merges[0], reads[1])
        lines = server_merge_lines(ev)
        self.assertEqual(len(lines), 1, ev.explain())
        self.assertTrue(lines[0].startswith(BOTH_SIDES), lines)
        self.assert_fix_dispatched(ev)
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assertEqual([b for b in ev.posted if "Merge gate: updated onto" in b], [])

    def test_a_drawing_on_one_side_only_is_updated_as_before(self):
        for name, drawing in {"one side": {"declaration": DECLARATION,
                                           "base_files": [OTHER_THEIRS]},
                              "no declaration": {"declaration": None,
                                                 "base_files": [PEN_THEIRS]}}.items():
            with self.subTest(name):
                w = self.world()
                ev = w.evaluate(246, pr_files=WITH_PEN, merge_error=OUT_OF_DATE,
                                drawing=drawing)
                self.assertEqual(ev.proc.returncode, 0, ev.explain())
                self.assertEqual(len(ev.updates), 1, ev.explain())
                self.assertIn(f"expected_head_sha={H}", ev.calls[ev.updates[0]])
                self.assertEqual(server_merge_lines(ev), [], ev.explain())
                self.assertEqual(fix_dispatches(ev), [], ev.explain())
                reads = reader_reads(ev)
                self.assertEqual(len(reads), 2, ev.explain())
                self.assertLess(reads[1], ev.updates[0], ev.explain())
                self.assertEqual(len([b for b in ev.posted if "Merge gate: updated onto" in b]), 1)


# ---------------------------------------------------------------------------
# 2. A repo with `"require_current_main": true`: the slot is given up
# ---------------------------------------------------------------------------
class TheSlotIsGivenUpTest(DeclinedAssertions):
    def world(self):
        w = DrawingWorld(self)
        w.open_pr(246, H, branch=CARD_BRANCH)
        w.comment(246, approve(H))
        return w

    def assert_given_up(self, w, ev):
        self.assert_declined(ev)
        claim = ev.ref_writes[0]
        reads = reader_reads(ev)
        self.assertEqual(len(reads), 1, ev.explain())
        self.assertLess(claim, reads[0], ev.explain())
        self.assertIn("merge slot: release after the declined server-side merge — slot=released",
                      ev.proc.stdout, ev.explain())
        release = [i for i in ev.ref_writes if i > reads[0]]
        self.assertEqual(len(release), 1, ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertEqual(w.dispatches(), [WAKE])
        fix = fix_dispatches(ev)
        self.assertEqual(len(fix), 1, ev.explain())
        self.assertLess(release[0], ev.wakes[0], ev.explain())
        self.assertLess(ev.wakes[0], fix[0], ev.explain())
        self.assert_fix_dispatched(ev)
        self.assertEqual(ev.cm_lines, [RELEASED], ev.explain())
        self.assertFalse(w.slot()["held"], w.slot())
        self.assertEqual(advances(w), [], ev.explain())

    def assert_next_merges(self, w):
        w.open_pr(247, H247)
        w.comment(247, approve(H247))
        nxt = w.evaluate(247)
        self.assertIn("merge slot: slot=claimed", nxt.proc.stdout, nxt.explain())
        self.assertEqual(len(nxt.merges), 1, nxt.explain())
        self.assertEqual(nxt.notes(merge_slot.WAITING_OPENER), [], nxt.explain())

    def test_at_the_current_main_refresh(self):
        w = self.world()
        w.land_on_main(245)
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assertIn("merge slot: slot=claimed", ev.proc.stdout, ev.explain())
        self.assertIn("fork-refresh: rule=current-main", ev.proc.stdout, ev.explain())
        self.assert_given_up(w, ev)
        self.assert_next_merges(w)

    def test_at_the_merge(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assertIn("fork-refresh: decision=proceed", ev.proc.stdout, ev.explain())
        self.assert_given_up(w, ev)
        self.assert_next_merges(w)

    def test_the_conflict_round_s_push_does_not_keep_the_slot(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assert_given_up(w, ev)
        w.push(246, MERGED_IN, parents=[H, w.tip], base=w.tip)
        self.assertEqual(w.slot_cli("holder", "--repo", REPO).get("holder"), "none")
        self.assert_next_merges(w)

    def test_a_drawing_on_one_side_only_refreshes_and_merges_as_before(self):
        w = self.world()
        w.land_on_main(245)
        one_side = {"declaration": DECLARATION, "base_files": [OTHER_THEIRS]}
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=one_side)
        self.assertEqual(len(ev.updates), 1, ev.explain())
        self.assertEqual(server_merge_lines(ev), [], ev.explain())
        self.assertEqual(w.slot()["pr"], 246)
        w2 = self.world()
        ev = w2.evaluate(246, pr_files=WITH_PEN, drawing=one_side)
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertEqual(server_merge_lines(ev), [], ev.explain())

    def test_an_unreadable_declaration_gives_the_slot_back_with_a_waiting_note(self):
        w = self.world()
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing={"declaration": "fail"})
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(fix_dispatches(ev), [], ev.explain())
        self.assertFalse(w.slot()["held"], w.slot())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertEqual(ev.posted, [merge_slot.waiting_note(H, None)], ev.explain())
        self.assertEqual(ev.cm_lines,
                         ["current-main: waiting — the drawing declaration could not be read"],
                         ev.explain())
        self.assertTrue(server_merge_lines(ev)[0].startswith(UNREAD), ev.explain())

    def test_an_unreadable_declaration_keeps_a_head_s_first_waiting_note(self):
        w = self.world()
        w.comment(246, merge_slot.waiting_note(H, 500))
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing={"declaration": "fail"})
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(ev.posted, [], ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())


# ---------------------------------------------------------------------------
# 3. A Dependabot pull request is told, once
# ---------------------------------------------------------------------------
class ADependabotPullRequestTest(DeclinedAssertions):
    def world(self, declaration):
        w = DrawingWorld(self, declaration=declaration)
        w.open_pr(246, H, **BRANCHES["dependabot"])
        w.comment(246, approve(H))
        return w

    def assert_told_once(self, w, ev):
        self.assert_declined(ev)
        self.assertEqual(fix_dispatches(ev), [], ev.explain())
        notes = [b for b in ev.posted if b.startswith(DEPENDABOT_MARK)]
        self.assertEqual(len(notes), 1, ev.explain())
        lines = notes[0].splitlines()
        self.assertEqual(lines[0], f"{DEPENDABOT_MARK}{H}")
        self.assertIn(server_merge_lines(ev)[0], notes[0])
        self.assertIn("`@dependabot recreate`", notes[0])
        self.assertIn("clos", notes[0])
        again = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assert_declined(again)
        self.assertEqual(again.posted, [], again.explain())
        self.assertEqual(fix_dispatches(again), [], again.explain())

    def test_switched_off_it_posts_one_note_and_dispatches_nothing(self):
        w = self.world(None)
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assertEqual(decision(ev), "merge", ev.explain())
        self.assertEqual(ev.slot_calls, [], ev.explain())
        self.assertEqual(ev.wakes, [], ev.explain())
        self.assert_told_once(w, ev)

    def test_switched_on_it_also_gives_the_slot_back(self):
        w = self.world({"require_current_main": True})
        ev = w.evaluate(246, pr_files=WITH_PEN, drawing=DECLINED)
        self.assertFalse(w.slot()["held"], w.slot())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertEqual(ev.cm_lines, [RELEASED], ev.explain())
        self.assert_told_once(w, ev)


# ---------------------------------------------------------------------------
# 4. The script: one call of the reader, before each server-side merge
# ---------------------------------------------------------------------------
class TheScriptTest(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text()
        self.code = step_shell.code_lines(self.text)

    def code_index(self, pred, start=0):
        return [i for i, ln in enumerate(self.code) if i >= start and pred(ln)]

    def guard_body(self):
        start = self.code_index(lambda ln: ln.startswith("server_merge_guard() {"))
        self.assertEqual(len(start), 1, "one server_merge_guard function")
        end = self.code_index(lambda ln: ln == "}", start[0])[0]
        return start[0], end

    def test_the_reader_is_called_once_inside_the_guard(self):
        calls = self.code_index(lambda ln: "server_merge_check.py decide" in ln)
        self.assertEqual(len(calls), 1, calls)
        start, end = self.guard_body()
        self.assertTrue(start < calls[0] < end)
        call = self.code[calls[0]] + " ".join(self.code[calls[0] + 1:calls[0] + 3])
        for arg in ('--repo "$REPO_FULL"', '--base "$BASE"', '--head "$SHA"', '--pr "$PR"'):
            self.assertIn(arg, call)

    def guard_calls(self):
        return self.code_index(lambda ln: ln.strip() == "server_merge_guard")

    def test_the_guard_comes_immediately_before_each_update_branch_put(self):
        puts = self.code_index(lambda ln: "-X PUT" in ln and "update-branch" in ln)
        # The fork refresh and the current-main refresh share one PUT
        # (DRE-10712's "One PUT for every rule"); the out-of-date update is
        # the other.
        self.assertEqual(len(puts), 2, puts)
        for put in puts:
            self.assertEqual(self.code[put - 1].strip(), "server_merge_guard",
                             self.code[put - 2:put + 1])

    def test_the_guard_comes_after_proceed_and_before_the_advance_and_the_merge(self):
        proceed = self.code_index(lambda ln: '[ "$REFRESH" = "proceed" ]' in ln)[0]
        # The merge's own advance: the one before it finishes a member of a set (DRE-12939).
        advance = self.code_index(lambda ln: "linear_ops.py advance" in ln, proceed)[0]
        merge = self.code_index(lambda ln: "gh pr merge" in ln)[0]
        between = [g for g in self.guard_calls() if proceed < g < advance]
        self.assertEqual(len(between), 1, self.guard_calls())
        self.assertLess(advance, merge)

    def test_the_only_other_card_move_finishes_a_set_that_has_landed(self):
        """Ahead of the guard, a card moves only where the script finishes a member of a set
        whose commit `main` is already on (DRE-12939), and that block ends the run."""
        proceed = self.code_index(lambda ln: '[ "$REFRESH" = "proceed" ]' in ln)[0]
        early = [i for i in self.code_index(
            lambda ln: "linear_ops.py advance" in ln or ln.strip() == "set_member_moves_its_card")
            if i < proceed]
        start = self.code_index(lambda ln: ln == 'if [ "$MERGE_SET_MODE" = finish ]; then')
        self.assertEqual(len(start), 1, start)
        end = self.code_index(lambda ln: ln == "fi", start[0])[0]
        self.assertEqual(len(early), 1, early)
        self.assertTrue(start[0] < early[0] < end, (start, early, end))
        self.assertEqual(self.code[end - 1].strip(), "merged")
        opens = self.code_index(lambda ln: ln.startswith("merged() {"))[0]
        closes = self.code_index(lambda ln: ln == "}", opens)[0]
        self.assertEqual(self.code[closes - 1].strip(), "exit 0")

    def test_the_guard_dispatches_exactly_as_the_conflict_arm_does(self):
        """The same stub per repo (self-agent-fix.yml here, DRE-2056), the
        workflow's own token, the pull request number and `|| true`."""
        start, end = self.guard_body()
        body = "\n".join(ln.strip() for ln in self.code[start:end])
        arm = self.code_index(lambda ln: ln.startswith('if [ "$DECISION" = "conflict" ]'))[0]
        arm_end = self.code_index(lambda ln: ln == "fi", arm)[0]
        conflict = "\n".join(ln.strip() for ln in self.code[arm:arm_end])
        for line in ('FIX_WF=agent-fix.yml',
                     '[ "$REPO_FULL" = "dreadnought-foundry/bureau-pipeline" ] && FIX_WF=self-agent-fix.yml',
                     'GH_TOKEN="$WORKFLOW_TOKEN" gh workflow run "$FIX_WF" \\',
                     '--repo "$REPO_FULL" \\',
                     '--ref "$(gh api repos/$REPO_FULL --jq .default_branch)" \\'):
            with self.subTest(line=line):
                self.assertIn(line, conflict)
                self.assertIn(line, body)
        self.assertIn('-f pr_number="$PR" || true', conflict)
        self.assertIn('-f pr_number="$PR" || true', body)

    def test_three_call_sites_and_no_other(self):
        self.assertEqual(len(self.guard_calls()), 3, self.guard_calls())

    def test_the_header_says_so(self):
        what, history = self.text.split("==== Incident history ====", 1)
        self.assertTrue("server_merge_check.py" in what, "the header's what-it-does names no reader")
        self.assertTrue(re.search(r"DRE-10897(?!\d)", history), "the history has no DRE-10897 entry")


class TheGuideTest(unittest.TestCase):
    def test_the_conflict_paths_guide_names_the_gate_as_a_caller(self):
        text = (ROOT / "docs" / "conflict-paths-declaration.md").read_text()
        section = text.split("## Every server-side merge reads it first", 1)[1]
        self.assertTrue(re.search(r"DRE-10897(?!\d)", section), "the guide does not name DRE-10897")
        self.assertIn("scripts/evaluate_and_merge.sh", section)
        self.assertFalse("No merging path asks it yet" in section, "the guide still says no path asks")
        self.assertTrue("gh pr merge" in section, "the guide does not name the gate's own merge")


if __name__ == "__main__":
    unittest.main()
