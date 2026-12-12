#!/usr/bin/env python3
"""The delete an infrastructure deploy stops for, asked on its own card
(DRE-10165, epic DRE-10145).

THE GAP. The shared infrastructure deploy (DRE-10150) applies a change by
itself unless it would delete or replace a resource; then it stops for the
CEO. The release train's deferral card cannot carry that question: lane
contract kind (g) says a deferral card "is a notice, not a decision, so it
carries no Finding, Question and Recommendation lines", and he is invited to
close it — so a question posted there breaks the contract, and a CEO who
closed the notice would drop the question with it. Nor does a deferral card
always exist: the train files none while a `RELEASE ROLLED BACK:` or
`RELEASE BROKEN:` card is open on the repo, or when Linear fails.

WHAT THIS DOES. Four calls, and it decides nothing about whether to deploy:

  * `ask` files the question on a `no-code` card of its own in Green Light
    (lane contract kind (h), `infra-delete-question`), created there in the
    one write that mints it, as `reconcile.ask_epic_growth_question` creates
    its question — or returns the card already asked for this surface, base
    tag and fingerprint, moving it on to a newer commit of the same release.
  * `find` returns that card, read: its commit, his answer, its lane, held.
  * `parse` reads one card from the fields a board read or a thread read
    already carries — the sweep's read (DRE-10155), with no read per card.
  * `close_released` records the release that used a yes, or outran it.

ONCE PER RELEASE, NEVER ACROSS ONE. A question is three things together: the
surface, the base tag (the surface's newest tag when the deploy read it, the
release these deletes would ship after, `none` before the first) and the
fingerprint of the deletes (`infra_stop_rule.fingerprint`, DRE-10147). The
same deletes after a later tag are a new question, so an answer never reaches
past the release it was asked for: a yes is spent by the first tag cut on the
surface after it, and a hold lapses there too.

THE TITLE NAMES NO COMMIT. The commit a yes deploys moves with each move
comment `ask` posts, so a title fixed when the card was
filed would name a commit his yes will not deploy. The card's commit is read
off its description's `commit:` line and its newest move comment (`↻`, the
`infra-delete-question-move` act) by the pipeline, never off its title, and
nothing rewrites the title. A move only ever goes forward: `ask` posts one
only for a commit that descends from the card's, an order its caller passes
in as `descends`, so no assumption that deploy runs are serialized is made
here.

NO BUTTONS. The description carries no `escalation-choices` block, as kind
(f)'s growth question carries none. Every console choice must carry an
outcome, and each of `proceed`, `replan` and `close` moves the card out of the
two lanes the approval sweep reads, so a clicked yes would never start the
deploy. He answers in words — on the console or in Linear — and his words
move nothing: the card stays in Green Light until the sweep reads it.

THE READS. The candidates come from `linear_ops.repo_cards_by_title_prefix`,
which carries no comments, so from it alone only the cards whose first line
names the surface (and, for `ask` and `find`, the base) are kept. Their
threads come from ONE `door_reads.cards(<ids>, max_age=BOARD_MAX_AGE,
comments="all")` — off the read door when it answers, else its one Linear
copy, which names itself on a `read-fallback:` line. Who the pipeline is comes
from `linear_ops.viewer_id()`, read once per process: `spoken_thread.voices`
needs it to tell the pipeline's comments from a person's. A thread the read
reports as cut short raises `linear_ops.LinearError` rather than being read
as whole.

WHO MAY SAY WHAT. His answer is a console answer whose signature verifies, or
a comment by a Linear id in `config/green-light-reply.json`'s
`ceo_linear_user_ids` — the reader `scripts/epic_growth.py` uses. The move
comment that moves the card's commit counts only when the pipeline's own key
wrote it: it names the commit his yes deploys. The `Released as` and
superseded comments count from anyone, because each only takes a card out of
`find`, and the next `ask` then asks again.

VENDOR PREMORTEM (standards/vendor-boundaries.md). Q1: the card is written with
the caller's `LINEAR_API_KEY`. Q2: that key comes from the caller's secrets
through the deploy stub (DRE-10150). Q3: Linear does not deduplicate titles;
the surface, base and fingerprint read across every state make a second call
in the same release return the first card, and the base tag makes a call in a
later release file a new one. Q4: Linear stores a description as markdown and
may escape punctuation in it, so a backslash before punctuation is dropped
before the first line is read; comments read back as written, and only the
first line of his answer is read. Q5: a crash after the create leaves a card
the next call finds by its surface, base and fingerprint; a crash inside
`close_released` leaves a card the next release's call supersedes; two runs
that overlap cannot move a card back to the older commit, because `ask`
moves it only to a commit its caller says descends from the card's.
"""
from __future__ import annotations

