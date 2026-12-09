"""An initiative's signed mandate, read by code, or read as none (DRE-9947).

A mandate is one comment on the Linear initiative itself, holding one fenced
block with the info-string `mandate` and one JSON object of seven keys. It is
live only when it is signed, posted by one of the CEO's declared Linear ids
(`green_light_reply.ceo_user_ids()`), names this initiative, is well formed,
and has not ended in PT. Everything else is no live mandate, with the reason.

Linear's editor may drop or rewrite a code block's language, so `parse` also
reads a block with no info-string, or another one, whose text carries both
`"initiative"` and `"status"`.

`mandate.read` fetches the comments of many initiatives in one paged read. The
tests fake Linear's client at `linear_ops.gql` and answer the way Linear does:
the `initiative` filter applied to a fixture that also holds comments under an
initiative's updates (`Comment.initiativeUpdate`), which the filter never
returns, at most `first` comments per page with a cursor.

No real Linear user id is used: every author below is made up.

Run: python3 -m pytest tests/test_mandate.py -v
"""

from __future__ import annotations

import ast
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "mandate.py"
sys.path.insert(0, str(SCRIPTS))

import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402

NAME = "DeltaSolv MVP"
CEO = "made-up-ceo-id"
OTHER = "made-up-other-id"
CEO_IDS = frozenset({CEO})
ON = date(2026, 12, 9)

SIGNED = {"initiative": NAME, "status": "signed", "epics": 2,
          "cards_per_epic": 12, "repos": ["deltasolv", "foundry"],
          "ends": "2026-12-31", "kept_acts": []}


def _body(obj=None, *, info="mandate", raw=None, before="Signed.\n\n") -> str:
    text = raw if raw is not None else json.dumps(obj if obj is not None else SIGNED)
    return f"{before}```{info}\n{text}\n```\n"


def _comment(body: str, *, cid="c1", at="2026-12-09T17:00:00.000Z", user=CEO) -> dict:
    return {"id": cid, "createdAt": at, "body": body,
            "user": {"id": user} if user else None}


def _live(comments, on=ON, name=NAME):
    return mandate.live(name, comments, ceo_ids=CEO_IDS, on=on)


# --------------------------------------------------------------------------- #
# a signed mandate is read into its limits                                     #
# --------------------------------------------------------------------------- #


def test_a_signed_mandate_from_a_declared_ceo_id_is_read_into_its_limits():
    got = _live([_comment(_body(), cid="c-signed", at="2026-12-08T20:00:00.000Z")])
    assert isinstance(got, mandate.Mandate), got
    assert got.initiative == NAME
    assert got.epics == 2
    assert got.cards_per_epic == 12
    assert got.repos == ("deltasolv", "foundry")
    assert got.ends == date(2026, 12, 31)
    assert got.kept_acts == ()
    assert got.standing is False
    assert got.comment_id == "c-signed"
    assert got.signed_at == "2026-12-08T20:00:00.000Z"


def test_kept_acts_are_read_when_named():
    obj = dict(SIGNED, kept_acts=["aws-access", "github-secrets"])
    got = _live([_comment(_body(obj))])
    assert got.kept_acts == ("aws-access", "github-secrets")


def test_live_takes_the_initiative_as_read_by_epic_initiative():
    import epic_initiative
    it = epic_initiative.Initiative("init-1", NAME, "Active", None)
    got = mandate.live(it, [_comment(_body())], ceo_ids=CEO_IDS, on=ON)
    assert isinstance(got, mandate.Mandate)


# --------------------------------------------------------------------------- #
# each way a comment is not a live mandate — one test each                     #
# --------------------------------------------------------------------------- #


def test_an_unsigned_draft_is_no_live_mandate():
    got = _live([_comment(_body(dict(SIGNED, status="draft")))])
    assert got == mandate.NoMandate("draft, not signed")


def test_a_signed_comment_from_another_author_is_no_live_mandate():
    got = _live([_comment(_body(), user=OTHER)])
    assert got == mandate.NoMandate("not posted by the CEO")


def test_a_signed_comment_with_no_author_is_no_live_mandate():
    got = _live([_comment(_body(), user=None)])
    assert got == mandate.NoMandate("not posted by the CEO")


def test_a_dated_mandate_that_ended_the_day_before_is_expired():
    got = _live([_comment(_body(dict(SIGNED, ends="2026-12-08")))])
    assert got == mandate.NoMandate("expired on 2026-12-08")


