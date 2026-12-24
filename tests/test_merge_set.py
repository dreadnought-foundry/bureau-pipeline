"""Which pull requests may merge as one set, and when a set may land (DRE-12939).

`scripts/merge_set.py` decides and never calls GitHub, so every case here is
plain data in and an answer out. Each unreadable input is a case of its own:
the answer to one is always the smaller set, or no landing at all.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import merge_set  # noqa: E402
import merge_slot  # noqa: E402
from merge_set import Candidate, ChainError, Member  # noqa: E402
from order_sensitive_refresh import NO_DECLARATION  # noqa: E402

ON = {"require_current_main": True, "merge_sets": 4}


def sha(n: int) -> str:
    return f"{n:040x}"


def pull(number: int, *paths: str, branch: str = "", author: str = "someone",
         total: int | None = None) -> Candidate:
    return Candidate(number=number, head=sha(number), author=author,
                     branch=branch or f"agent/DRE-{number}-a-change",
                     paths=frozenset(paths or (f"backend/{number}.py",)),
                     whole=total is None or total == len(paths))


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("size", [2, 3, 4])
def test_the_setting_says_how_many(size):
    assert merge_set.set_size({**ON, "merge_sets": size}) == size


@pytest.mark.parametrize("declaration", [
    NO_DECLARATION, None, [], "4", {}, {"require_current_main": True},
    {"merge_sets": 4},
    {"require_current_main": False, "merge_sets": 4},
    {"require_current_main": "true", "merge_sets": 4},
    {**ON, "merge_sets": 0}, {**ON, "merge_sets": 1}, {**ON, "merge_sets": -4},
    {**ON, "merge_sets": 5}, {**ON, "merge_sets": "4"},
    {**ON, "merge_sets": True}, {**ON, "merge_sets": 4.0},
    {**ON, "merge_sets": None}, {**ON, "merge_sets": [4]},
])
def test_anything_else_merges_one_at_a_time(declaration):
    assert merge_set.set_size(declaration) == 1


# ---------------------------------------------------------------------------
# Who goes alone
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("candidate, word", [
    (pull(1, "a.py", branch="repair/red-main-1"), "repair"),
    (pull(1, "a.py", branch="dependabot/npm/x"), "Dependabot"),
    (pull(1, "a.py", author="dependabot[bot]"), "Dependabot"),
    (pull(1, "a.md", branch="agent/DRE-1-proof-record"), "proof record"),
    (pull(1, "a.py", branch="bot/onboard"), "bot"),
    (pull(1, "a.py", branch="bot/standards-sync"), "bot"),
    (pull(1, "a.py", branch="someone/else"), "agent"),
    (pull(1, "a.py", ".github/workflows/ci.yml"), ".github"),
    (pull(1, ".github/bureau/merge-recheck.json"), ".github"),
    (pull(1, "alembic/versions/0060_x.py"), "database"),
    (pull(1, "backend/alembic/versions/0060_x.py"), "database"),
    (pull(1, "backend/migrations/0060_x.sql"), "database"),
    (pull(1, "prisma/schema.prisma"), "database"),
    (pull(1, "a.py", total=2), "files"),
])
def test_these_merge_alone(candidate, word):
    assert word in merge_set.alone_because(candidate, [])


def test_an_ordinary_card_may_share():
    assert merge_set.alone_because(pull(1, "backend/a.py", "docs/github.md"), []) == ""


def test_a_folder_the_repo_says_is_order_sensitive_goes_alone():
    candidate = pull(1, "db/changes/7.sql")
    assert merge_set.alone_because(candidate, []) == ""
    assert "db/changes/" in merge_set.alone_because(candidate, ["db/changes/"])


# ---------------------------------------------------------------------------
# Choosing
# ---------------------------------------------------------------------------

def numbers(choice):
    return [c.number for c in choice.members]


def test_the_leader_is_first_and_the_line_keeps_its_order():
    choice = merge_set.choose(pull(9), [pull(3), pull(7), pull(1), pull(2)], 4, [])
    assert numbers(choice) == [9, 3, 7, 1]
    assert choice.left == {2: "the set is full"}


def test_a_leader_that_goes_alone_takes_nobody():
    choice = merge_set.choose(pull(9, ".github/x.yml"), [pull(3)], 4, [])
    assert numbers(choice) == [9]
    assert ".github" in choice.left[3]


def test_one_that_goes_alone_is_passed_over_and_the_next_joins():
    choice = merge_set.choose(
        pull(9), [pull(3, "alembic/versions/1.py"), pull(7)], 4, [])
    assert numbers(choice) == [9, 7]
    assert "database" in choice.left[3]


def test_two_that_change_one_file_never_share():
    choice = merge_set.choose(
        pull(9, "design/system/index.html", "a.py"),
        [pull(3, "design/system/index.html", "b.py"), pull(7, "c.py"),
         pull(8, "c.py")], 4, [])
    assert numbers(choice) == [9, 7]
    assert choice.left[3] == "it and #9 both change design/system/index.html"
    assert choice.left[8] == "it and #7 both change c.py"


def test_the_same_pull_request_is_never_in_twice():
    assert numbers(merge_set.choose(pull(9), [pull(9), pull(3), pull(3)], 4, [])) == [9, 3]


def test_a_size_of_one_is_today():
    assert numbers(merge_set.choose(pull(9), [pull(3)], 1, [])) == [9]


@pytest.mark.parametrize("line, halves", [
    ([1, 2, 3, 4], ([1, 2], [3, 4])), ([1, 2, 3], ([1, 2], [3])),
])
def test_a_red_set_splits_in_half(line, halves):
    assert merge_set.split(line) == halves


@pytest.mark.parametrize("line", [[1, 2], [1]])
def test_a_red_pair_goes_back_to_one_at_a_time(line):
    assert merge_set.split(line) is None


# ---------------------------------------------------------------------------
# What a set's branch holds, read off its commits and never its description
# ---------------------------------------------------------------------------

BASE = sha(0xBA5E)


def merge(n: int, onto: str, head: str | None = None, subject: str = "") -> dict:
    return {"sha": sha(0x1000 + n),
            "parents": [{"sha": onto}, {"sha": head or sha(n)}],
            "commit": {"message": subject or merge_set.merge_subject(n, f"o/b{n}") + "\n\nbody"}}


def chain(*ns: int) -> list:
    out, onto = [], BASE
    for n in ns:
        out += [{"sha": sha(n), "parents": [{"sha": BASE}], "commit": {"message": "work"}},
                merge(n, onto)]
        onto = sha(0x1000 + n)
    return out


def test_the_branch_names_its_members_in_order():
    assert merge_set.read_chain(chain(3, 7, 1), BASE, sha(0x1001)) == [
        Member(3, sha(3)), Member(7, sha(7)), Member(1, sha(1))]


def test_its_merges_read_as_ordinary_merges_do():
    commits = chain(3, 7)
    assert merge_slot.merged_prs({"commits": commits}) == [3, 7]


@pytest.mark.parametrize("name, commits, tip", [
    ("nothing on it", [], BASE),
    ("a commit it can't see", chain(3), sha(0x9999)),
    ("a plain commit on top", chain(3) + [
        {"sha": sha(0x5000), "parents": [{"sha": sha(0x1003)}],
         "commit": {"message": "one more thing"}}], sha(0x5000)),
    ("a merge that names nobody", [merge(3, BASE, subject="Merge branch 'x'")], sha(0x1003)),
    ("one member twice", chain(3) + [
        {**merge(3, sha(0x1003)), "sha": sha(0x5000)}], sha(0x5000)),
    ("three parents", [{**merge(3, BASE), "parents": [
        {"sha": BASE}, {"sha": sha(3)}, {"sha": sha(4)}]}], sha(0x1003)),
    ("another base", [merge(3, sha(0xBAD))], sha(0x1003)),
    ("a loop", [merge(3, sha(0x1003))], sha(0x1003)),
])
def test_a_branch_that_holds_anything_else_is_refused(name, commits, tip):
    with pytest.raises(ChainError):
        merge_set.read_chain(commits, BASE, tip)


# ---------------------------------------------------------------------------
# The last look before `main` moves
# ---------------------------------------------------------------------------

MEMBERS = [Member(3, sha(3)), Member(7, sha(7))]


def live(**changes) -> dict:
    states = {n: {"state": "open", "draft": False, "head": sha(n), "base": "main",
                  "decision": "merge"} for n in (3, 7)}
    for key, value in changes.items():
        states[7][key] = value
    return states


def refusal(states=None, *, size=4, tested=BASE, now=BASE, members=MEMBERS):
    return merge_set.landing_refusal(members, states or live(), size=size,
                                     tested_on=tested, main_now=now, base_ref="main")


def test_a_green_set_whose_members_still_stand_may_land():
    assert refusal() == ""


@pytest.mark.parametrize("change, word", [
    ({"state": "closed"}, "#7 is closed"), ({"draft": True}, "#7 is a draft"),
    ({"draft": None}, "#7"), ({"head": sha(8)}, "#7 has moved"),
    ({"base": "release"}, "#7"), ({"decision": "wait"}, "#7"),
    ({"decision": ""}, "#7"), ({"decision": None}, "#7"),
])
def test_one_member_that_changed_stops_the_whole_set(change, word):
    assert word in refusal(live(**change))


def test_a_member_nobody_read_stops_the_set():
    states = live()
    del states[7]
    assert "#7" in refusal(states)


def test_a_main_that_moved_stops_the_set():
    assert "main" in refusal(now=sha(0xF00))
    assert "main" in refusal(now="")


def test_switching_it_off_drops_a_set_in_progress():
    assert "switched off" in refusal(size=1)


def test_a_lowered_setting_drops_a_bigger_set():
    assert refusal(size=2) == ""
    three = MEMBERS + [Member(1, sha(1))]
    states = {**live(), 1: {**live()[3], "head": sha(1)}}
    assert refusal(states, members=three) == ""
    assert "3" in refusal(states, members=three, size=2)


# ---------------------------------------------------------------------------
# Its branch and its description
# ---------------------------------------------------------------------------

def test_the_branch_is_one_exact_shape():
    assert merge_set.set_branch(41) == "bot/merge-set-41"
    assert merge_set.set_generation("bot/merge-set-41") == 41


@pytest.mark.parametrize("branch", [
    "bot/merge-set-", "bot/merge-set-0", "bot/merge-set-041", "bot/merge-set-4x",
    "bot/merge-set-4/x", "x/bot/merge-set-4", "bot/merge-set-4\n", "bot/merge-sets-4", "", None])
def test_a_name_that_only_looks_like_one_is_not(branch):
    assert merge_set.set_generation(branch) is None


def test_the_description_lists_each_push_its_commit_and_its_approver():
    text = merge_set.describe(MEMBERS, {3: "bureau-qa[bot]", 7: ""}, BASE)
    assert f"| #3 | `{sha(3)}` | bureau-qa[bot] |" in text
    assert f"| #7 | `{sha(7)}` | not reviewed yet: this project reviews after the merge |" in text
    assert BASE in text


def test_a_website_change_puts_its_line_first():
    line = "What's new: improved, everyone: The page is clearer."
    assert merge_set.describe(MEMBERS, {}, BASE, whats_new=line).splitlines()[0] == line