import os
import re
import string
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bureau_read  # noqa: E402
import console_escalation  # noqa: E402
import console_receipt  # noqa: E402
import door_reads  # noqa: E402 — the read door, its one Linear copy behind it
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import spoken_thread  # noqa: E402

#: The lane contract's name for this card (kind (h)).
KIND = "infra-delete-question"

#: The lane the card is created in — the CEO's "needs you" queue. A module
#: constant so the lane writers' discovery reads the destination
#: (`ready_lane_writers.writes()`).
QUESTION_LANE = "Green Light"
#: Where the release that used a yes closes it.
RELEASED_LANE = "Done"
#: The lanes a card is closed in: no comment is added to a card in one,
#: except the `↻` move, which is posted whatever the lane.
CLOSED_LANES = ("Done", "Canceled", "Duplicate")

#: No question card is older than the card that specified it, so the read
#: has no window to fall out of.
SINCE = datetime(2026, 12, 12, tzinfo=UTC)

#: The description's first line, and the line it records its commit on.
FIRST_LINE_MARK = f"🛑 {KIND}:"
COMMIT_MARK = "commit: "
#: `base=` for a surface with no tag yet.
NO_BASE = "none"

#: The comment that moves the card on to a newer commit of the same release,
#: and the act it is composed as.
MOVED_OPENER = "↻ infra-delete-question: now at"
#: The move act's adopted tag. `pipeline_act.receipt` writes it on the
#: comment's trailer off the registry row, so nothing here composes with it;
#: it stands here because an adopted tag is read off the file that emits it
#: (`pipeline_act.problems`), and `tests/test_infra_question.py` pins it equal
#: to the row, so the two spellings cannot drift apart.
MOVED_TAG = "infra-delete-question-moved"
MOVE_ACT = "infra-delete-question-move"
#: The comment that says the question no longer applies, and its act.
SUPERSEDED_OPENER = "↪️ infra-delete-superseded:"
SUPERSEDE_ACT = "infra-delete-supersede"
#: The comment the release that used a yes closes the card under — part of
#: the card's own record, not an act (`config/pipeline-acts.json`).
RELEASED_OPENER = "Released as "

#: His two answers, and the words each is read from.
DEPLOY = "deploy"
HOLD = "hold"
ANSWERS = (DEPLOY, HOLD)
_WORDS = {"deploy": DEPLOY, "yes": DEPLOY, "approve": DEPLOY, "approved": DEPLOY,
          "hold": HOLD, "no": HOLD, "wait": HOLD}

#: How each stop is said on its resource line: removed, replaced, or the
#: stop rule's own why for a change it could not read — and, for a record
#: that states none of the three, that it could not be read, never removed
#: (standards/console-honesty.md rule 2).
_REMOVE_ACTION = "Remove"
_REPLACEMENTS = ("True", "Conditional")
_NESTED_UNREAD = "nested change set not read"
_UNREADABLE = "could not be read"
#: The fields a resource line names. A stop missing one is refused, never
#: rendered `None`: the CEO is not asked to delete what nobody could name.
_NAMED = ("stack", "logical_id", "type")

#: The voices that are his: a console answer by its signature, or a comment
#: typed into Linear by a declared id. A console answer refused or unchecked
#: may be his newest word, so it is read as no answer, never passed over.
_WITHHELD = (spoken_thread.REFUSED, spoken_thread.UNCHECKED)

