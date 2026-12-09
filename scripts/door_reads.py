#!/usr/bin/env python3
"""One module reads through the read door with Linear behind it (DRE-9307).

The six reader cards after this one (DRE-9308 to DRE-9313) move readers off
their own Linear queries and onto these functions. Moving a reader is then a
swap of its query for one call, and the switch-off (DRE-9179) has seven
functions to remove instead of a fallback branch in every reader it moved.

## The door-first reads

`cards`, `board`, `dependents`, `search`, `workflow_states`, `children` and
`lane_history` each ask the door first and fall back to their Linear copy.
Each returns the nodes, never a `bureau_read.DoorRead`.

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
and this job's own writes to the card) through `linear_ops._cards_via_door`,
`linear_ops.card_via_door`'s own path: an answer older than the latest floor
of the ids asked is asked once more (DRE-9250), and one still older is named
`reason=older-than-needed` and the copy is read. `floor=False` skips that, for
a read of what never changes.

`scope` on `board`, `search`, `children` and `lane_history` is the door's
own: `repo` for this repo's cards, `fleet` for the whole team, which the door
serves to steward repos only. A refused `fleet` read is UNKNOWN for that
one read, so it reads the copy under its `read-fallback:` line and the door
stays in use. The copies take no scope: `linear_board`, `linear_search`,
`linear_children` and `linear_lane_history` answer for the whole team, and
a reader of its own repo's cards filters what they return by its `repo:`
label, as it filters the door's `fleet` answer.

Arguments are checked before anything is asked — a `comments`, `scope` or
`first` outside what the read takes raises `ValueError` in every mode, never a
door error read as `unavailable` and then raised from inside the copy.
`children` and `lane_history` check theirs exactly as `bureau_read`'s
`children` and `lane_history` do.

## Children and lane history (DRE-9553)

`children` is every child of a card, oldest `createdAt` first, then
identifier, each a `/cards` node. The door serves every lane its store holds;
with `include_archived` false a child in `Archived` is left out, as Linear's
`children { … }` leaves archived issues out. `linear_children` reads the
card's children to the end and leaves out a child Linear gives `trashed:
true`; a card Linear returns no issue for raises `LinearError`, never "no
children". Two known differences. A child Linear archived after it
finished may be served by the door in the lane the store holds, where the
copy without `include_archived` leaves it out (DRE-9302). And with
`comments=0` a child with a thread is `hasNextPage: true` off both, with the
door's `endCursor` and with None off the copy, which read the newest comment
to learn it; a reader that pages a thread asks `cards` for it.

`lane_history` is one node per card asked, in the order asked
(`bureau_read.LANE_HISTORY_FIELDS`): its newest lane moves, newest first.
`linear_lane_history` asks Linear for its cards in batches, as `linear_cards`
does, each sized off `first` so one request weighs no more than
`KNOWN_ANSWERED_WEIGHT` nodes (the `backlog_children` yardstick
`reconcile.EPIC_RECORD_PAGE` names): the door's 50 are one request at the
default `first`, three at the deepest. It reads `DRE` cards only. Known
difference: the door serves `first` lane moves, and `linear_lane_history`
reads `first` history entries and keeps the ones that move a lane, so it can
hold fewer; a reader that needs every move reads `hasNextPage` and asks again
with a larger `first`.

There is no comment-search read here: no reader in DRE-9299 moves onto it
(DRE-9551 keeps both comment readers on Linear by name, because the door
refuses this repo the whole fleet's comments), so its copy would be a Linear
read with no caller.

`lops` is a Linear module (`gql`, `gql_paged`), `linear_ops` when None, so a
reader that is handed one keeps passing it.

## The Linear copies

`linear_cards`, `linear_board`, `linear_dependents`, `linear_search`,
`linear_workflow_states`, `linear_children` and `linear_lane_history` are the
ONLY functions here whose own code sends Linear a read, so
`scripts/check_linear_reads.py` names exactly these seven sites, each on
`config/linear-direct-reads.json`. Each returns nodes in exactly the door's
shape — `bureau_read.CARD_FIELDS` (and `RELATION_FIELDS`), `SEARCH_FIELDS`,
`WORKFLOW_STATE_FIELDS`, `LANE_HISTORY_FIELDS` — so a reader takes a copy's
node as it takes the door's; `tests/test_read_door_shape_parity.py` derives each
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
import prose_blockers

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
#: The most nodes one batched history request may ask for. Linear prices a
#: request on the nodes it could return, so an oversized page is a query it
#: can refuse outright — and the copy is read when the door is already
#: degraded. The yardstick is the one heavy query this repo KNOWS Linear
#: answers, as `reconcile.EPIC_RECORD_PAGE` names it: `backlog_children`, at
#: 100 cards × a 50-comment window = 5,000 nodes, live since DRE-2929.
#: `tests/test_door_reads_new_reads.py` recomputes each sent request's weight
#: off its own `first:` numbers, so a connection widened later fails there.
KNOWN_ANSWERED_WEIGHT = 100 * 50
#: How deep one page of a whole thread, or of a card's own relations, is read.
PAGE = 100
#: How many relations a card node carries inline, and how a FULL page is read
#: to the end — `reconcile`'s own numbers (`INVERSE_PAGE`,
#: `INVERSE_TOPUP_PAGES`, `INVERSE_TOPUP_PAGE`; DRE-5379), which this module
#: cannot import, since `reconcile` reads `REPO` at import; tests hold them
#: equal. A card still full after the top-up, or whose top-up failed, keeps
#: `hasNextPage: True`, which `prose_blockers.relations_unknown` reads as
#: unknown, as it does off the board read today.
INVERSE_PAGE = 20
INVERSE_TOPUP_PAGES = 3
INVERSE_TOPUP_PAGE = 100
#: How many terms one `linear_search` request carries: `groom_lookups`' own
#: bound (`MAX_TERMS`), the most this repo has sent Linear in one document.
SEARCH_TERMS_PER_REQUEST = 12
#: The scopes the door's `board` and `search` take.
SCOPES = ("repo", "fleet")

#: The card's own fields, `bureau_read.CARD_FIELDS` without its comments.
_CARD_GQL = """id identifier title description createdAt updatedAt priority
             state { name } labels { nodes { name } }
             parent { identifier state { name } }
             children(first: 1) { nodes { id } }"""
_INVERSE_RELATIONS_GQL = """inverseRelations(first: %d) {
               pageInfo { hasNextPage endCursor }
               nodes { type issue { identifier state { name } } }
             }""" % INVERSE_PAGE
#: The rest of a full relation page: `reconcile._INVERSE_TOPUP_QUERY`.
_INVERSE_TOPUP_QUERY = """query($id: String!, $after: String) { issue(id: $id) {
             inverseRelations(first: %d, after: $after) {
               pageInfo { hasNextPage endCursor }
               nodes { type issue { identifier state { name } } }
             } } }""" % INVERSE_TOPUP_PAGE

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

#: A card's children, a page of `PAGE` at a time. `%%s` is
#: `, includeArchived: true` when archived children are asked for, and the
#: node selection; `trashed` is selected only to leave a trashed child out.
_CHILDREN_QUERY = """query($id: String!, $after: String) { issue(id: $id) {
             children(first: %d, after: $after%%s) {
               pageInfo { hasNextPage endCursor }
               nodes {
             %%s
             trashed
             } } } }""" % PAGE

#: Up to `_history_batch(first)` cards' newest history entries, newest
#: first, in one request, as `_CARDS_QUERY` reads cards: the first `%%d` is
#: that batch, the second `first`. Linear's `issues` leaves an archived card
#: out unless asked, where `issue(id:)` and the door's `Archived` lane answer
#: one, so it is asked.
_HISTORY_QUERY = """query($numbers: [Float!]) {
           issues(first: %%d, includeArchived: true, filter: {
             team: {key: {eq: "%s"}},
             number: {in: $numbers}
           }) { nodes {
             identifier
             history(first: %%d) {
               pageInfo { hasNextPage }
               nodes { createdAt fromState { name } toState { name } }
             } } } }""" % TEAM_KEY

#: The lane the store keeps an archived card in, which `children` leaves out
#: unless asked, as Linear's `children { … }` leaves archived issues out.
ARCHIVED = "Archived"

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
    return linear_ops._cards_via_door(ids, max_age=max_age, comments=comments,
                                      relations=relations, seen_after=seen_after,
                                      floor=floor, raise_skip=True)


def cards(ids, *, max_age, comments=50, copy_comments=None, relations=False, seen_after=None,
          floor=True, lops=None) -> list[dict]:
    """Exactly the cards named, in the order asked, off the door when it can
    answer them, else `linear_cards`. `max_age=None` is the step's
    `BUREAU_READ_CARD_MAX_AGE`. The door binds the SET of cards it answers,
    not their order, so its nodes are put in the order asked here.

    `comments` is the door's window, 0 to `bureau_read.CARDS_COMMENTS_MAX` or
    `"all"`; `copy_comments` is the window `linear_cards` asks for when the
    door does not answer, None for the same as `comments` (DRE-9704). Both
    are checked before anything is asked, in every mode: a window the door
    refuses would be a 400 that closes it for the run."""
    copy_window = comments if copy_comments is None else copy_comments
    _count(copy_window, whole=True)
    bureau_read.check_cards_comments(comments)
    wanted = _identifiers(ids)
    if not wanted:
        return []
    if _door_on():
        read = _door_cards(wanted, max_age, comments, relations, seen_after, floor)
        if read is not None:
            place = {ident: i for i, ident in enumerate(wanted)}
            return sorted(read.nodes, key=lambda n: place.get(
                str(n.get("identifier") or "").upper(), len(place)))
    return linear_cards(wanted, comments=copy_window, relations=relations, lops=lops)


def board(lanes, *, scope, max_age, comments=50, relations=False, lops=None) -> list[dict]:
    """Every card in `lanes`, off the door at `scope`, else `linear_board` —
    the whole team's, which a reader of its own repo's cards filters by its
    `repo:` label, as it filters the door's. `comments` is a count: the door's
    board serves no whole thread, so `"all"` raises `ValueError`."""
    _count(comments, whole=False)
    _scope(scope)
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
    `linear_search` for the terms it did not answer, in one request per
    `SEARCH_TERMS_PER_REQUEST`.

    The keys are the terms stripped, each once (`_terms`): a caller passing
    `" door "` reads `got["door"]`. `scope` is the door's; `linear_search`
    takes none and finds across the whole team, so a reader of its own repo's
    cards filters a copy's nodes as it filters the door's `fleet` answer."""
    _first(first)
    _scope(scope)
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


