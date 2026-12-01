#!/usr/bin/env python3
"""One module reads through the read door with Linear behind it (DRE-9307).

The six reader cards after this one (DRE-9308 to DRE-9313) move readers off
their own Linear queries and onto these functions. Moving a reader is then a
swap of its query for one call, and the switch-off (DRE-9179) has five
functions to remove instead of a fallback branch in every reader it moved.

## The door-first reads

`cards`, `board`, `dependents`, `search` and `workflow_states` each ask the
door first and fall back to their Linear copy. Each returns the nodes, never a
`bureau_read.DoorRead`.

* Mode `on` with the door in use: the door answers. A `ReadUnknown` whose
  `skip` is true is raised to the caller, which skips its phase as it does
  today, and Linear is not asked. A `ReadUnknown` that is not a skip reads the
  copy: `bureau_read` has already printed that read's `read-fallback:` line.
  Any other exception from the door is named here as `unavailable`, then the
  copy is read.
* Mode `on` with the door stopped (`bureau_read.enabled()` false): the read is
  named here with the reason the door stopped, then the copy is read.
* Mode `off` or `shadow`: the copy is read and nothing is printed.

`cards` with `max_age=None` takes the step's `BUREAU_READ_CARD_MAX_AGE`
(`linear_ops._card_max_age()`); a step that sets none is named
`reason=no-max-age` in mode `on` and reads the copy, so it is never a silent
read. `cards` also holds the door's answer to the card's floor
(`linear_ops._card_floor`: `seen_after`, else `BUREAU_READ_CARD_SEEN_AFTER`,
and this job's own writes to the card): an answer older than the latest floor
of the ids asked is named `reason=older-than-needed` and the copy is read.
`floor=False` skips that, for a read of what never changes.

`scope` on `board` and `search` is the door's own: `repo` for this repo's
cards, `fleet` for the whole team, which the door serves to steward repos
only. A refused `fleet` read is UNKNOWN for that one read, so it reads the
copy under its `read-fallback:` line and the door stays in use.

`lops` is a Linear module (`gql`, `gql_paged`), `linear_ops` when None, so a
reader that is handed one keeps passing it.

## The Linear copies

`linear_cards`, `linear_board`, `linear_dependents`, `linear_search` and
`linear_workflow_states` are the ONLY functions here whose own code sends
Linear a read, so `scripts/check_linear_reads.py` names exactly these five
sites, each on `config/linear-direct-reads.json`. Each returns nodes in exactly
the door's shape — `bureau_read.CARD_FIELDS` (and `RELATION_FIELDS`),
`SEARCH_FIELDS`, `WORKFLOW_STATE_FIELDS` — so a reader takes a copy's node as
it takes the door's; `tests/test_read_door_shape_parity.py` derives each
selection from the text the copy sends and holds it to those trees.

A copy run in a process whose environment carries no `BUREAU_READ` prints one
line before it reads, through `bureau_read`'s own printer, so a step that never
passes the door's mode is named and never silent:

    read-fallback: reader="<workflow> / <job> / <script>" read=<read> reason=mode-unset

A `BUREAU_READ` of `off` or `shadow` prints nothing, as the door's design says,
and so does `on`, where the door-first read or the reader's own door branch has
already named the read.
"""
from __future__ import annotations

import os
import re
import sys

import bureau_read
import linear_ops

#: The reason a copy names a step that sets no `BUREAU_READ` at all.
MODE_UNSET = "mode-unset"
#: The reason `cards` names a step that sets no `BUREAU_READ_CARD_MAX_AGE`
#: when its caller passed none either.
NO_MAX_AGE = "no-max-age"

#: The one team the door serves, and how its card numbers are read.
TEAM_KEY = "DRE"
_CARD_ID = re.compile(r"(?P<team>[A-Z]+)-(?P<number>[0-9]+)")
#: How many cards one `linear_cards` request asks Linear for.
CARDS_PER_REQUEST = 50
#: How deep one page of a whole thread, or of a card's own relations, is read.
PAGE = 100
#: How many relations a card node carries inline — the backlog read's own page
#: (`reconcile.INVERSE_PAGE`). A card past it says so in `hasNextPage`, which
#: every reader takes as unknown, as it does off the board read today.
INVERSE_PAGE = 20