_TITLE = re.compile(r"^(?P<repo>\S+): (?P<surface>\S+) infrastructure delete waits "
                    r"for the CEO — ")
_FIRST_LINE = re.compile(
    r"^🛑 infra-delete-question: (?P<surface>\S+) at (?P<short>[0-9a-fA-F]+) · "
    r"base=(?P<base>\S+) · fingerprint=(?P<fingerprint>\S+)\s*$")
_MOVED = re.compile(re.escape(MOVED_OPENER) + r" \S+ · commit=(?P<sha>[0-9a-fA-F]{7,40})\b")
#: Linear's markdown escapes, undone (as `release_deferral` undoes them).
_ESCAPE = re.compile(r"\\+(?=[!-/:-@\[-`{-~])")


class Question(NamedTuple):
    """One question card, read."""

    card: str
    surface: str
    base: str
    #: The card's current full commit: the newest `↻` comment's, else the
    #: description's `commit:` line — the commit a yes deploys.
    sha: str
    fingerprint: str
    #: `deploy`, `hold`, or None — no answer, or words neither reads.
    answer: str | None
    answered_at: str | None
    lane: str
    #: Answered `hold`, or unanswered and no longer in Green Light. Never
    #: true for a superseded or released card.
    held: bool
    superseded: bool
    released: bool


# --------------------------------------------------------------------------- #
# the card                                                                     #
# --------------------------------------------------------------------------- #


def title_prefix(repo: str, surface: str) -> str:
    """What every question card of the surface is found by."""
    return f"{repo}: {surface} infrastructure delete waits for the CEO —"


def title(repo: str, surface: str, count: int) -> str:
    """The card's title. It names no commit: see the module docstring."""
    return f"{title_prefix(repo, surface)} {count} resource(s)"


def _base(base: str | None) -> str:
    return (base or "").strip() or NO_BASE


def first_line(surface: str, sha: str, base: str | None, fingerprint: str) -> str:
    return (f"{FIRST_LINE_MARK} {surface} at {sha[:7]} · base={_base(base)} · "
            f"fingerprint={fingerprint}")


def _field(stop, name: str):
    if isinstance(stop, dict):
        return stop.get(name)
    return getattr(stop, name, None)


def _how(stop) -> str:
    """`removed`, `replaced`, or why the stop rule stopped on a change it
    could not read (`nested change set not read`, an unread file) — and
    `could not be read` for a record that states none of them."""
    why = str(_field(stop, "why") or "").strip()
    if why == _NESTED_UNREAD:
        return _NESTED_UNREAD
    if _field(stop, "action") == _REMOVE_ACTION:
        return "removed"
    if str(_field(stop, "replacement") or "") in _REPLACEMENTS:
        return "replaced"
    return why or _UNREADABLE


def resource_line(stop) -> str:
    """`<stack>/<logical id> (<type>, removed|replaced|<why>|could not be read)`.
    Raises ValueError for a stop that does not carry its stack, logical id
    and type: the deploy goes red, with nothing applied, rather than ask
    about a resource nobody can name."""
    named = {name: str(_field(stop, name) or "").strip() for name in _NAMED}
    if not all(named.values()):
        raise ValueError(f"a delete question names a resource it can read: {stop!r}")
    return f"{named['stack']}/{named['logical_id']} ({named['type']}, {_how(stop)})"


def escalation(*, repo: str, surface: str, base: str | None, sha: str, stops,
               recommendation: str) -> console_escalation.Escalation:
    """The three lines. No reversible mark: a delete is the irreversible case
    by definition, so DRE-9959's self-answer never answers this question."""
    if recommendation not in ANSWERS:
        raise ValueError(f"the recommendation must be {DEPLOY} or {HOLD}, "
                         f"not {recommendation!r}")
    named = ", ".join(resource_line(s) for s in stops)
    after = (f"the release after {_base(base)}" if _base(base) != NO_BASE
             else "the first release of this surface")
    if recommendation == HOLD:
        why = ("at least one of these resources holds data, or its change could "
               "not be read, and a delete cannot be undone")
    else:
        why = ("none of these resources is one the stop rule lists as holding "
               "data, so the release can go out, but a delete cannot be undone, "
               "which is why you are asked")
    return console_escalation.Escalation(
        finding=(f"The {surface} infrastructure deploy of {repo} stopped at "
                 f"commit {sha[:7]}, because {len(stops)} resource(s) would be "
                 f"deleted or replaced: {named}. Nothing has been applied."),
        question=(f"Should {after} go out with these deletes? A yes deploys this "
                  "release only, and a later release that deletes the same "
                  "resources asks again. Reply deploy or hold in words, and leave "
                  "this card where it is, because it closes by itself."),
        recommendation=recommendation,
        why=why,
    )