def test_a_block_naming_another_initiative_is_not_this_initiatives_mandate():
    got = _live([_comment(_body(dict(SIGNED, initiative="Forge")))])
    assert got == mandate.NoMandate("names another initiative")


def test_a_malformed_block_reads_malformed_with_what():
    got = _live([_comment(_body(dict(SIGNED, cards_per_epic=13)))])
    assert isinstance(got, mandate.NoMandate)
    assert got.reason.startswith("malformed: ")
    assert "cards_per_epic" in got.reason


@pytest.mark.parametrize("change, what", [
    ({"epics": 0}, "epics"),
    ({"epics": True}, "epics"),
    ({"epics": 1.5}, "epics"),
    ({"cards_per_epic": 0}, "cards_per_epic"),
    ({"repos": ["no-such-repo"]}, "repos"),
    ({"repos": "deltasolv"}, "repos"),
    ({"ends": "2026-13-01"}, "ends"),
    ({"ends": "forever"}, "ends"),
    ({"kept_acts": ["launch-missiles"]}, "kept_acts"),
    ({"status": "approved"}, "status"),
    ({"initiative": ""}, "initiative"),
])
def test_each_key_is_checked(change, what):
    got = _live([_comment(_body(dict(SIGNED, **change)))])
    assert isinstance(got, mandate.NoMandate)
    assert got.reason.startswith("malformed: ") and what in got.reason, got.reason


def test_a_missing_key_is_malformed():
    obj = {k: v for k, v in SIGNED.items() if k != "kept_acts"}
    got = _live([_comment(_body(obj))])
    assert got.reason.startswith("malformed: ") and "kept_acts" in got.reason


def test_an_unknown_eighth_key_is_malformed_and_never_live():
    obj = {**SIGNED, "approved_by": "x"}
    refused = mandate.NoMandate("malformed: unknown key approved_by")
    assert mandate.parse(_body(obj)) == refused
    assert _live([_comment(_body(obj), user=CEO)]) == refused


def test_a_block_that_is_not_one_json_object_is_malformed():
    got = _live([_comment(_body(raw=json.dumps([SIGNED])))])
    assert got.reason.startswith("malformed: ")


def test_no_comment_at_all_is_no_mandate_comment():
    assert _live([]) == mandate.NoMandate("no mandate comment")


def test_comments_with_no_block_are_no_mandate_comment():
    got = _live([_comment("Looks good to me."),
                 _comment("```\nprint('hi')\n```", cid="c2")])
    assert got == mandate.NoMandate("no mandate comment")


# --------------------------------------------------------------------------- #
# the end day is read in PT                                                    #
# --------------------------------------------------------------------------- #


def test_a_dated_mandate_is_live_on_its_end_day_and_not_the_day_after():
    comments = [_comment(_body(dict(SIGNED, ends="2026-12-31")))]
    assert isinstance(_live(comments, on=date(2026, 12, 31)), mandate.Mandate)
    assert _live(comments, on=date(2027, 1, 1)) == mandate.NoMandate("expired on 2026-12-31")


def test_the_end_day_is_the_day_in_pt_not_in_utc():
    comments = [_comment(_body(dict(SIGNED, ends="2026-12-31")))]
    # 07:30 UTC on Jan 1 is 23:30 PT on Dec 31: still the end day.
    late_pt = datetime(2027, 1, 1, 7, 30, tzinfo=timezone.utc)
    assert isinstance(_live(comments, on=late_pt), mandate.Mandate)
    # 08:30 UTC on Jan 1 is 00:30 PT on Jan 1: the day after.
    next_pt = datetime(2027, 1, 1, 8, 30, tzinfo=timezone.utc)
    assert _live(comments, on=next_pt) == mandate.NoMandate("expired on 2026-12-31")


def test_a_standing_mandate_never_expires():
    comments = [_comment(_body(dict(SIGNED, ends="standing")))]
    got = _live(comments, on=date(2099, 1, 1))
    assert isinstance(got, mandate.Mandate)
    assert got.standing is True
    assert got.ends == "standing"


# --------------------------------------------------------------------------- #
# several comments: the newest live one wins, and the reason is the newest's   #
# --------------------------------------------------------------------------- #


