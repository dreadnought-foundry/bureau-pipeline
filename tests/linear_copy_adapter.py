"""The old one-card reads, answering `door_reads`' Linear copies (DRE-9557).

Until DRE-9557 four functions sent Linear one `issue(id: …)` read of their
own: `epic_cap.read_epic` (`EPIC_QUERY`), `mid_epic.read_epic`
(`_EPIC_QUERY`), `epic_todo_gate.lane_before_todo` (its 50-entry history)
and `rereview_watch._state_history` (`_HISTORY_QUERY`, paged). Each now reads
through `door_reads`, whose Linear copies send their own queries: the card by
number (`door_reads._CARDS_QUERY`), its children a page at a time
(`_CHILDREN_QUERY`) and its lane history by number (`_HISTORY_QUERY`).

Many suites drive those functions through a fake `gql` written against the
old read. `through_copies(gql, legacy)` wraps such a fake: a copy's query is
answered by asking the fake the `legacy` read for each card it names and
reshaping that answer into the copy's, and every other query goes to the fake
unchanged. The legacy texts below are the four reads exactly as they were
sent, kept here as the record of what each fake was written to answer.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import door_reads  # noqa: E402

#: `epic_cap.EPIC_QUERY`, as it was.
EPIC_CAP = """query($id: String!) { issue(id: $id) {
           identifier title priority createdAt state { name }
           history(last: 250) { nodes { createdAt toState { name } } }
           children(first: 250) { nodes { state { name } } }
         } }"""
#: `mid_epic._EPIC_QUERY`, as it was.
MID_EPIC = """query($id: String!) { issue(id: $id) {
     id identifier description state { name }
     children(first: 250) { nodes { identifier createdAt state { name } } }
     history(first: 50) { nodes { createdAt toState { name } } }
   } }"""
#: `epic_todo_gate.lane_before_todo`'s read, as it was.
TODO_GATE = """query($id: String!) { issue(id: $id) {
                 history(first: 50) { nodes {
                   fromState { name } toState { name }
                 } } } }"""
#: `rereview_watch._HISTORY_QUERY`, as it was: paged on `$after`.
STATE_HISTORY = """query($id: String!, $after: String) { issue(id: $id) {
     history(first: 100, after: $after) {
       nodes { createdAt fromState { name } toState { name } }
       pageInfo { hasNextPage endCursor }
     } } }"""

_CARDS_PREFIX = door_reads._CARDS_QUERY.split("%s")[0]
_CHILDREN_PREFIX = door_reads._CHILDREN_QUERY.split("%s")[0]


def copy_kind(query: str) -> str | None:
    """`cards`, `children` or `lane-history` for a `door_reads` copy's
    query, None for any other."""
    if query.startswith(_CHILDREN_PREFIX):
        return "children"
    if "$numbers" in query and "includeArchived: true" in query and "history(first:" in query:
        return "lane-history"
    if query.startswith(_CARDS_PREFIX):
        return "cards"
    return None


def _first(query: str, field: str) -> int:
    match = re.search(field + r"\(first:\s*(\d+)", query)
    return int(match.group(1)) if match else 50


def _ident(number) -> str:
    return f"{door_reads.TEAM_KEY}-{int(number)}"


def through_copies(gql, legacy: str, *, rest=None, kinds=("cards", "children", "lane-history")):
    """`gql`, answering `door_reads`' copies through the `legacy` read.

    `kinds` are the copies answered so; any other copy's query goes to `gql`
    unchanged, as every query that is no copy's does — a fake that already
    answers the cards copy for another reader keeps answering it.

    `rest` is the transport the children and lane-history copies ask the
    legacy read of, `gql` when None: a fake that does something once per read
    of the card (a writer run between two reads) hands one that does not, so
    the three copies of one read are one read to it."""

    def issue(ident: str, kind: str = "cards") -> dict | None:
        ask = gql if rest is None or kind == "cards" else rest
        if "$after" not in legacy:
            return ((ask(legacy, {"id": ident}) or {}).get("issue"))
        # The paged read, followed to its end as its reader followed it.
        nodes: list = []
        after = None
        found = None
        while True:
            found = (ask(legacy, {"id": ident, "after": after}) or {}).get("issue")
            history = (found or {}).get("history") or {}
            nodes += history.get("nodes") or []
            info = history.get("pageInfo") or {}
            if not info.get("hasNextPage") or not info.get("endCursor"):
                break
            after = info["endCursor"]
        return None if found is None else {**found, "history": {"nodes": nodes}}

    def answer(query, variables=None, **kw):
        kind = copy_kind(query)
        if kind not in kinds:
            kind = None
        variables = dict(variables or {})
        if kind == "cards":
            nodes = []
            for number in variables.get("numbers") or []:
                got = issue(_ident(number))
                if got:
                    nodes.append(_card(got))
            return {"issues": {"nodes": nodes}}
        if kind == "children":
            got = issue(variables["id"], kind)
            if got is None:
                return {"issue": None}
            kids = [{**_card(child), "trashed": None}
                    for child in ((got.get("children") or {}).get("nodes") or [])]
            return {"issue": {"children": {"pageInfo": {"hasNextPage": False,
                                                        "endCursor": None},
                                           "nodes": kids}}}
        if kind == "lane-history":
            first = _first(query, "history")
            nodes = []
            for number in variables.get("numbers") or []:
                got = issue(_ident(number), kind)
                if got is None:
                    continue
                entries = [{"createdAt": e.get("createdAt"), "fromState": e.get("fromState"),
                            "toState": e.get("toState")}
                           for e in ((got.get("history") or {}).get("nodes") or [])]
                nodes.append({"identifier": _ident(number), "history": {
                    "pageInfo": {"hasNextPage": len(entries) > first},
                    "nodes": entries[:first]}})
            return {"issues": {"nodes": nodes}}
        return gql(query, variables, **kw)

    return answer


def _card(node: dict) -> dict:
    """`node` with every field a `/cards` node carries that it lacks. A node
    the legacy read answered with no identifier keeps none, so the copy finds
    no card in it, as it would find none in Linear's."""
    return {
        "id": node.get("id"), "identifier": node.get("identifier"),
        "title": node.get("title"), "description": node.get("description"),
        "createdAt": node.get("createdAt"), "updatedAt": node.get("updatedAt"),
        "priority": node.get("priority"), "state": node.get("state"),
        "labels": node.get("labels") or {"nodes": []}, "parent": node.get("parent"),
        "children": {"nodes": []},
        # The legacy reads selected no thread: one the copy is handed is
        # never read as whole, so a count is read by identifier, as it was.
        "comments": node.get("comments") or {
            "pageInfo": {"hasNextPage": True, "endCursor": None}, "nodes": []},
    }
