"""DRE-14311: before the merge step brings `main` into a pull request's branch,
it asks whether a review of it is waiting or running, and waits if one is, or
if that can't be read. A new commit would cut that review off.

The real step runs in the world of test_merge_gate_current_main_wiring.py. Both
updates are driven: the one before the merge, and the one after GitHub refused
the merge because the branch is out of date.

Run: python3 -m pytest tests/test_merge_gate_asks_before_an_update.py -v
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_merge_gate_current_main_wiring as wiring  # noqa: E402
from test_merge_gate_current_main_wiring import H, WORLD_STUB, World, approve  # noqa: E402

import merge_slot  # noqa: E402

#: The same repository without the merge order: only the older update rule.
OFF = {"order_sensitive_paths": ["migrations/"]}
OUT_OF_DATE = ("X Pull request is not mergeable: Head branch is out of date. "
               "Review and try the merge again.")

#: GitHub's answers about reviews. The merge bot has no right to read runs, so
#: only the workflow's own token gets one, as at GitHub.
REVIEWS = r'''
if args[:1] == ["api"] and any("/actions/workflows/" in a or a.endswith("/jobs?per_page=100")
                               for a in args):
    import datetime
    how = fx.get("review", "none")
    if os.environ.get("GH_TOKEN") != "workflow-token":
        fail("gh: Resource not accessible by integration (HTTP 403)")
    if how == "unread":
        fail("gh: Server Error (HTTP 502)")
    if any("/actions/workflows/" in a and "/actions/workflows/qa-review.yml/" not in a
           for a in args):
        fail("gh: Not Found (HTTP 404)")
    minutes = 45 if how in ("never started", "long wait") else 10
    then = (datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(minutes=minutes, seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if any(a.endswith("/jobs?per_page=100") for a in args):
        if how == "never started":
            emit({"total_count": 0, "jobs": []})
        if how == "long wait":
            emit({"total_count": 1, "jobs": [{"status": "queued", "started_at": then}]})
        emit({"total_count": 1, "jobs": [{"status": "in_progress", "started_at": then}]})
    runs = [] if how == "none" else [{
        "id": 77, "event": "pull_request", "created_at": then, "run_started_at": then,
        "status": "in_progress" if how == "running" else "queued",
        "display_title": "the pull request's title",
        "head_branch": fx["view"]["headRefName"], "head_sha": fx["view"]["headRefOid"]}]
    emit({"total_count": len(runs), "workflow_runs": runs})
'''
ANCHOR = 'if args[:2] == ["pr", "merge"]:\n'
assert ANCHOR in WORLD_STUB
STUB = WORLD_STUB.replace(ANCHOR, REVIEWS + ANCHOR, 1)

HOLDS = ("running", "waiting", "long wait", "unread")


@pytest.fixture
def case():
    """What `World` asks of a test case, with its cleanups run at the end."""
    one = wiring.Base()
    yield one
    one.doCleanups()


def world(case, declaration):
    made = World(case, declaration=declaration)
    (made.td / "bin" / "gh").write_text(STUB)
    made.open_pr(246, H)
    made.comment(246, approve(H))
    return made


def before_the_merge(case, review, declaration=wiring.ON):
    """`main` moved on since the branch was tested, so the step updates it."""
    made = world(case, declaration)
    made.land_on_main(245, files=[{"filename": "migrations/0002.py", "status": "added"}])
    if declaration is OFF:  # the older rule: both sides add under the same path
        return made, made.evaluate(246, review=review, pr_files=[
            {"filename": "migrations/0003.py", "status": "added", "sha": "0b" * 20}])
    return made, made.evaluate(246, review=review)


def after_a_refusal(case, review, declaration=wiring.ON):
    """The branch is current, and GitHub refuses the merge as out of date."""
    made = world(case, declaration)
    return made, made.evaluate(246, review=review, merge_errors=[OUT_OF_DATE])


PLACES = pytest.mark.parametrize("place", [before_the_merge, after_a_refusal],
                                 ids=["before_the_merge", "after_a_refusal"])
BOTH = pytest.mark.parametrize("declaration", [wiring.ON, OFF], ids=["in_order", "no_order"])


@PLACES
@BOTH
def test_with_no_review_the_branch_is_updated_as_before(case, place, declaration):
    made, ev = place(case, "none", declaration)
    assert len(ev.updates) == 1, ev.explain()
    assert made.head(246) != H
    assert ev.proc.returncode == 0, ev.explain()


@PLACES
def test_a_review_github_never_started_holds_nothing_and_is_named(case, place):
    _made, ev = place(case, "never started")
    assert len(ev.updates) == 1, ev.explain()
    assert "passed over: GitHub never started the review in run 77" in ev.proc.stderr, ev.explain()


@PLACES
def test_the_question_comes_right_before_the_update(case, place):
    _made, ev = place(case, "none")
    asked = ev.index(lambda c: "/actions/workflows/qa-review.yml/runs" in ev.path(c))
    assert asked, ev.explain()
    assert max(asked) < ev.updates[0], ev.explain()
    later = ev.index(lambda c: c[:2] in (["pr", "merge"], ["workflow", "run"]))
    assert not [i for i in later if max(asked) < i < ev.updates[0]], ev.explain()


@PLACES
@BOTH
@pytest.mark.parametrize("review", HOLDS)
def test_a_review_or_no_answer_leaves_the_branch_alone(case, place, declaration, review):
    made, ev = place(case, review, declaration)
    assert ev.updates == [], ev.explain()
    assert made.head(246) == H
    # At the second place GitHub was asked once and refused; nothing asks again.
    assert len(ev.merges) == (1 if place is after_a_refusal else 0), ev.explain()
    assert made.load()["prs"]["246"]["merged"] is False
    assert ev.proc.returncode == 0, "waiting is not a failure\n" + ev.explain()


@PLACES
@pytest.mark.parametrize("review, says", [
    ("running", "the review in run 77 has been running for 10 minutes"),
    ("waiting", "the review in run 77 has waited 10 minutes for a machine"),
    ("unread", "could not read the reviews of the last day"),
])
def test_the_log_says_why_it_waits(case, place, review, says):
    _made, ev = place(case, review)
    assert says in ev.proc.stdout, ev.explain()


@PLACES
@pytest.mark.parametrize("review", HOLDS)
def test_the_place_in_the_order_is_given_back(case, place, review):
    made, ev = place(case, review)
    assert made.slot()["held"] is False, ev.explain()
    assert made.dispatches() == [wiring.WAKE], ev.explain()
    # The sweep hands the place on by this note, so the wait keeps its turn.
    assert ev.posted == [merge_slot.waiting_note(H, "review")], ev.explain()


@PLACES
def test_an_older_waiting_note_does_not_swallow_this_one(case, place):
    """A pull request that waited for another one says so on the same head. The
    reason is a new one now, so it is said once, and only once."""
    older, note = merge_slot.waiting_note(H, 245), merge_slot.waiting_note(H, "review")
    open_pr = World.open_pr

    def waited_before(self, number, head, *args, **kw):
        made = open_pr(self, number, head, *args, **kw)
        self.comment(number, older)
        return made

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(World, "open_pr", waited_before)
        made, ev = place(case, "running")
    assert ev.posted == [note], ev.explain()
    errors = {"merge_errors": [OUT_OF_DATE]} if place is after_a_refusal else {}
    again = made.evaluate(246, review="running", **errors)
    assert again.posted == [], again.explain()
    assert waiting_notes(made) == [older, note]


def waiting_notes(made):
    return [b for b in made.comments(246) if merge_slot.waiting_head(b) == H]


@PLACES
def test_a_later_reason_is_said_beside_this_one_and_deletes_nothing(case, place):
    """The review is over, and another pull request holds the place now. The
    page has to say so, and the note about the review stays as a record."""
    made, ev = place(case, "running")
    review, held = merge_slot.waiting_note(H, "review"), merge_slot.waiting_note(H, 500)
    assert ev.posted == [review], ev.explain()
    made.open_pr(500, wiring.OTHER)
    made.claim(500, wiring.OTHER)
    later = made.evaluate(246, review="none")
    assert later.updates == later.merges == [], later.explain()
    assert later.posted == [held], later.explain()
    again = made.evaluate(246, review="none")
    assert again.posted == [], again.explain()
    assert not [c for c in later.calls + again.calls
                if "DELETE" in c and "/issues/comments/" in later.path(c)], again.explain()
    assert waiting_notes(made) == [review, held]


@PLACES
def test_the_next_look_updates_it_once_the_review_is_over(case, place):
    made, _first = place(case, "running")
    errors = {"merge_errors": [OUT_OF_DATE]} if place is after_a_refusal else {}
    ev = made.evaluate(246, review="none", **errors)
    assert len(ev.updates) == 1, ev.explain()


@PLACES
def test_a_question_that_crashes_is_a_wait(case, place, monkeypatch):
    """No answer at all is never read as "no review"."""
    build = World.evaluate

    def broken(self, *args, **kw):
        script = self.td / ".bureau-pipeline" / "scripts" / "review_running.py"
        script.unlink()  # a link in this test's own folder, never the real file
        script.write_text("raise SystemExit(3)\n")
        return build(self, *args, **kw)

    monkeypatch.setattr(World, "evaluate", broken)
    made, ev = place(case, "none")
    assert ev.updates == [], ev.explain()
    assert made.slot()["held"] is False, ev.explain()


@PLACES
@pytest.mark.parametrize("review", ("running", "none"))
def test_the_review_is_asked_about_before_the_server_merge_guard(case, place, review, monkeypatch):
    """A guard that declines sends the fix agent, whose commit would cut the review off too."""
    build = World.evaluate

    def declines(self, *args, **kw):
        script = self.td / ".bureau-pipeline" / "scripts" / "server_merge_check.py"
        script.unlink()  # a link in this test's own folder, never the real file
        # The merge asks the guard as well: at the second place it is clear until then.
        script.write_text(
            "import json, os\n"
            "calls = [json.loads(x) for x in open(os.environ['GH_LOG']) if x.strip()]\n"
            "refused = any(c[:2] == ['pr', 'merge'] for c in calls)\n"
            f"print('answer=declined' if refused or {place is before_the_merge} else 'answer=clear')\n")
        return build(self, *args, **kw)

    monkeypatch.setattr(World, "evaluate", declines)
    _made, ev = place(case, review)
    assert ev.updates == [], ev.explain()
    fixes = ev.index(lambda c: c[:3] == ["workflow", "run", "agent-fix.yml"])
    assert len(fixes) == (0 if review == "running" else 1), ev.explain()