def test_of_two_live_comments_the_newer_wins():
    older = _comment(_body(dict(SIGNED, epics=1)), cid="old", at="2026-12-01T10:00:00.000Z")
    newer = _comment(_body(dict(SIGNED, epics=3)), cid="new", at="2026-12-05T10:00:00.000Z")
    for order in ([older, newer], [newer, older]):
        got = _live(order)
        assert got.comment_id == "new" and got.epics == 3


def test_a_live_mandate_wins_over_a_newer_dead_comment():
    live = _comment(_body(), cid="live", at="2026-12-01T10:00:00.000Z")
    draft = _comment(_body(dict(SIGNED, status="draft")), cid="draft",
                     at="2026-12-05T10:00:00.000Z")
    assert _live([draft, live]).comment_id == "live"


def test_with_none_live_the_newest_blocks_reason_is_given():
    draft = _comment(_body(dict(SIGNED, status="draft")), cid="draft",
                     at="2026-12-01T10:00:00.000Z")
    broken = _comment(_body(dict(SIGNED, epics=-1)), cid="broken",
                      at="2026-12-05T10:00:00.000Z")
    chatter = _comment("Thanks, will look.", cid="chat", at="2026-12-07T10:00:00.000Z")
    got = _live([draft, broken, chatter])
    assert isinstance(got, mandate.NoMandate)
    assert got.reason.startswith("malformed: "), got.reason
    assert got.reason != "draft, not signed"


def test_with_none_live_and_no_block_the_reason_is_no_mandate_comment():
    got = _live([_comment("Thanks.", cid="a"), _comment("More soon.", cid="b")])
    assert got == mandate.NoMandate("no mandate comment")


# --------------------------------------------------------------------------- #
# parse — the info-string may not survive Linear's editor                      #
# --------------------------------------------------------------------------- #


def test_parse_reads_a_mandate_block():
    assert mandate.parse(_body()) == SIGNED


def test_parse_reads_nothing_from_a_body_with_no_block():
    assert mandate.parse("no fences here") is None
    assert mandate.parse("") is None
    assert mandate.parse(None) is None


def test_a_block_with_no_info_string_reads_as_the_same_live_mandate():
    base = _live([_comment(_body())])
    got = _live([_comment(_body(info=""))])
    assert got == base and isinstance(got, mandate.Mandate)


def test_a_json_block_reads_as_the_same_live_mandate():
    base = _live([_comment(_body())])
    got = _live([_comment(_body(info="json"))])
    assert got == base and isinstance(got, mandate.Mandate)


def test_a_bare_block_without_the_initiative_key_is_not_a_mandate_block():
    obj = {k: v for k, v in SIGNED.items() if k != "initiative"}
    body = _body(obj, info="")
    assert mandate.parse(body) is None
    assert _live([_comment(body)]) == mandate.NoMandate("no mandate comment")


def test_a_bare_block_with_both_keys_but_not_json_is_malformed():
    raw = '{"initiative": "DeltaSolv MVP", "status": "signed", epics: 2'
    got = _live([_comment(_body(raw=raw, info=""))])
    assert isinstance(got, mandate.NoMandate)
    assert got.reason.startswith("malformed: ")


def test_a_mandate_block_that_is_not_json_is_malformed():
    got = mandate.parse(_body(raw="epics two please"))
    assert isinstance(got, mandate.NoMandate) and got.reason.startswith("malformed: ")


def test_a_tilde_fence_and_an_indented_fence_are_read():
    text = json.dumps(SIGNED)
    assert mandate.parse(f"~~~mandate\n{text}\n~~~") == SIGNED
    assert mandate.parse(f"  ```mandate\n  {text}\n  ```") == SIGNED


def test_a_mandate_block_is_preferred_over_an_earlier_bare_block():
    other = dict(SIGNED, initiative="Forge")
    body = (f"```\n{json.dumps(other)}\n```\n\n```mandate\n{json.dumps(SIGNED)}\n```")
    assert mandate.parse(body) == SIGNED


# --------------------------------------------------------------------------- #
# draft_body                                                                   #
# --------------------------------------------------------------------------- #


def test_draft_body_renders_a_block_parse_reads_back_unchanged():
    body = mandate.draft_body(NAME, epics=2, cards_per_epic=12,
                              repos=["deltasolv", "foundry"], ends="2026-12-31",
                              kept_acts=[])
    assert mandate.parse(body) == dict(SIGNED, status="draft")
    assert "```mandate\n" in body