def body(*, repo: str, surface: str, base: str | None, sha: str, fingerprint: str,
         stops, recommendation: str, run_url: str) -> str:
    """The card's description: the first line, one line per resource, the
    `commit:` line and the run, then the three lines — and no
    `escalation-choices` block."""
    stops = list(stops or [])
    if not stops:
        raise ValueError("a delete question names at least one resource")
    lines = [first_line(surface, sha, base, fingerprint), ""]
    lines += [f"- {resource_line(s)}" for s in stops]
    lines += [f"{COMMIT_MARK}{sha}", f"Run: {run_url}", ""]
    lines.append(console_escalation.render(escalation(
        repo=repo, surface=surface, base=base, sha=sha, stops=stops,
        recommendation=recommendation)))
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# reading a card                                                               #
# --------------------------------------------------------------------------- #


def ceo_ids() -> frozenset:
    """The CEO's declared Linear user ids — `green_light_reply`'s reader of
    `config/green-light-reply.json`, imported here only when it is needed."""
    import green_light_reply  # noqa: PLC0415 — a heavy import, needed late

    return green_light_reply.ceo_user_ids()


def read_words(text: str | None) -> str | None:
    """`deploy`, `hold` or None, off the first line of his words: trimmed,
    case-folded and stripped of trailing punctuation. A console answer is
    read below its `Answer from …` or `Comment from …` heading and above its
    receipt, as `epic_growth.read_words` reads it."""
    text = text or ""
    if console_receipt.has_answer_trailer(text):
        text = console_receipt.answer_text(text)
    lines = [line.strip() for line in text.split("\n")]
    if lines and console_receipt.HEADING_LINE.match(lines[0]):
        lines = lines[1:]
    first = next((line for line in lines if line), "")
    word = first.casefold().rstrip(string.punctuation + string.whitespace)
    return _WORDS.get(word)


def _first_line_facts(description: str) -> dict | None:
    lines = _ESCAPE.sub("", description or "").split("\n")
    found = _FIRST_LINE.match(lines[0].strip()) if lines else None
    if not found:
        return None
    facts = found.groupdict()
    facts["commit"] = next((line.strip()[len(COMMIT_MARK):].strip() for line in lines
                            if line.strip().startswith(COMMIT_MARK)), "")
    return facts


def _lane(node: dict) -> str:
    state = node.get("state")
    if isinstance(state, dict):
        return state.get("name") or ""
    return str(state or node.get("lane") or "")


def _thread(node: dict) -> list[dict]:
    """The card's comments, oldest first — off a comment window, newest
    first as Linear answers it, or a list."""
    comments = node.get("comments")
    nodes = (linear_ops.window_nodes(comments) if isinstance(comments, dict)
             else list(comments or []))
    return sorted(nodes, key=lambda n: n.get("createdAt") or "")


def _opens(body: str | None, opener: str) -> bool:
    return (body or "").lstrip().startswith(opener)