#: The card's own fields, `bureau_read.CARD_FIELDS` without its comments.
_CARD_GQL = """id identifier title description createdAt updatedAt priority
             state { name } labels { nodes { name } }
             parent { identifier state { name } }
             children(first: 1) { nodes { id } }"""
_INVERSE_RELATIONS_GQL = """inverseRelations(first: %d) {
               pageInfo { hasNextPage endCursor }
               nodes { type issue { identifier state { name } } }
             }""" % INVERSE_PAGE

_CARDS_QUERY = """query($numbers: [Float!]) {
           issues(first: %d, filter: {
             team: {key: {eq: "%s"}},
             number: {in: $numbers}
           }) { nodes {
             %%s
           } } }""" % (CARDS_PER_REQUEST, TEAM_KEY)

_BOARD_QUERY = """query($states: [String!]!, $after: String) {
           issues(first: 100, after: $after, filter: {
             team: {key: {eq: "%s"}},
             state: {name: {in: $states}}
           }) { nodes {
             %%s
           } pageInfo { hasNextPage endCursor } } }""" % TEAM_KEY

#: A card's own relations, read to the end: the side that is not the card is
#: what it blocks, read the way `merge_sweep_gate.dependents` reads it.
_RELATIONS_QUERY = """query($id: String!, $after: String) { issue(id: $id) {
             relations(first: %d, after: $after) {
               pageInfo { hasNextPage endCursor }
               nodes { type issue { identifier } relatedIssue { identifier } }
             } } }""" % PAGE

#: The rest of a thread past its first page, toward the oldest: `linear_ops`'
#: one definition, so the direction is not re-decided here.
_OLDER_COMMENTS_QUERY = linear_ops._OLDER_PAGE_QUERY

_SEARCH_NODE_GQL = "{ nodes { identifier title createdAt state { name } } }"

_STATES_BY_ID = """query($teamId: ID) { workflowStates(filter: {team: {id: {eq: $teamId}}}) {
                     nodes { id name type } } }"""
_STATES_BY_KEY = """query($teamKey: String) { workflowStates(filter: {team: {key: {eq: $teamKey}}}) {
                     nodes { id name type } } }"""

#: The copy that has already named the read in hand: `linear_dependents`
#: reads its cards through `linear_cards`, and the read is one read.
_within: list[str] = []


# ── the door-first reads ────────────────────────────────────────────────────


def _door_on() -> bool:
    """Is the door's mode `on`? `off` is read without a line of its own."""
    return linear_ops._door_mode() == "on"


def _stopped(read: str) -> bool:
    """True, after naming the read with the door's reason, when the door has
    stopped answering this run."""
    if bureau_read.enabled():
        return False
    bureau_read.note_fallback(read, bureau_read.disabled_reason() or "unavailable")
    return True


def _ask(read: str, ask) -> bureau_read.DoorRead | None:
    """The door's answer, or None and the copy is read. A skip is raised."""
    try:
        return ask()
    except bureau_read.ReadUnknown as e:
        if e.skip:
            raise
        return None  # named by `bureau_read` itself
    except Exception as e:  # noqa: BLE001 — Linear on ANY door error
        print(f"read-door: {read} unreadable ({type(e).__name__}: {e}) — read from Linear",
              file=sys.stderr)
        bureau_read.note_fallback(read, "unavailable")
        return None


def _door_cards(ids: list[str], max_age, comments, relations: bool, seen_after,
                floor: bool) -> bureau_read.DoorRead | None:
    if max_age is None:
        max_age = linear_ops._card_max_age()
        if max_age is None:
            bureau_read.note_fallback("cards", NO_MAX_AGE)
            return None
    if _stopped("cards"):
        return None
    wanted = None
    if floor:
        floors = [linear_ops._card_floor(ident, seen_after) for ident in ids]
        if not all(readable for _at, readable in floors):
            bureau_read.note_fallback("cards", linear_ops.OLDER_THAN_NEEDED)
            return None
        known = [at for at, _readable in floors if at is not None]
        wanted = max(known) if known else None
    read = _ask("cards", lambda: bureau_read.cards(
        ids, max_age=max_age, comments=comments, relations=relations,
        relations_max_age=bureau_read.RELATIONS_MAX_AGE if relations else None))
    if read is None:
        return None
    if wanted is not None:
        as_of = linear_ops._instant(read.as_of)
        if as_of is None or as_of < wanted:
            bureau_read.note_fallback("cards", linear_ops.OLDER_THAN_NEEDED)
            return None
    return read