def test_draft_body_is_the_contracts_shape_word_for_word():
    body = mandate.draft_body(NAME, epics=2, cards_per_epic=12,
                              repos=["deltasolv", "foundry"], ends="2026-12-31",
                              kept_acts=[])
    expected = ('```mandate\n'
                '{"initiative": "DeltaSolv MVP", "status": "draft", "epics": 2, '
                '"cards_per_epic": 12, "repos": ["deltasolv", "foundry"], '
                '"ends": "2026-12-31", "kept_acts": []}\n'
                '```')
    assert expected in body


def test_draft_body_takes_a_date_and_standing():
    body = mandate.draft_body(NAME, epics=1, cards_per_epic=1, repos=["foundry"],
                              ends=date(2027, 2, 1), kept_acts=["aws-access"])
    assert mandate.parse(body)["ends"] == "2027-02-01"
    body = mandate.draft_body(NAME, epics=1, cards_per_epic=1, repos=["foundry"],
                              ends="standing")
    assert mandate.parse(body)["ends"] == "standing"


def test_draft_body_refuses_a_mandate_parse_would_call_malformed():
    with pytest.raises(ValueError, match="cards_per_epic"):
        mandate.draft_body(NAME, epics=1, cards_per_epic=20, repos=["foundry"],
                           ends="standing")


def test_a_draft_body_is_never_live():
    body = mandate.draft_body(NAME, epics=1, cards_per_epic=1, repos=["foundry"],
                              ends="standing")
    assert _live([_comment(body)]) == mandate.NoMandate("draft, not signed")


# --------------------------------------------------------------------------- #
# read — one paged read, grouped by initiative                                #
# --------------------------------------------------------------------------- #


def _fixture() -> list[dict]:
    """Comments as Linear holds them: on initiatives, under an initiative's
    update (which the `initiative` filter does not return), and on issues."""
    out = []
    for n in range(130):
        out.append({"id": f"a{n}", "createdAt": f"2026-12-01T00:{n // 60:02d}:{n % 60:02d}.000Z",
                    "body": f"note {n}", "user": {"id": OTHER},
                    "initiative": {"id": "init-a", "name": "A"}, "initiativeUpdate": None})
    out.append({"id": "b1", "createdAt": "2026-12-02T00:00:00.000Z", "body": _body(),
                "user": {"id": CEO}, "initiative": {"id": "init-b", "name": NAME},
                "initiativeUpdate": None})
    out.append({"id": "u1", "createdAt": "2026-12-03T00:00:00.000Z", "body": _body(),
                "user": {"id": CEO}, "initiative": None,
                "initiativeUpdate": {"id": "upd-b", "initiative": {"id": "init-b"}}})
    out.append({"id": "i1", "createdAt": "2026-12-03T00:00:00.000Z", "body": "on a card",
                "user": {"id": CEO}, "initiative": None, "initiativeUpdate": None})
    return out


class FakeLinear:
    """Answers `comments(first: N, after: $after, filter: …)` the way Linear
    does: the `initiative` filter over the fixture, newest first, N a page."""

    def __init__(self, comments):
        self.comments = comments
        self.calls: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_):
        variables = dict(variables or {})
        self.calls.append((query, variables))
        flat = " ".join(query.split())
        if "filter: {initiative: {id: {in: $ids}}}" in flat:
            ids = set(variables["ids"])
            keep = [c for c in self.comments if (c["initiative"] or {}).get("id") in ids]
        elif "filter: {initiative: {null: false}}" in flat:
            keep = [c for c in self.comments if c["initiative"] is not None]
        else:  # pragma: no cover - a query the fake does not know
            raise AssertionError(f"unexpected filter: {flat}")
        keep.sort(key=lambda c: c["createdAt"], reverse=True)
        first = int(re.search(r"comments\(\s*first:\s*(\d+)", flat).group(1))
        start = int(variables.get("after") or 0)
        page = keep[start:start + first]
        more = start + first < len(keep)
        nodes = [{k: c[k] for k in ("id", "createdAt", "body", "user", "initiative")}
                 for c in page]
        return {"comments": {"nodes": nodes, "pageInfo": {
            "hasNextPage": more, "endCursor": str(start + first) if more else None}}}