def parse(node: dict, *, viewer: str | None) -> Question | None:
    """One card read off the fields a board read or a thread read carries:
    its identifier, title, description, lane, and each comment's body, time
    and author id. None for a card that is not a question card. `viewer` is
    the pipeline's own Linear id, `linear_ops.viewer_id()`."""
    if not _TITLE.match(node.get("title") or ""):
        return None
    facts = _first_line_facts(node.get("description") or "")
    if facts is None:
        return None
    ident = node.get("identifier") or ""
    thread = _thread(node)
    voices = spoken_thread.voices(thread, viewer, card=ident)
    sha, released, superseded = facts["commit"], False, False
    newest = None
    ids = None
    for comment, voice in zip(thread, voices):
        text = comment.get("body") or ""
        author = (comment.get("user") or {}).get("id")
        if _opens(text, RELEASED_OPENER):
            released = True
        if _opens(text, SUPERSEDED_OPENER):
            superseded = True
        moved = _MOVED.match(text.lstrip())
        if moved and viewer and author == viewer and voice.kind == spoken_thread.PIPELINE:
            sha = moved.group("sha")
        if voice.kind in _WITHHELD or voice.kind == spoken_thread.CEO_VIA_CONSOLE:
            newest = voice
        elif voice.kind == spoken_thread.PERSON:
            ids = ceo_ids() if ids is None else ids
            if author in ids:
                newest = voice
    answer = None
    if newest is not None and newest.kind not in _WITHHELD:
        answer = read_words(newest.body)
    lane = _lane(node)
    held = (not released and not superseded
            and (answer == HOLD or (answer is None and lane != QUESTION_LANE)))
    return Question(
        card=ident, surface=facts["surface"], base=facts["base"], sha=sha,
        fingerprint=facts["fingerprint"], answer=answer,
        answered_at=newest.created_at if answer is not None else None,
        lane=lane, held=held, superseded=superseded, released=released)


# --------------------------------------------------------------------------- #
# the reads                                                                    #
# --------------------------------------------------------------------------- #


#: `_read`'s "every base" — `close_released` alone asks for it. It is a
#: sentinel and never `None`, because `None` is a base: "this surface has no
#: tag yet", which `_base()` and `first_line()` spell `base=none`, so a
#: caller's `None` must match those cards and nothing else.
_ANY_BASE = object()


def _candidates(repo: str, surface: str, base) -> list[dict]:
    """The surface's question cards in any state, kept off their first line
    alone — the title-prefix read carries no comments. `base` is read as
    `first_line()` writes it (`None`, `""` and `"none"` are the one
    `base=none`); `_ANY_BASE` keeps every base."""
    kept = []
    for card in linear_ops.repo_cards_by_title_prefix(
            title_prefix(repo, surface), repo_slug=repo, since=SINCE):
        facts = _first_line_facts(card.get("description") or "")
        if facts is None or facts["surface"] != surface:
            continue
        if base is not _ANY_BASE and facts["base"] != _base(base):
            continue
        kept.append(card)
    return kept


def _read(repo: str, surface: str, base) -> list[Question]:
    """The candidates, each read off its whole thread: ONE thread read for
    all of them, oldest card first."""
    candidates = _candidates(repo, surface, base)
    if not candidates:
        return []
    ids = [c["identifier"] for c in sorted(candidates, key=lambda c: c.get("createdAt") or "")]
    nodes = door_reads.cards(ids, max_age=bureau_read.BOARD_MAX_AGE, comments="all")
    viewer = linear_ops.viewer_id()
    found = []
    for node in nodes or []:
        comments = node.get("comments")
        if isinstance(comments, dict) and (comments.get("pageInfo") or {}).get("hasNextPage"):
            raise linear_ops.LinearError(
                f"{node.get('identifier')}: its whole thread could not be read")
        question = parse(node, viewer=viewer)
        if question is not None:
            found.append(question)
    return found


def _live(question: Question) -> bool:
    return not question.superseded and not question.released


def find(repo: str, surface: str, base: str | None, fingerprint: str) -> Question | None:
    """The question asked for this surface, base and fingerprint, read — the
    oldest one carrying neither a `Released as` nor a superseded comment —
    or None."""
    for question in _read(repo, surface, base):
        if question.fingerprint == fingerprint and _live(question):
            return question
    return None


# --------------------------------------------------------------------------- #
# the writes                                                                   #
# --------------------------------------------------------------------------- #