def cards(ids, *, max_age, comments=50, relations=False, seen_after=None, floor=True,
          lops=None) -> list[dict]:
    """Exactly the cards named, off the door when it can answer them, else
    `linear_cards`. `max_age=None` is the step's `BUREAU_READ_CARD_MAX_AGE`."""
    wanted = _identifiers(ids)
    if not wanted:
        return []
    if _door_on():
        read = _door_cards(wanted, max_age, comments, relations, seen_after, floor)
        if read is not None:
            return read.nodes
    return linear_cards(wanted, comments=comments, relations=relations, lops=lops)


def board(lanes, *, scope, max_age, comments=50, relations=False, lops=None) -> list[dict]:
    """Every card in `lanes`, off the door at `scope`, else `linear_board` —
    the whole team's, which a reader of its own repo's cards filters by its
    `repo:` label, as it filters the door's."""
    wanted = [str(lane) for lane in lanes]
    if _door_on() and not _stopped("board"):
        read = _ask("board", lambda: bureau_read.board(
            wanted, scope=scope, max_age=max_age, comments=comments, relations=relations))
        if read is not None:
            return read.nodes
    return linear_board(wanted, comments=comments, relations=relations, lops=lops)


def dependents(identifier, *, max_age, lanes=None, lops=None) -> list[dict]:
    """The cards `identifier` blocks, in `lanes` when given, off the door,
    else `linear_dependents`."""
    wanted = None if lanes is None else [str(lane) for lane in lanes]
    if _door_on() and not _stopped("dependents"):
        read = _ask("dependents", lambda: bureau_read.dependents(
            identifier, max_age=max_age, lanes=wanted))
        if read is not None:
            return read.nodes
    return linear_dependents(identifier, lanes=wanted, lops=lops)


def search(terms, *, first=bureau_read.SEARCH_FIRST, scope="fleet",
           lops=None) -> dict[str, list[dict]]:
    """`{term: nodes}` for every term: the door asked once per term, and
    `linear_search` once, in one request, for the terms it did not answer."""
    wanted = _terms(terms)
    found: dict[str, list[dict]] = {}
    if wanted and _door_on() and not _stopped("search"):
        for term in wanted:
            read = _ask("search", lambda term=term: bureau_read.search(
                term, first=first, scope=scope))
            if read is not None:
                found[term] = read.nodes
    rest = [term for term in wanted if term not in found]
    if rest:
        found.update(linear_search(rest, first=first, lops=lops))
    return {term: found[term] for term in wanted}


def workflow_states(*, max_age=bureau_read.WORKFLOW_STATES_MAX_AGE, lops=None) -> list[dict]:
    """The team's workflow states (`id name type`), off the door, else
    `linear_workflow_states`."""
    if _door_on() and not _stopped("workflow-states"):
        read = _ask("workflow-states", lambda: bureau_read.workflow_states(max_age=max_age))
        if read is not None:
            return read.nodes
    return linear_workflow_states(lops=lops)


# ── the Linear copies ───────────────────────────────────────────────────────


def _name_mode_unset(read: str) -> None:
    """The one line a copy prints before it reads, in a process whose
    environment carries no `BUREAU_READ`: `bureau_read`'s printer, its reader."""
    if _within or (os.environ.get(bureau_read.MODE_ENV) or "").strip():
        return
    bureau_read._say(f'{bureau_read.FALLBACK_TAG} reader="{bureau_read._reader()}" '
                     f"read={read} reason={MODE_UNSET}")