def children(identifier, *, max_age=bureau_read.CHILDREN_MAX_AGE, scope="repo",
             comments=0, relations=False, include_archived=False, lops=None) -> list[dict]:
    """Every child of `identifier`, oldest `createdAt` first, then
    identifier, each a `/cards` node, off the door, else `linear_children`.
    The door serves every lane it holds; with `include_archived` false a
    child in `Archived` is left out, as Linear's `children { … }` leaves it."""
    ident = _child_args(identifier, comments)
    _scope(scope)
    if _door_on() and not _stopped("children"):
        read = _ask("children", lambda: bureau_read.children(
            ident, max_age=max_age, scope=scope, comments=comments, relations=relations))
        if read is not None:
            return [n for n in read.nodes if include_archived
                    or ((n.get("state") or {}).get("name")) != ARCHIVED]
    return linear_children(ident, comments=comments, relations=relations,
                           include_archived=include_archived, lops=lops)


def lane_history(ids, *, max_age=bureau_read.LANE_HISTORY_MAX_AGE, first=50, scope="repo",
                 lops=None) -> list[dict]:
    """One node per card in `ids`, each once, in the order asked: its newest
    `first` lane moves, newest first (`bureau_read.LANE_HISTORY_FIELDS`), off
    the door, else `linear_lane_history`."""
    wanted = _history_args(ids, first)
    _scope(scope)
    if _door_on() and not _stopped("lane-history"):
        read = _ask("lane-history", lambda: bureau_read.lane_history(
            wanted, max_age=max_age, first=first, scope=scope))
        if read is not None:
            return read.nodes
    return linear_lane_history(wanted, first=first, lops=lops)


