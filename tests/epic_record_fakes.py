"""The epic record's children and lane-history copies, answered off the card (DRE-9554).

Since DRE-9554 the sweep's epic record (`reconcile._read_epic_records`) and
its blocker-epic read (`reconcile._blocker_epic`) read an epic in three
parts: its own fields through `door_reads.cards`, its children through
`door_reads.children`, its lane moves through `door_reads.lane_history`. In
mode `off` each is its Linear copy.

The suites written before that serve an epic as ONE node carrying its
`children { nodes }` and `history { nodes }` — the shape the record's single
Linear query (`EPIC_RECORD_GQL`) selected. `children_and_history_off_the_card`
lets each keep that fake: `door_reads.linear_children` and
`door_reads.linear_lane_history` read the card through
`door_reads.linear_cards`, so through the suite's own Linear fake — one
request each, as the real copies spend one — and answer with the children
and the lane moves that card node carries, in the shapes the copies return.
"""
from __future__ import annotations

import door_reads
import linear_ops
import reconcile


def _cards(ids, lops):
    return door_reads.linear_cards(list(ids), comments=reconcile.EPIC_RECORD_COMMENTS,
                                   relations=True, lops=lops)


def children_and_history_off_the_card(monkeypatch) -> None:
    """Answer the two copies off the card node the suite's fake serves."""

    def linear_children(identifier, *, comments=0, relations=False, include_archived=False,
                        lops=None):
        found = _cards([identifier], lops or linear_ops)
        if not found:
            raise linear_ops.LinearError(f"{identifier}: Linear returned no card — "
                                         "its children cannot be read")
        nodes = [dict(n) for n in ((found[0].get("children") or {}).get("nodes") or [])]
        if not include_archived:
            nodes = [n for n in nodes if ((n.get("state") or {}).get("name")) != "Archived"]
        return sorted(nodes, key=lambda n: (str(n.get("createdAt") or ""),
                                            str(n.get("identifier") or "")))

    def linear_lane_history(ids, *, first=50, lops=None):
        wanted = door_reads._identifiers(ids)
        found = {str(n.get("identifier") or "").upper(): n
                 for n in _cards(wanted, lops or linear_ops)}
        out = []
        for ident in wanted:
            if ident not in found:
                raise linear_ops.LinearError(f"{ident}: Linear returned no card — "
                                             "its lane history cannot be read")
            history = found[ident].get("history") or {}
            out.append({"identifier": ident, "history": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [{"createdAt": e.get("createdAt"), "fromState": e.get("fromState"),
                           "toState": e.get("toState")}
                          for e in history.get("nodes") or [] if e.get("toState")]}})
        return out

    monkeypatch.setattr(door_reads, "linear_children", linear_children)
    monkeypatch.setattr(door_reads, "linear_lane_history", linear_lane_history)