def _identifiers(ids) -> list[str]:
    """`ids` as identifiers, upper-cased, each once, in the order asked."""
    out: list[str] = []
    for ident in ids or ():
        text = str(ident).strip().upper()
        if text and text not in out:
            out.append(text)
    return out


def _terms(terms) -> list[str]:
    """`terms`, stripped, each once, in the order asked; a blank is no term."""
    out: list[str] = []
    for term in terms or ():
        text = term.strip() if isinstance(term, str) else ""
        if text and text not in out:
            out.append(text)
    return out


def _comments_gql(count: int) -> str:
    """The comment selection, the newest `count` first: `linear_ops`' one
    window at its own size, the same selection at any other."""
    if count == linear_ops.COMMENT_WINDOW:
        return linear_ops.COMMENT_WINDOW_GQL
    return ("comments(first: %d) { pageInfo { hasNextPage endCursor } nodes { %s } }"
            % (count, linear_ops.COMMENT_FIELDS))


def _count(comments, *, whole: bool) -> int:
    """How many comments the first page asks for; `"all"` only where `whole`."""
    if whole and comments == "all":
        return PAGE
    if not isinstance(comments, int) or isinstance(comments, bool) or comments < 1:
        allowed = "a count or 'all'" if whole else "a count"
        raise ValueError(f"door_reads: comments must be {allowed}, got {comments!r}")
    return comments


def _card_selection(comments: int, relations: bool) -> str:
    parts = [_CARD_GQL, _comments_gql(comments)]
    if relations:
        parts.append(_INVERSE_RELATIONS_GQL)
    return "\n             ".join(parts)


def linear_cards(ids, *, comments=50, relations=False, lops=None) -> list[dict]:
    """The cards named, read from Linear in the door's shape: one request per
    `CARDS_PER_REQUEST` ids. A card Linear does not return is absent.

    `comments` is the newest that many, newest first; `"all"` is every
    comment, each thread past its first page read to the end and its
    `pageInfo.hasNextPage` false — true only when Linear claims another page
    with no cursor to read it by, which a reader takes as not whole."""
    first = _count(comments, whole=True)
    numbers: dict[str, int] = {}
    for ident in _identifiers(ids):
        parts = _CARD_ID.fullmatch(ident)
        if parts and parts.group("team") == TEAM_KEY:
            numbers[ident] = int(parts.group("number"))
    if not numbers:
        return []
    lops = linear_ops if lops is None else lops
    _name_mode_unset("cards")
    query = _CARDS_QUERY % _card_selection(first, relations)
    asked = list(numbers.values())
    found: dict[str, dict] = {}
    for start in range(0, len(asked), CARDS_PER_REQUEST):
        data = lops.gql(query, {"numbers": asked[start:start + CARDS_PER_REQUEST]})
        for node in ((data or {}).get("issues") or {}).get("nodes") or []:
            found[str(node.get("identifier") or "").upper()] = node
    if comments == "all":
        for ident, node in found.items():
            conn = node.get("comments") or {}
            nodes = list(conn.get("nodes") or [])  # newest → oldest, as Linear orders
            info = conn.get("pageInfo") or {}
            seen: set[str] = set()
            while info.get("hasNextPage"):
                after = info.get("endCursor")
                if not after or after in seen:
                    print(f"comments: {ident} claims another page with cursor {after!r} — "
                          f"stopping at {len(nodes)} comment(s)", file=sys.stderr)
                    break
                seen.add(after)
                older = lops.gql(_OLDER_COMMENTS_QUERY, {"id": ident, "after": after})
                conn = ((older or {}).get("issue") or {}).get("comments") or {}
                nodes.extend(conn.get("nodes") or [])
                info = conn.get("pageInfo") or {}
            node["comments"] = {"pageInfo": {"hasNextPage": bool(info.get("hasNextPage")),
                                             "endCursor": info.get("endCursor")},
                                "nodes": nodes}
    return [found[ident] for ident in numbers if ident in found]