def _client_read(read: str):
    """The client's read `read` — the name its wrapper names it by — looked
    up when asked, so a read `_or_kept` asks is always the module's own."""
    return {"cards": bureau_read.cards, "lane-history": bureau_read.lane_history}[read]


def _or_kept(read: str, kept: str, *args, **kwargs):
    """`bureau_read`'s read `read` (`cards` or `lane-history`), asked with
    `*args, **kwargs`, where the door's `kept` answer is read by name by the
    caller, so it is no fallback (DRE-9917). It lives here, beside the other
    door-first reads, because this module is the one reader that asks the
    client's `lane_history` itself.

    The client names every UNKNOWN that is not a skip in one `read-fallback:`
    line, in the wrapper round each read (`bureau_read._falls_back`). The read
    is asked here past that wrapper (`__wrapped__`), so a `kept` answer is
    raised to the caller unnamed, and so is a skip, as the client raises it.
    Every other UNKNOWN goes through that same wrapper, `read` its read,
    exactly as if it had answered there: named once, and a `stale` answer to
    a read the client asks again (`bureau_read.ASK_AGAIN_READS`) asked once
    more first."""
    ask = _client_read(read)
    try:
        return ask.__wrapped__(*args, **kwargs)
    except bureau_read.ReadUnknown as e:
        if e.skip or e.reason == kept:
            raise
        first = e
    answered: list[bool] = []

    def again(*a, **kw):
        if not answered:
            answered.append(True)
            raise first  # the answer in hand, named by the client's wrapper
        return ask.__wrapped__(*a, **kw)

    return bureau_read._falls_back(read)(again)(*args, **kwargs)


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