def _post(card: str, act: str, detail: str) -> None:
    """One act's comment, composed through `pipeline_act.receipt`."""
    failed = linear_ops.cmd_comment(card, pipeline_act.receipt(act, detail))
    if failed:
        raise linear_ops.LinearError(f"{card} took no comment: {failed}")


def _moved_detail(sha: str) -> str:
    return (f"{MOVED_OPENER} {sha[:7]} · commit={sha}\n\n"
            f"A newer commit of the same release, {sha[:7]}, carries the same "
            "deletes. The answer on this card applies to it: a yes here now "
            f"deploys {sha[:7]}.")


def _superseded_detail(surface: str, why: str, words: str) -> str:
    return f"{SUPERSEDED_OPENER} {surface} {why}\n\n{words}"


def ask(*, repo: str, surface: str, base: str | None, sha: str, fingerprint: str,
        stops: list, recommendation: str, run_url: str,
        descends: Callable[[str, str], bool]) -> str:
    """Ask the CEO about these deletes, once per surface, base and
    fingerprint. Returns the card's identifier, existing or new.

    The card already asked — whatever its lane — is returned, and moved on
    to `sha` with one `↻` comment only when `descends(sha, <its commit>)`
    is true: `sha` is a later commit of the branch than the card's. The
    caller holds that order, so it passes it — the deploy driver answers it
    with `git merge-base --is-ancestor <its commit> <sha>`. Two deploy runs
    that overlap cannot then walk the card back: the older run finds the
    card already at the newer commit, moves nothing and is handed the card,
    whose commit is the one a yes deploys. Otherwise a
    new card is filed in Green Light, and every other live question of the
    same surface and base that is not closed is superseded by it. Raises
    `linear_ops.LinearError` on a read or a write that failed."""
    text = body(repo=repo, surface=surface, base=base, sha=sha, fingerprint=fingerprint,
                stops=stops, recommendation=recommendation, run_url=run_url)
    questions = _read(repo, surface, base)
    asked = next((q for q in questions if q.fingerprint == fingerprint and _live(q)), None)
    if asked is not None:
        if asked.sha != sha and (not asked.sha or descends(sha, asked.sha)):
            _post(asked.card, MOVE_ACT, _moved_detail(sha))
        card = asked.card
    else:
        issue = linear_ops.create_card(
            title(repo, surface, len(stops)), text, repo_slug=repo,
            labels=(linear_ops.NO_CODE_LABEL,), lane=QUESTION_LANE)
        card = issue["identifier"]
    for other in questions:
        if other.card == card or not _live(other) or other.lane in CLOSED_LANES:
            continue
        _post(other.card, SUPERSEDE_ACT, _superseded_detail(
            surface, f"— {card} asks about this release's deletes now",
            f"This release now deletes something different, so this question "
            f"no longer applies. The question is on {card}."))
    return card


def close_released(repo: str, surface: str, tag: str, *, applied: str | None) -> None:
    """The deploy released `tag` on the surface. The card whose yes it used,
    `applied`, gets `Released as <tag>` and moves to Done; every other live
    question of the surface that is not closed is superseded, whatever its
    base. A second call writes nothing more."""
    questions = {q.card: q for q in _read(repo, surface, _ANY_BASE)}
    if applied:
        used = questions.get(applied)
        if used is None or not used.released:
            failed = linear_ops.cmd_comment(applied, f"Released as {tag}")
            if failed:
                raise linear_ops.LinearError(f"{applied} took no comment: {failed}")
        if used is None or used.lane != RELEASED_LANE:
            if not linear_ops.cmd_state(applied, RELEASED_LANE):
                raise linear_ops.LinearError(f"{applied} was not moved to {RELEASED_LANE}")
    for question in questions.values():
        if question.card == applied or not _live(question) or question.lane in CLOSED_LANES:
            continue
        _post(question.card, SUPERSEDE_ACT, _superseded_detail(
            surface, f"released as {tag} — this question no longer applies",
            f"The surface released {tag}, so the release these deletes were "
            "asked for has gone out. A later release that deletes the same "
            "resources asks again, on a new card."))