def test_read_reads_several_initiatives_in_one_paged_read_with_the_id_filter():
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = mandate.read(["init-a", "init-b", "init-empty"])

    queries = {q for q, _ in fake.calls}
    assert len(queries) == 1, "one paged read, one query"
    assert len(fake.calls) == 2, "130 + 1 comments is two pages of 100"
    flat = " ".join(next(iter(queries)).split())
    assert "comments(first: 100, after: $after, filter: {initiative: {id: {in: $ids}}})" in flat
    assert "pageInfo { hasNextPage endCursor }" in flat
    for field in ("id", "createdAt", "body", "user { id }", "initiative { id"):
        assert field in flat
    assert all(v["ids"] == ["init-a", "init-b", "init-empty"] for _, v in fake.calls)

    assert set(got) == {"init-a", "init-b", "init-empty"}
    assert len(got["init-a"]) == 130
    assert [c["id"] for c in got["init-b"]] == ["b1"]
    assert got["init-empty"] == []


def test_a_comment_under_an_initiatives_update_is_not_given_to_live():
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = mandate.read(["init-b"])
    ids = [c["id"] for cs in got.values() for c in cs]
    assert "u1" not in ids
    assert ids == ["b1"]


def test_read_with_no_ids_reads_every_initiatives_comments_with_the_null_filter():
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = mandate.read()
    flat = " ".join(fake.calls[0][0].split())
    assert "comments(first: 100, after: $after, filter: {initiative: {null: false}})" in flat
    assert all("ids" not in v for _, v in fake.calls)
    assert set(got) == {"init-a", "init-b"}
    ids = [c["id"] for cs in got.values() for c in cs]
    assert "u1" not in ids and "i1" not in ids
    assert len(ids) == 131


def test_read_of_no_initiative_sends_nothing():
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        assert mandate.read([]) == {}
    assert fake.calls == []


def test_a_comment_linear_returns_without_an_initiative_is_dropped():
    """Defense in depth: were the filter ever loosened, a record with no
    initiative still never reaches `live`."""
    stray = {"comments": {"nodes": [
        {"id": "x", "createdAt": "2026-12-01T00:00:00.000Z", "body": "", "user": None,
         "initiative": None}], "pageInfo": {"hasNextPage": False, "endCursor": None}}}
    with mock.patch.object(linear_ops, "gql", return_value=stray):
        assert mandate.read() == {}


def test_read_then_live_finds_the_mandate():
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = mandate.read(["init-b"])
    m = mandate.live(NAME, got["init-b"], ceo_ids=CEO_IDS, on=ON)
    assert isinstance(m, mandate.Mandate) and m.comment_id == "b1"


def test_only_read_sends_linear_anything():
    """The ledger lists `mandate.read` and no other site."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    owners = []
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call)
                        and isinstance(node.func, (ast.Attribute, ast.Name))
                        and getattr(node.func, "attr", getattr(node.func, "id", None))
                        in ("gql", "gql_paged")):
                    owners.append(fn.name)
    assert owners and set(owners) == {"read"}


# --------------------------------------------------------------------------- #
# the CEO's ids are the declared ones, never restated                          #
# --------------------------------------------------------------------------- #


def test_the_author_check_reuses_green_light_reply_ceo_user_ids():
    assert mandate.ceo_user_ids is green_light_reply.ceo_user_ids


def test_the_module_commits_no_linear_user():
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text)
    assert not re.search(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}", text)


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def test_show_prints_a_live_mandate(capsys):
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql), \
            mock.patch.object(mandate, "ceo_user_ids", return_value=CEO_IDS):
        assert mandate.main(["show", NAME, "--on", "2026-12-09"]) == 0
    line, = capsys.readouterr().out.splitlines()
    assert line.startswith(f"mandate: {NAME} live — ")
    assert "epics 2" in line and "cards_per_epic 12" in line
    assert "deltasolv, foundry" in line and "ends 2026-12-31" in line


def test_show_prints_none_with_the_reason(capsys):
    fake = FakeLinear(_fixture())
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql), \
            mock.patch.object(mandate, "ceo_user_ids", return_value=CEO_IDS):
        assert mandate.main(["show", "A", "--on", "2026-12-09"]) == 0
        assert mandate.main(["show", "Nobody's", "--on", "2026-12-09"]) == 0
        assert mandate.main(["show", NAME, "--on", "2027-01-01"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "mandate: A none — no mandate comment",
        "mandate: Nobody's none — no mandate comment",
        f"mandate: {NAME} none — expired on 2026-12-31",
    ]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))