def _numbers(idents) -> dict[str, int]:
    """Each of `idents` that is a `TEAM_KEY` card, to its card number, in the
    order asked: the cards a batched `issues` read can ask Linear for."""
    numbers: dict[str, int] = {}
    for ident in idents:
        parts = _CARD_ID.fullmatch(ident)
        if parts and parts.group("team") == TEAM_KEY:
            numbers[ident] = int(parts.group("number"))
    return numbers


def _history_batch(first: int) -> int:
    """How many cards one history request asks for at `first` entries each:
    `CARDS_PER_REQUEST`, or fewer when that many would weigh over
    `KNOWN_ANSWERED_WEIGHT` — 50 at the default `first=50`, 20 at 250."""
    return max(1, min(CARDS_PER_REQUEST, KNOWN_ANSWERED_WEIGHT // first))


def _terms(terms) -> list[str]:
    """`terms`, stripped, each once, in the order asked; a blank is no term.
    These are the keys `search` and `linear_search` answer under."""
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


def _scope(scope) -> None:
    if scope not in SCOPES:
        raise ValueError(f"door_reads: scope must be one of {SCOPES}, got {scope!r}")


def _first(first) -> None:
    if (not isinstance(first, int) or isinstance(first, bool)
            or not 1 <= first <= bureau_read.SEARCH_FIRST_MAX):
        raise ValueError(f"door_reads: first must be 1 to "
                         f"{bureau_read.SEARCH_FIRST_MAX}, got {first!r}")


def _count(comments, *, whole: bool) -> int:
    """How many comments the first page asks for; `"all"` only where `whole`."""
    if whole and comments == "all":
        return PAGE
    if not isinstance(comments, int) or isinstance(comments, bool) or comments < 1:
        allowed = "a count or 'all'" if whole else "a count"
        raise ValueError(f"door_reads: comments must be {allowed}, got {comments!r}")
    return comments


def _bounded(name: str, value, low: int, high: int) -> int:
    if (not isinstance(value, int) or isinstance(value, bool)
            or not low <= value <= high):
        raise ValueError(f"door_reads: {name} must be {low} to {high}, got {value!r}")
    return value


def _child_args(identifier, comments) -> str:
    """`identifier` upper-cased, after `bureau_read.children`'s own checks."""
    ident = str(identifier).strip().upper()
    if not ident:
        raise ValueError(f"door_reads: no identifier, got {identifier!r}")
    _bounded("comments", comments, 0, bureau_read.CHILDREN_COMMENTS_MAX)
    return ident


def _history_args(ids, first) -> list[str]:
    """`ids` upper-cased, each once, in the order asked, after
    `bureau_read.lane_history`'s own checks."""
    if isinstance(ids, str):
        raise ValueError(f"door_reads: ids must be a list, got {ids!r}")
    wanted = _identifiers(ids)
    if not 1 <= len(wanted) <= bureau_read.LANE_HISTORY_IDS_MAX:
        raise ValueError(f"door_reads: ids must be 1 to {bureau_read.LANE_HISTORY_IDS_MAX} "
                         f"identifiers, got {len(wanted)}")
    _bounded("first", first, 1, bureau_read.LANE_HISTORY_FIRST_MAX)
    return wanted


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
    with no cursor to read it by, or one it has already given, which a reader
    takes as not whole.

    With `relations`, a card whose relation page came back FULL is read to
    the end, as `reconcile.complete_inverse_relations` reads it: up to
    `INVERSE_TOPUP_PAGES` more pages of `INVERSE_TOPUP_PAGE`. One still full
    after that, or whose top-up failed, keeps `hasNextPage: True` and is said
    on stderr; a refusal by the quota stops the top-up of every card after
    it."""
    first = _count(comments, whole=True)
    numbers = _numbers(_identifiers(ids))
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
    refused: str | None = None
    for ident, node in (found.items() if relations else ()):
        page = node.get("inverseRelations")
        if not isinstance(page, dict) or not prose_blockers.relations_unknown(node):
            continue
        rels = list(page.get("nodes") or [])
        after = (page.get("pageInfo") or {}).get("endCursor")
        if not after:
            rels = []  # no cursor to resume from: read the set from its start
        more = True
        if refused is None:
            try:
                for _ in range(INVERSE_TOPUP_PAGES):
                    data = lops.gql(_INVERSE_TOPUP_QUERY, {"id": ident, "after": after})
                    rest = ((data or {}).get("issue") or {}).get("inverseRelations") or {}
                    rels.extend(rest.get("nodes") or [])
                    info = rest.get("pageInfo") or {}
                    more, after = info.get("hasNextPage") is True, info.get("endCursor")
                    if not more or not after:
                        break
            except linear_ops.LinearRateLimited as e:
                refused = str(e) or type(e).__name__
            except Exception as e:  # noqa: BLE001 — unknown, said, and the read goes on
                print(f"inverse-relations: could not read the rest of {ident}'s "
                      f"relations ({e}) — its blockers are UNKNOWN", file=sys.stderr)
        node["inverseRelations"] = {"pageInfo": {"hasNextPage": more, "endCursor": after},
                                    "nodes": rels}
        if more:
            why = f"the quota is spent ({refused})" if refused else "it was not read to the end"
            print(f"inverse-relations: {ident} holds more than {len(rels)} inverse "
                  f"relation(s) and {why} — its blockers are UNKNOWN", file=sys.stderr)
    return [found[ident] for ident in numbers if ident in found]


def linear_board(lanes, *, comments=50, relations=False, lops=None) -> list[dict]:
    """Every card of the team in `lanes`, read from Linear to the end in the
    door's shape — the whole team's, as `reconcile._fetch_active_cards` reads
    it. With `relations`, a card whose relation page came back full is read
    again through `linear_cards`, which reads its relations to the end."""
    first = _count(comments, whole=False)
    wanted = [str(lane) for lane in lanes]
    if not wanted:
        raise ValueError("door_reads.linear_board: no lanes asked for")
    lops = linear_ops if lops is None else lops
    _name_mode_unset("board")
    nodes = lops.gql_paged(_BOARD_QUERY % _card_selection(first, relations),
                           {"states": wanted})
    full = [n for n in nodes if relations and prose_blockers.relations_unknown(n)]
    if full:
        _within.append("board")
        try:
            whole = {n["identifier"]: n for n in linear_cards(
                [n.get("identifier") for n in full], comments=first, relations=True,
                lops=lops)}
        finally:
            _within.pop()
        for node in full:
            again = whole.get(str(node.get("identifier") or "").upper())
            if again is not None:
                node["inverseRelations"] = again["inverseRelations"]
    return nodes


def linear_dependents(identifier, *, lanes=None, lops=None) -> list[dict]:
    """The cards `identifier` blocks, in `lanes` when given, each a
    `linear_cards` node with its relations.

    Its own relations are read to the end, a page of `PAGE` at a time, and the
    dependent of each `blocks` relation is its side that is not `identifier`
    (`merge_sweep_gate.dependents`' reading). A relation page Linear claims
    with no cursor to read on by, or with one it has already given, raises
    `LinearError`: a list it could not finish is never handed back as the
    whole list.

    Each dependent's own relations are read to the end (`linear_cards`), so
    each names `identifier` as a `blocks`, as the door's dependents must. One
    that does not, and whose relations could not be read to the end, raises
    `LinearError` — the door's UNKNOWN; one that does not with its relations
    whole has had the relation removed between the two reads, and is left
    out."""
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
    named = []
    for node in nodes:
        if any(rel.get("type") == "blocks"
               and str((rel.get("issue") or {}).get("identifier") or "").upper() == ident
               for rel in (node.get("inverseRelations") or {}).get("nodes") or []):
            named.append(node)
        elif prose_blockers.relations_unknown(node):
            raise linear_ops.LinearError(
                f"{node.get('identifier')}'s relations could not be read to the end — "
                f"whether it is a dependent of {ident} cannot be read")
    if lanes is None:
        return named
    wanted = {str(lane) for lane in lanes}
    return [n for n in named if ((n.get("state") or {}).get("name")) in wanted]


def linear_search(terms, *, first=bureau_read.SEARCH_FIRST, lops=None) -> dict[str, list[dict]]:
    """`{term: nodes}`: the terms as aliases of one `searchIssues` document
    per `SEARCH_TERMS_PER_REQUEST` terms, `first` cards each, every node
    exactly `bureau_read.SEARCH_FIELDS`, across the whole team. The keys are
    the terms stripped, each once (`_terms`). `linear_ops.LinearSearchTooFast`
    is raised as it came, so a caller keeps its own wait and its second ask."""
    _first(first)
    wanted = _terms(terms)
    if not wanted:
        return {}
    lops = linear_ops if lops is None else lops
    _name_mode_unset("search")
    found: dict[str, list[dict]] = {}
    for start in range(0, len(wanted), SEARCH_TERMS_PER_REQUEST):
        chunk = wanted[start:start + SEARCH_TERMS_PER_REQUEST]
        params = ", ".join(f"$t{i}: String!" for i in range(len(chunk)))
        fields = "\n".join(f"  t{i}: searchIssues(term: $t{i}, first: {first}) "
                           f"{_SEARCH_NODE_GQL}" for i in range(len(chunk)))
        data = lops.gql(f"query({params}) {{\n{fields}\n}}",
                        {f"t{i}": term for i, term in enumerate(chunk)})
        for i, term in enumerate(chunk):
            found[term] = list(((data or {}).get(f"t{i}") or {}).get("nodes") or [])
    return found


def linear_workflow_states(*, team_id=None, team_key=TEAM_KEY, lops=None) -> list[dict]:
    """The team's workflow states (`id name type`): by `team_id` when given,
    else by `team_key`."""
    lops = linear_ops if lops is None else lops
    _name_mode_unset("workflow-states")
    if team_id:
        data = lops.gql(_STATES_BY_ID, {"teamId": team_id})
    else:
        data = lops.gql(_STATES_BY_KEY, {"teamKey": team_key})
    return list((((data or {}).get("workflowStates") or {}).get("nodes")) or [])


def linear_children(identifier, *, comments=0, relations=False, include_archived=False,
                    lops=None) -> list[dict]:
    """Every child of `identifier`, read from Linear to the end in the door's
    shape — each `linear_cards`' node — oldest `createdAt` first, then
    identifier, as the door orders them.

    The card's `children` are read a page of `PAGE` at a time, with
    `includeArchived: true` only when `include_archived`, and a child Linear
    gives `trashed: true` is left out, whichever. Linear takes both on the
    nested connection: read live on 2026-12-02, DRE-2168's `children` gave 0
    children plain and its 11 archived ones with `includeArchived: true`,
    each `trashed: null`. A page Linear claims continues with no cursor to
    read on by, or with one it has already given, raises `LinearError`: a
    list it could not finish is never handed back as the whole list. So does
    a card Linear returns no issue for on the first page — absent, trashed or
    another tenant's: its children cannot be read, and are never said to be
    none.

    `comments` is the newest that many of each child's thread; `0`, the
    door's default, hands back none, and a child that has any says so in
    `hasNextPage`, as the door's node does, with `endCursor` None: the copy
    read the newest comment to learn that, so Linear's cursor would page on
    past it. With `relations`, a child whose
    relation page came back full is read again through `linear_cards`, which
    reads its relations to the end, as `linear_board` does."""
    ident = _child_args(identifier, comments)
    lops = linear_ops if lops is None else lops
    _name_mode_unset("children")
    query = _CHILDREN_QUERY % (", includeArchived: true" if include_archived else "",
                               _card_selection(max(comments, 1), relations))
    nodes: list[dict] = []
    after: str | None = None
    seen: set[str] = set()
    while True:
        data = lops.gql(query, {"id": ident, "after": after})
        issue = (data or {}).get("issue")
        if after is None and not isinstance(issue, dict):
            raise linear_ops.LinearError(f"{ident}: Linear returned no card — "
                                         "its children cannot be read")
        page = (issue or {}).get("children") or {}
        nodes.extend(n for n in page.get("nodes") or [] if n.get("trashed") is not True)
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            break
        after = info.get("endCursor")
        if not after or after in seen:
            raise linear_ops.LinearError(
                f"{ident}'s children claim another page with cursor {after!r} — "
                f"its children past {len(nodes)} cannot be read")
        seen.add(after)
    for node in nodes:
        node.pop("trashed", None)
        if comments == 0:
            thread = node.get("comments") or {}
            held = bool(thread.get("nodes")) or bool(
                (thread.get("pageInfo") or {}).get("hasNextPage"))
            node["comments"] = {"pageInfo": {"hasNextPage": held, "endCursor": None},
                                "nodes": []}
    full = [n for n in nodes if relations and prose_blockers.relations_unknown(n)]
    if full:
        _within.append("children")
        try:
            whole = {str(n.get("identifier") or "").upper(): n for n in linear_cards(
                [n.get("identifier") for n in full], comments=1, relations=True, lops=lops)}
        finally:
            _within.pop()
        for node in full:
            again = whole.get(str(node.get("identifier") or "").upper())
            if again is not None:
                node["inverseRelations"] = again["inverseRelations"]
    return sorted(nodes, key=lambda n: (str(n.get("createdAt") or ""),
                                        str(n.get("identifier") or "")))


def linear_lane_history(ids, *, first=50, lops=None) -> list[dict]:
    """One node per card in `ids`, each once, in the order asked, each
    `bureau_read.LANE_HISTORY_FIELDS`: the entries of the card's newest
    `first` history entries that carry a `toState`, in Linear's order (newest
    first), and `hasNextPage` Linear's page's, `endCursor` None as the door
    serves it, archived cards included. Cards are asked in batches sized
    off `first` so one request never weighs more than
    `KNOWN_ANSWERED_WEIGHT` nodes, the `backlog_children` yardstick
    `reconcile.EPIC_RECORD_PAGE` names: the door's whole 50 in one request
    at the default `first=50`, and three of 20, 20 and 10 at `first=250`.

    The door serves `first` lane MOVES; this reads `first` ENTRIES, of which
    only the lane moves are kept, so it can hold fewer. A reader that needs
    every move reads `hasNextPage` and asks again with a larger `first`. A
    card Linear does not return raises `LinearError`: the answer is one node
    per card asked, never a shorter list. The copy reads `TEAM_KEY` cards
    only, as `linear_cards` does: another team's identifier is a card it
    cannot read, and raises so, with nothing sent and no read named."""
    wanted = _history_args(ids, first)
    numbers = _numbers(wanted)
    lops = linear_ops if lops is None else lops
    batch = _history_batch(first)
    query = _HISTORY_QUERY % (batch, first)
    asked = list(numbers.values())
    if asked:
        _name_mode_unset("lane-history")
    found: dict[str, dict] = {}
    for start in range(0, len(asked), batch):
        data = lops.gql(query, {"numbers": asked[start:start + batch]})
        for node in ((data or {}).get("issues") or {}).get("nodes") or []:
            found[str(node.get("identifier") or "").upper()] = node
    out: list[dict] = []
    for ident in wanted:
        issue = found.get(ident)
        if not isinstance(issue, dict):
            raise linear_ops.LinearError(f"{ident}: Linear returned no card — "
                                         "its lane history cannot be read")
        history = issue.get("history") or {}
        moves = [{"createdAt": e.get("createdAt"), "fromState": e.get("fromState"),
                  "toState": e.get("toState")}
                 for e in history.get("nodes") or [] if e.get("toState")]
        more = bool((history.get("pageInfo") or {}).get("hasNextPage"))
        out.append({"identifier": ident,
                    "history": {"pageInfo": {"hasNextPage": more, "endCursor": None},
                                "nodes": moves}})
    return out