def linear_board(lanes, *, comments=50, relations=False, lops=None) -> list[dict]:
    """Every card of the team in `lanes`, read from Linear to the end in the
    door's shape — the whole team's, as `reconcile._fetch_active_cards` reads
    it."""
    first = _count(comments, whole=False)
    wanted = [str(lane) for lane in lanes]
    if not wanted:
        raise ValueError("door_reads.linear_board: no lanes asked for")
    lops = linear_ops if lops is None else lops
    _name_mode_unset("board")
    return lops.gql_paged(_BOARD_QUERY % _card_selection(first, relations),
                          {"states": wanted})


def linear_dependents(identifier, *, lanes=None, lops=None) -> list[dict]:
    """The cards `identifier` blocks, in `lanes` when given, each a
    `linear_cards` node with its relations.

    Its own relations are read to the end, a page of `PAGE` at a time, and the
    dependent of each `blocks` relation is its side that is not `identifier`
    (`merge_sweep_gate.dependents`' reading). A relation page Linear claims
    with no cursor to read on by raises `LinearError`: a list it could not
    finish is never handed back as the whole list."""
    ident = str(identifier).strip().upper()
    lops = linear_ops if lops is None else lops
    _name_mode_unset("dependents")
    blocked: list[str] = []
    after: str | None = None
    seen: set[str] = set()
    while True:
        data = lops.gql(_RELATIONS_QUERY, {"id": ident, "after": after})
        page = ((data or {}).get("issue") or {}).get("relations") or {}
        for rel in page.get("nodes") or []:
            if rel.get("type") != "blocks":
                continue
            for side in (rel.get("issue") or {}, rel.get("relatedIssue") or {}):
                other = str(side.get("identifier") or "").upper()
                if other and other != ident and other not in blocked:
                    blocked.append(other)
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = info.get("endCursor")
        if not after or after in seen:
            raise linear_ops.LinearError(
                f"{ident}'s relations claim another page with cursor {after!r} — "
                f"its dependents past {len(blocked)} cannot be read")
        seen.add(after)
    if not blocked:
        return []
    _within.append("dependents")
    try:
        nodes = linear_cards(blocked, relations=True, lops=lops)
    finally:
        _within.pop()
    if lanes is None:
        return nodes
    wanted = {str(lane) for lane in lanes}
    return [n for n in nodes if ((n.get("state") or {}).get("name")) in wanted]


def linear_search(terms, *, first=bureau_read.SEARCH_FIRST, lops=None) -> dict[str, list[dict]]:
    """`{term: nodes}`: every term one alias of ONE `searchIssues` document,
    `first` cards each, every node exactly `bureau_read.SEARCH_FIELDS`.
    `linear_ops.LinearSearchTooFast` is raised as it came, so a caller keeps
    its own wait and its second ask."""
    if (not isinstance(first, int) or isinstance(first, bool)
            or not 1 <= first <= bureau_read.SEARCH_FIRST_MAX):
        raise ValueError(f"door_reads.linear_search: first must be 1 to "
                         f"{bureau_read.SEARCH_FIRST_MAX}, got {first!r}")
    wanted = _terms(terms)
    if not wanted:
        return {}
    lops = linear_ops if lops is None else lops
    _name_mode_unset("search")
    params = ", ".join(f"$t{i}: String!" for i in range(len(wanted)))
    fields = "\n".join(f"  t{i}: searchIssues(term: $t{i}, first: {first}) {_SEARCH_NODE_GQL}"
                       for i in range(len(wanted)))
    data = lops.gql(f"query({params}) {{\n{fields}\n}}",
                    {f"t{i}": term for i, term in enumerate(wanted)})
    return {term: list(((data or {}).get(f"t{i}") or {}).get("nodes") or [])
            for i, term in enumerate(wanted)}


def linear_workflow_states(*, team_id=None, team_key="DRE", lops=None) -> list[dict]:
    """The team's workflow states (`id name type`): by `team_id` when given,
    else by `team_key`."""
    lops = linear_ops if lops is None else lops
    _name_mode_unset("workflow-states")
    if team_id:
        data = lops.gql(_STATES_BY_ID, {"teamId": team_id})
    else:
        data = lops.gql(_STATES_BY_KEY, {"teamKey": team_key})
    return list((((data or {}).get("workflowStates") or {}).get("nodes")) or [])
