#!/usr/bin/env python3
"""A PROOF criterion the proof run cannot read, or one reading an operator step
it is not blocked by, found before the critic reads the plan (DRE-6606).

The plan critic read a PROOF card's criteria for whether they are observable at
all, and nothing read them against what a dispatched proof run can actually
observe. DRE-6543 asked for `gh variable get` reads the token answers 403 to;
DRE-6431 row 6 asked for every repo in `config/repo-map.json`, two of which sit
in organizations the read token cannot reach; DRE-6042 asked the record to
quote the sweep's `proof-release:` line on a ready release, a line the sweep did
not print until DRE-6516; and DRE-6543 rows 3 and 4 read agent-bureau's
`BUREAU_DOCKER_RUNS_ON` as set while setting it was the open operator card
DRE-6478, with no `blockedBy` between the two. Every one was readable off the
plan before the CEO approved it.

So every reading is STRUCTURAL, in the seam's shape (`plan_seam.py`,
`plan_seam_gate.py`, DRE-3395/DRE-3398): computed before the critic reads,
appended to the structural file the gate forwards into the result, so the round
is a `SEND_BACK` naming the criterion whatever the model wrote.

## The six rules, each a fixed sentence

1. **Reach.** `proof_reach.out_of_reach` names a reading the run cannot make —
   `FINDING_REACH`, once per reading named.
2. **Operator step.** A criterion that names an operator card's id, or shares a
   backticked token with that card's TITLE, where the PROOF card is not
   `blocked_by` it — `FINDING_OPERATOR`.
3. **Sandbox press sent to a person** (DRE-7779). A criterion on a person's row
   (`waiting for the operator's press:` or `needs the CEO's press:`) that names
   a declared sandbox and a press on `SANDBOX_PRESSES`, on a PROOF whose
   reach caller the `console-sandbox-press` reading is held for —
   `FINDING_SANDBOX_PRESS`. Since DRE-7772 that press is the proof run's own
   `Sandbox press:` step, made as the console proof-reader, and a proof left
   waiting on a person for it waits for nothing (DRE-7711 waited from
   2026-10-19). A sandbox press not on the list (a project's Builders, DRE-6638)
   and one on a PROOF for a repo that holds no proof-reader are not this rule's;
   on the operator's row they are the next rule's. A declared sandbox is
   named by one of `SANDBOX_NAMES` or by a slug `SANDBOX_SLUG` matches, one
   ending `-sandbox` (DRE-9835); the declarations themselves are agent-bureau's
   and this check reads none of them. A sandbox whose slug does not end
   `-sandbox` is matched only by the phrases `the sandbox project` and `the
   sandbox`. `SANDBOX_PRESSES` copies `standards/card-quality.md`'s list, in
   order, and lives here because the declaration refuses a reading field it
   does not know.
4. **The operator's press** (DRE-7950). Any other criterion on the operator's
   row (`PERSON_ROWS[0]`, any case, any repo) — `FINDING_PERSON_PRESS`. A press
   only a person can make after merge, a machine update or a night-window
   apply, is written where `standards/card-quality.md` sends a step for a
   person (DRE-9734) — a machine-step row, a `proof-stage` block on this PROOF,
   or a card with a kept act's, the CEO's sign-in's or a production step's
   declared line — and the criterion reads its result; a proof row left
   waiting on the press parks the record on the operator. The CEO's row is a
   business decision of his and is not this rule's.
5. **The proof-stage block** (DRE-9734). A PROOF carrying a `proof-stage`
   block (`proof_stage.block`, DRE-9733) is checked by
   `proof_stage.check_card` — imported, never copied — over the card's title
   and description, `config/repo-map.json` and the slug of its own `repo:`
   label, with `main` read as `proof_stage.PLAN_TIME_SHA` and no sandbox, so
   the check makes no network read and every op names one and the same
   repository of the map (DRE-9835) — `FINDING_PROOF_STAGE`, once per refusal.
   A PROOF with no block, and a card that is not a PROOF, adds nothing.
6. **A window started after a release tag** (DRE-10088). A criterion that
   names a window (`WINDOW_WORD`: `hour`, `day` or `window`) and has a
   sentence in which the window, or `it`, `which` or `that`, `begins after`,
   `starts after` or `opens after` (`STARTS_A_WINDOW`), and `after` is
   followed within one clause — no `,`, `;` or `:` — by the noun `tag`
   (`AFTER_A_TAG`) — `FINDING_MOVING_TAG`, once per criterion. A window
   anchored on a merge or a stated time that names a tag in a later clause is
   not refused, so the remedy the finding gives passes. Other wordings of the
   same defect (`the first hour after the newest tag`, `later than every
   release tag`) are out of this rule's reach — the plan critic reads them.
   `proof_release.py` names the newest tag carrying a merge, and the release
   train re-cuts it without the epic's merges: DRE-9827's hour began after
   every console release tag in its release row, the console train cut five
   between 14:16 and 16:55 PT on 2026-12-09, about one every 40 minutes, and
   the hour never came. Read on every PROOF for every caller, whatever the
   reach. A criterion that names release tags and starts no window after one,
   DRE-9827's release row among them, is not this rule's.

## Whose reach a PROOF is read for

A proof run runs in the repo its card is labeled for, so a PROOF card is read
for the reach of its own `repo:` label's slug when it carries exactly one that
the repo map holds — a pipeline epic's agent-bureau PROOF is read for
agent-bureau's reach (DRE-7772, DRE-7779). Every PROOF in every plan is read
this way. A card with no `repo:` label, with one the map does not hold, or with
two, is read for the `--caller` / `GITHUB_REPOSITORY` caller, as before. The
`Local screen:` reading still reads the plan checkout's own `proof-local.json`.

## What an operator card is

Open (`plan_critic.shipped_work_is_a_finding`), not a PROOF title
(`proof_and_demo.is_proof`), not the PROOF card being read, and either wearing
the hold label or the `operator-step` mark, or routed `OPERATOR` by the routing
vocabulary's own reads — `routing_verdict.label_verdict` on its labels,
`routing_verdict.title_verdict` on its title. The PROOF exclusion is the point:
every proof card wears the labels that route `OPERATOR`, so without it a proof
card would count as an operator card of itself, and every other open proof as
one too.

The match reads the operator card's TITLE, never its body: a title names the
one thing the step sets, and a body quotes half the pipeline's tags. A title
token is a backticked span, or a bare `LIKE_THIS` name — DRE-6478 as filed
writes `BUREAU_DOCKER_RUNS_ON` with no backticks, and a bare common word
(`main`, `stable`) is never one.

The candidates are the epic's siblings and every record `operator-cards --out`
wrote: every open card on the board wearing one of the operator labels, PROOF
titles and epics dropped, so a cross-epic operator card (DRE-6478 was one) is
seen and no proof card ever is.

CLI:
  findings --detail-file F [--operator-cards-file F] [--structural-file F]
           [--note-file F] [--caller SLUG] [--proof-local F]
      `children-json` records on stdin, `children-detail` records in F. Prints
      the finding lines (or `no criterion out of reach — …`), APPENDS them to
      the structural file (never truncates it: `plan_seam.py findings` writes
      it first and the gate reads both), appends a block to an EXISTING note
      file, and always exits 0.
  operator-cards --out F
      Every open operator card, as `{identifier, title, body, labels, state}`
      records. A failed read writes `[]` and says so on stderr; exits 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkbox_marks  # noqa: E402
import dead_run  # noqa: E402
import plan_critic  # noqa: E402
import plan_seam  # noqa: E402
import proof_and_demo  # noqa: E402
import proof_reach  # noqa: E402
import proof_record  # noqa: E402
import proof_stage  # noqa: E402
import routing_verdict  # noqa: E402

#: The reach finding, one per reading named. `tests/test_plan_proof_reach.py`
#: pins the words and `standards/plan-critic.md` quotes them.
FINDING_REACH = ("{proof}: criterion “{criterion}” asks for a reading the proof "
                 "run cannot make — {what} ({why}); write it as what the run can "
                 "observe, or drop it.")

#: The operator-step finding, one per operator card a criterion reads.
FINDING_OPERATOR = ("{proof}: criterion “{criterion}” reads the result of "
                    "operator step {operator} (“{title}”) and is not blocked by "
                    "it — add the blockedBy relation, or reword the criterion.")

#: The sandbox-press finding, one per criterion that sends a listed sandbox
#: press to a person (DRE-7779).
FINDING_SANDBOX_PRESS = ("{proof}: criterion “{criterion}” sends a press on the "
                         "sandbox project to a person — write it as a `Sandbox "
                         "press:` step the proof run makes as the console "
                         "proof-reader, or drop it.")

#: The operator's-press finding, one per criterion that waits on the
#: operator's press and is not already a sandbox finding (DRE-7950).
FINDING_PERSON_PRESS = ("{proof}: criterion “{criterion}” waits on the operator's "
                        "press, a step only a person can make after merge — write "
                        "that step where standards/card-quality.md sends it (a "
                        "machine-step row, a proof-stage block on this PROOF, or a "
                        "card with a kept act's, the CEO's sign-in's or a production "
                        "step's declared line), and write the criterion as the "
                        "reading of its result.")

#: The proof-stage finding, one per refusal `proof_stage.check_card` gives a
#: PROOF's `proof-stage` block (DRE-9734).
FINDING_PROOF_STAGE = "{proof}: proof-stage block — {refusal}"

#: The moving-tag finding, one per criterion that starts its window after a
#: release tag the proof run reads (DRE-10088, after DRE-9827).
FINDING_MOVING_TAG = ("{proof}: criterion “{criterion}” starts its window after a "
                      "release tag the proof run reads, and `proof_release.py` names "
                      "the newest tag carrying a merge, which the release train "
                      "re-cuts without the epic's merges — anchor the window on the "
                      "epic's own merges or a time the plan states, or drop it.")

#: A criterion that names a window.
WINDOW_WORD = re.compile(r"\b(?:hour|day|window)s?\b", re.IGNORECASE)

#: The window's start: `begins after`, `starts after` or `opens after`, with
#: the window (`hour`, `day`, `window`) or a pronoun for it (`it`, `which`,
#: `that`) as its subject, so a run or a step starting after a tag is not one.
STARTS_A_WINDOW = re.compile(
    r"\b(?:hour|day|window|it|which|that)s?\s+(?:begins|starts|opens)\s+after\b",
    re.IGNORECASE)

#: The tag the window is set after: `after`, then the noun `tag` within one
#: clause — no `,`, `;` or `:` between, at most 60 characters — so a tag named
#: in a later clause is not the window's anchor. The verb (`tags the record`)
#: is not a tag, so only `tags` is excused by a determiner after it: the noun
#: `tag` followed by a clause (`the release tag that carries the merge`) is
#: still the anchor.
AFTER_A_TAG = re.compile(
    r"\bafter\b[^,;:]{0,60}?(?:\btag\b"
    r"|\btags\b(?!\s+(?:the|a|an|its|this|that|each|every)\b))",
    re.IGNORECASE)

#: Where a sentence ends: `.`, `!` or `?` before whitespace, so a path's or a
#: version's dot (`proof_release.py`, `v1.6.854`) is not one.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

#: The reading whose `held_for` names the repos whose proof run holds the
#: console proof-reader.
SANDBOX_READING = "console-sandbox-press"

#: A declared sandbox (DRE-9835), by the names a criterion writes it with:
#: agent-bureau's sandbox by its slug and its display name, `Agent Bureau
#: Sandbox` (DRE-7439), and any declared sandbox by the phrases `the sandbox
#: project` and `the sandbox`. A declared sandbox whose slug ends `-sandbox`
#: is matched by its slug too, through `SANDBOX_SLUG`; one whose slug does not
#: is matched only by those two phrases.
SANDBOX_NAMES = ("agent-bureau-demo", "Agent Bureau Sandbox", "the sandbox project",
                 "the sandbox")

#: A declared sandbox's slug: a whole word of letters, digits and hyphens
#: ending `-sandbox`, with an optional `-<digits>` after it
#: (`proof-trial-sandbox`, `onboard-sandbox-6`).
SANDBOX_SLUG = r"(?<![\w-])[a-z0-9][a-z0-9-]*-sandbox(?:-\d+)?(?![\w-])"

#: The sandbox presses, the copy of `standards/card-quality.md`'s one list
#: (DRE-7772), in its order: each console operation, and the press in plain
#: words. The epic's PROOF holds both equal to agent-bureau's
#: `SANDBOX_PRESS_MUTATIONS`. DRE-8305 added the twenty after the first two
#: (then six), the Initiatives page's writes; DRE-8727 the eight after those,
#: the Loops 1 epic's (DRE-8698) loop presses; DRE-8937 the eight after those,
#: the Loops 2 epic's (DRE-8699) KPI presses; DRE-9034 the three after those,
#: the Loops 3 epic's (DRE-8700) follow-up and asks; DRE-9044 the one after
#: those, the Loops 4 epic's (DRE-8701) saved thought; DRE-9077 the one after
#: that, the KPI page epic's (DRE-8702) ask why; DRE-10254 the last one, the
#: Initiatives-by-project epic's (DRE-10250) Set project, which reads
#: "sets the initiative's project" and "set project on the initiative" alike.
#: DRE-9201 took the four task presses
#: off the front when Tasks retired under Loops (DRE-8704). DRE-9221 put
#: DRE-8032's `stopDeskTurn`, the Desk speed script's Stop, after the two Desk
#: presses, so the Initiatives twenty now follow the first three.
_A = r"(?:a|an|one|the)\s+(?:[\w-]+\s+)?"
_S = r"['’]s"
SANDBOX_PRESSES = (
    ("sendProjectAgentMessage", rf"\b(?:send|sends|sent|sending)\s+{_A}desk\s+message\b"
                                rf"|\bopen(?:s|ed|ing)?\s+{_A}conversation\b"),
    ("answerDeskPermission", rf"\banswer(?:s|ed|ing)?\s+{_A}desk\s+"
                             rf"(?:allow|deny|permission)\b"),
    ("stopDeskTurn", rf"\bstop(?:s|ped|ping)?\s+{_A}desk\s+turn\b"),
    ("startInitiativeDraft", rf"\bstart(?:s|ed|ing)?\s+{_A}initiative\s+draft\b"),
    ("saveInitiativeDraft", rf"\bsav(?:e|es|ed|ing)\s+{_A}initiative\s+draft\b"),
    ("discardInitiativeDraft", rf"\bdiscard(?:s|ed|ing)?\s+{_A}initiative\s+draft\b"),
    ("sendToPlanning", rf"\b(?:send|sends|sent|sending)\s+{_A}card\s+to\s+planning\b"),
    ("setCardRepo", rf"\bset(?:s|ting)?\s+{_A}card{_S}\s+repo\b"),
    ("buildCardByHand", rf"\b(?:build|builds|built|building)\s+{_A}card\s+by\s+hand\b"),
    ("cancelCard", rf"\bcancel(?:s|l?ed|l?ing)?\s+{_A}card\b"),
    ("undoCancel", rf"\b(?:undo|undoes|undid|undone|undoing)\s+{_A}cancel\b"),
    ("markCardChecked", rf"\bmark(?:s|ed|ing)?\s+{_A}card\s+(?:as\s+)?checked\b"),
    ("remindCard", rf"\b(?:send|sends|sent|sending)\s+{_A}reminder\s+on\s+{_A}card\b"),
    ("answerCard", rf"\banswer(?:s|ed|ing)?\s+{_A}card\b"),
    ("commentOnCard", rf"\bcomment(?:s|ed|ing)?\s+on\s+{_A}card\b"),
    ("writeEpicCards", rf"\b(?:write|writes|wrote|written|writing)\s+{_A}epic{_S}\s+cards\b"),
    ("cancelEpic", rf"\bcancel(?:s|l?ed|l?ing)?\s+{_A}epic\b"),
    ("answerPlanner", rf"\banswer(?:s|ed|ing)?\s+{_A}planner\b"),
    ("addInitiativeContext", rf"\badd(?:s|ed|ing)?\s+context\s+to\s+{_A}initiative\b"),
    ("deleteInitiativeContext", rf"\bdelet(?:e|es|ed|ing)\s+{_A}initiative{_S}\s+context\b"),
    ("addInitiativeFile", rf"\badd(?:s|ed|ing)?\s+{_A}file\s+to\s+{_A}initiative\b"),
    ("updateInitiativeFile", rf"\bupdat(?:e|es|ed|ing)\s+{_A}initiative{_S}\s+file\b"),
    ("deleteInitiativeFile", rf"\bdelet(?:e|es|ed|ing)\s+{_A}initiative{_S}\s+file\b"),
    ("recordLoop", rf"\brecord(?:s|ed|ing)?\s+{_A}loop\b"),
    ("answerLoop", rf"\banswer(?:s|ed|ing)?\s+{_A}loop\b"),
    ("trackThis", rf"\btrack(?:s|ed|ing)?\s+{_A}ask\s+as\s+{_A}loop\b"),
    ("moveLoop", rf"\bmov(?:e|es|ed|ing)\s+{_A}loop\b"),
    ("snoozeLoop", rf"\bsnooz(?:e|es|ed|ing)\s+{_A}loop\b"),
    ("nudgeLoop", rf"\bnudg(?:e|es|ed|ing)\s+{_A}loop\b"),
    ("closeLoop", rf"\bclos(?:e|es|ed|ing)\s+{_A}loop\b"),
    ("markNotALoop", rf"\bmark(?:s|ed|ing)?\s+{_A}loop\s+(?:as\s+)?not\s+a\s+loop\b"),
    ("reviseKpi", rf"\brevis(?:e|es|ed|ing)\s+{_A}kpi\b"),
    ("closeKpi", rf"\bclos(?:e|es|ed|ing)\s+{_A}kpi\b"),
    ("retireKpi", rf"\bretir(?:e|es|ed|ing)\s+{_A}kpi\b"),
    ("moveKpi", rf"\bmov(?:e|es|ed|ing)\s+{_A}kpi\b"),
    ("linkKpiLoop", rf"\blink(?:s|ed|ing)?\s+{_A}kpi\s+(?:and|to|with)\s+{_A}loop\b"),
    ("unlinkKpiLoop", rf"\bunlink(?:s|ed|ing)?\s+{_A}kpi\s+(?:and|from)\s+{_A}loop\b"),
    ("proposeKpi", rf"\bpropos(?:e|es|ed|ing)\s+{_A}kpi\b"),
    ("confirmKpi", rf"\bconfirm(?:s|ed|ing)?\s+{_A}kpi\b"),
    ("followUpLoop", rf"\b(?:send|sends|sent|sending)\s+{_A}follow[-\s]?up\s+on\s+{_A}loop\b"),
    ("askLoopStatus", rf"\bask(?:s|ed|ing)?\s+{_A}loop\s+for\s+{_A}status\b"),
    ("askLoopAgain", rf"\bask(?:s|ed|ing)?\s+{_A}loop\s+again\b"),
    ("saveThought", rf"\bsav(?:e|es|ed|ing)\s+{_A}thought\s+for\s+later\b"),
    ("askKpiWhy", rf"\bask(?:s|ed|ing)?\s+why\s+{_A}kpi\s+(?:has\s+)?mov(?:ed|es)\b"),
    ("setInitiativeProduct", (rf"\bset(?:s|ting)?\s+{_A}initiative{_S}\s+project\b"
                              rf"|\bset(?:s|ting)?\s+(?:{_A})?project\s+(?:on|of|for)\s+"
                              rf"{_A}initiative\b")),
)

#: The rows that send a press to a person.
PERSON_ROWS = ("waiting for the operator's press:", "needs the CEO's press:")

#: The heading the block opens with when it is appended to the mechanical note.
NOTE_HEADING = ("Proof reach (structural — a send-back at the first critic, "
                "not advice):")

#: How much of a criterion a finding quotes, cut as `proof_record` cuts a row.
CUT = 70

#: The verdict the routing vocabulary gives a person's no-code step.
OPERATOR = "OPERATOR"

#: The repo's own declaration of the pages a local run opens, read from the
#: product checkout the plan workflow runs in.
PROOF_LOCAL = ".github/bureau/proof-local.json"

_BACKTICKED = re.compile(r"`([^`\n]+)`")
#: A bare `LIKE_THIS` name in a title: at least one underscore, so no plain word.
_BARE_NAME = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![\w-])")

Reading = namedtuple("Reading", "lines criteria proofs")


# --- The labels, derived ----------------------------------------------------

def operator_labels(doc: dict | None = None) -> tuple:
    """The labels that make a card an operator card: the hold label, the
    `operator-step` mark, and every label the routing vocabulary routes
    `OPERATOR` — in that order, without repeats."""
    out = [dead_run.HOLD_LABEL, routing_verdict.OPERATOR_STEP_LABEL]
    for label, verdict in routing_verdict.label_map(doc).items():
        if verdict == OPERATOR and label not in out:
            out.append(label)
    return tuple(out)


def _labels(record: dict) -> list[str]:
    return [str(l).strip().lower() for l in record.get("labels") or []]


def is_operator_card(record: dict, proof_id: str = "", doc: dict | None = None) -> bool:
    title = record.get("title") or ""
    if not record.get("identifier") or record.get("identifier") == proof_id:
        return False
    if not plan_critic.shipped_work_is_a_finding(record) or proof_and_demo.is_proof(title):
        return False
    labels = _labels(record)
    if {dead_run.HOLD_LABEL, routing_verdict.OPERATOR_STEP_LABEL} & set(labels):
        return True
    return OPERATOR in (routing_verdict.label_verdict(labels, doc),
                        routing_verdict.title_verdict(title, doc))


# --- One PROOF card ---------------------------------------------------------

def criteria(body: str) -> list[str]:
    """The checkbox items under the acceptance heading, closing rows dropped."""
    out = []
    for line in routing_verdict.acceptance_section(body or "") or []:
        item = checkbox_marks.ITEM.match(line)
        if item and not proof_record.is_closing_row(item.group("text")):
            out.append(item.group("text"))
    return out


def proof_cards(records) -> list[dict]:
    """The PROOF children still to be proven, in record order."""
    return [r for r in records or []
            if proof_and_demo.is_proof(r.get("title") or "")
            and plan_critic.shipped_work_is_a_finding(r)]


def _title_tokens(title: str) -> set:
    """Backticked or bare, a title token is a variable-style name: one with
    an underscore. A plain word — `main`, `stable`, `v4` — never counts."""
    spans = {t.strip() for t in _BACKTICKED.findall(title or "")}
    return ({t for t in spans if "_" in t}
            | set(_BARE_NAME.findall(title or "")))


def _names(criterion: str, ident: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(ident)}(?!\w)", criterion) is not None


def reads_operator_step(criterion: str, operator: dict) -> bool:
    tokens = {t.strip() for t in _BACKTICKED.findall(criterion)}
    return (_names(criterion, operator["identifier"])
            or bool(tokens & _title_tokens(operator.get("title") or "")))


def _one_line(text: str) -> str:
    return " ".join(str(text).split())


def _reach_lines(proof: dict, criterion: str, reach: dict) -> list[str]:
    out = []
    for said in proof_reach.out_of_reach(criterion, **reach):
        what, _, why = said.partition(" — ")
        out.append(_one_line(FINDING_REACH.format(
            proof=proof["identifier"], criterion=proof_record._cut(criterion, CUT),
            what=what, why=why)))
    return out


def _operator_lines(proof: dict, criterion: str, operators: list[dict]) -> list[str]:
    blocked = set(proof.get("blocked_by") or [])
    return [_one_line(FINDING_OPERATOR.format(
                proof=proof["identifier"], criterion=proof_record._cut(criterion, CUT),
                operator=op["identifier"], title=op.get("title") or ""))
            for op in operators
            if op["identifier"] not in blocked and reads_operator_step(criterion, op)]


def _sandbox_name(criterion: str) -> bool:
    return (any(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", criterion,
                          re.IGNORECASE) for name in SANDBOX_NAMES)
            or re.search(SANDBOX_SLUG, criterion, re.IGNORECASE) is not None)


def sandbox_presses(criterion: str) -> list[str]:
    """The `SANDBOX_PRESSES` operations `criterion` names, by the operation
    itself or by the press in plain words, in the list's order."""
    return [op for op, pattern in SANDBOX_PRESSES
            if re.search(rf"(?<!\w){re.escape(op)}(?!\w)", criterion, re.IGNORECASE)
            or re.search(pattern, criterion, re.IGNORECASE)]


def _person_row(criterion: str, rows=PERSON_ROWS) -> bool:
    text = criterion.replace("’", "'").casefold()
    return any(row.casefold() in text for row in rows)


def waits_on_the_operators_press(criterion: str) -> bool:
    """The operator's row in `criterion`; the CEO's row is his decision."""
    return _person_row(criterion, PERSON_ROWS[:1])


def sends_sandbox_press_to_a_person(criterion: str) -> bool:
    """A person's row, a sandbox name and a listed press, all in `criterion`."""
    return (_person_row(criterion) and _sandbox_name(criterion)
            and bool(sandbox_presses(criterion)))


def _sandbox_held_for(doc) -> list:
    """The repos whose proof run holds the console proof-reader, off the reading."""
    for r in proof_reach.readings(doc):
        if r.get("id") == SANDBOX_READING:
            return list(r.get("held_for") or [])
    return []


def reach_caller(proof: dict, caller_slug, repo_map: dict):
    """The PROOF's own `repo:` label slug when it carries exactly one the repo
    map holds, else `caller_slug` as it was given."""
    slugs = [l[len(plan_critic._REPO_LABEL):].strip() for l in _labels(proof)
             if l.startswith(plan_critic._REPO_LABEL)]
    if len(slugs) == 1 and slugs[0] in repo_map:
        return slugs[0]
    return caller_slug


def _holds_proof_reader(caller, held_for: list, repo_map: dict) -> bool:
    if caller is False:
        return False
    try:
        slug, _ = proof_reach._caller(caller, repo_map)
    except ValueError:
        return False
    return slug in held_for


def _sandbox_lines(proof: dict, criterion: str) -> list[str]:
    if not sends_sandbox_press_to_a_person(criterion):
        return []
    return [_one_line(FINDING_SANDBOX_PRESS.format(
        proof=proof["identifier"], criterion=proof_record._cut(criterion, CUT)))]


def _person_press_lines(proof: dict, criterion: str) -> list[str]:
    if not waits_on_the_operators_press(criterion):
        return []
    return [_one_line(FINDING_PERSON_PRESS.format(
        proof=proof["identifier"], criterion=proof_record._cut(criterion, CUT)))]


def starts_after_a_tag(criterion: str) -> bool:
    """A window named, and one sentence starting it after a tag."""
    text = _one_line(criterion)
    return (WINDOW_WORD.search(text) is not None
            and any(STARTS_A_WINDOW.search(s) and AFTER_A_TAG.search(s)
                    for s in SENTENCE_END.split(text)))


def _moving_tag_lines(proof: dict, criterion: str) -> list[str]:
    if not starts_after_a_tag(criterion):
        return []
    return [_one_line(FINDING_MOVING_TAG.format(
        proof=proof["identifier"], criterion=proof_record._cut(criterion, CUT)))]


def _card_repo(proof: dict, repo_map: dict):
    """The slug of the PROOF's one `repo:` label the map holds, or None."""
    slugs = [l[len(plan_critic._REPO_LABEL):].strip() for l in _labels(proof)
             if l.startswith(plan_critic._REPO_LABEL)]
    held = [s for s in slugs if s in repo_map]
    return held[0] if len(held) == 1 else None


def _stage_lines(proof: dict, repo_map: dict) -> list[str]:
    """One `FINDING_PROOF_STAGE` line per refusal of the PROOF's block."""
    text = f"{proof.get('title') or ''}\n{proof.get('body') or ''}"
    try:
        if proof_stage.block(text) is None:
            return []
    except ValueError:
        pass  # a malformed block: check_card gives the refusal
    slugs = {k: v for k, v in repo_map.items()
             if isinstance(v, str) and not str(k).startswith("_")}
    try:
        refusals = proof_stage.check_card(text, slugs, _card_repo(proof, slugs),
                                          proof_stage.PLAN_TIME_SHA)
    except Exception as exc:  # noqa: BLE001 — an unchecked block is never a pass
        refusals = [f"the block could not be checked ({exc!r})"]
    return [_one_line(FINDING_PROOF_STAGE.format(proof=proof["identifier"], refusal=r))
            for r in refusals]


def findings(cards, details, operator_cards=(), *, doc=None, repo_map=None,
             caller_slug=None, local=None, acts=None, routing=None) -> Reading:
    """Every finding over the epic's PROOF children, in record order.

    `cards` and `details` are the two board reads `plan_seam.join` merges;
    `operator_cards` are `operator-cards --out` records. Each PROOF is read for
    `reach_caller`'s reach: its own `repo:` label, else `caller_slug`. The
    reach keywords go to `proof_reach.out_of_reach` as they are. A caller the
    repo map does not carry cannot be read for reach, so the reach and sandbox
    rules are skipped for a PROOF read for it and the operator's-press and
    operator rules still run — the CLI says so on stderr. The moving-tag rule
    runs for every caller. A criterion the sandbox rule refuses is not refused
    again as the operator's press. Every PROOF's `proof-stage` block is
    checked last, after its criteria.
    """
    records = plan_seam.join(cards, details)
    doc = proof_reach.load() if doc is None else doc
    if repo_map is None:
        repo_map = proof_reach._json(proof_reach.ROOT, proof_reach.REPO_MAP)
    held_for = _sandbox_held_for(doc)
    candidates, seen = [], set()
    for rec in list(records) + [r for r in operator_cards or [] if isinstance(r, dict)]:
        ident = rec.get("identifier")
        if ident and ident not in seen:
            seen.add(ident)
            candidates.append(rec)
    lines, read, proofs = [], 0, proof_cards(records)
    for proof in proofs:
        caller = reach_caller(proof, caller_slug, repo_map)
        reach = {"doc": doc, "repo_map": repo_map, "caller_slug": caller,
                 "local": local, "acts": acts}
        sandbox = _holds_proof_reader(caller, held_for, repo_map)
        operators = [c for c in candidates
                     if is_operator_card(c, proof["identifier"], routing)]
        for criterion in criteria(proof.get("body") or ""):
            read += 1
            if caller is not False:
                lines += _reach_lines(proof, criterion, reach)
            pressed = _sandbox_lines(proof, criterion) if sandbox else []
            lines += pressed or _person_press_lines(proof, criterion)
            lines += _operator_lines(proof, criterion, operators)
            lines += _moving_tag_lines(proof, criterion)
        lines += _stage_lines(proof, repo_map)
    return Reading(lines, read, len(proofs))


# --- The operator cards, read off the board ---------------------------------

#: Every open card wearing one of the labels, a page at a time. An epic is
#: read for its children so it can be dropped: a parent is never a blocker.
OPERATOR_CARDS_QUERY = """query($labels: [String!], $after: String) {
  issues(first: 50, after: $after, filter: {
    labels: {name: {in: $labels}},
    state: {type: {nin: ["completed", "canceled"]}}
  }) {
    nodes {
      identifier title description
      state { name }
      labels { nodes { name } }
      children(first: 1) { nodes { id } }
    }
    pageInfo { hasNextPage endCursor }
  }
}"""


def operator_cards(doc: dict | None = None) -> list[dict]:
    """Every open operator card on the board, PROOF titles and epics dropped."""
    import linear_ops  # the network, imported only by the command that uses it

    nodes = linear_ops.gql_paged(OPERATOR_CARDS_QUERY,
                                 {"labels": list(operator_labels(doc))})
    out, seen = [], set()
    for node in nodes:
        ident = node.get("identifier")
        if not ident or ident in seen or ((node.get("children") or {}).get("nodes")):
            continue
        record = {
            "identifier": ident,
            "title": node.get("title") or "",
            "body": node.get("description") or "",
            "labels": [l.get("name") for l in (node.get("labels") or {}).get("nodes") or []
                       if l.get("name")],
            "state": (node.get("state") or {}).get("name") or "",
        }
        if is_operator_card(record, doc=doc):
            seen.add(ident)
            out.append(record)
    return out


# --- CLI --------------------------------------------------------------------

def _json_file(path: str | None, what: str):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        print(f"plan proof reach: could not read {what} {path} ({exc}) — "
              "reading none", file=sys.stderr)
        return None


def _records(value) -> list:
    return value if isinstance(value, list) else []


def _local(path: str | None):
    if not path or not os.path.isfile(path):
        return None
    loaded = _json_file(path, "the proof-local declaration")
    return loaded if isinstance(loaded, dict) else None


def _caller(slug: str | None):
    """The caller for `out_of_reach`, or False when the map does not carry it.

    An empty slug falls back to the run's own `owner/name`, which
    `out_of_reach` reads as well, and only then to its default."""
    caller = slug or os.environ.get("GITHUB_REPOSITORY") or None
    try:
        proof_reach.out_of_reach("", caller_slug=caller)
    except (ValueError, OSError) as exc:
        print(f"plan proof reach: {exc} — the reach rule is not read, the "
              "operator-step rule is", file=sys.stderr)
        return False
    return caller


def _append_structural(path: str | None, lines: list[str]) -> None:
    """Appended, never written: the seam wrote the file first and the gate
    reads both. Nothing to say opens nothing, so an absent file stays absent."""
    if not path or not lines:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")
    except OSError as exc:
        print(f"plan proof reach: could not append to {path}: {exc}", file=sys.stderr)


def _append_note(path: str | None, lines: list[str]) -> None:
    if not path or not lines or not os.path.isfile(path):
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n" + NOTE_HEADING + "\n")
            for line in lines:
                fh.write(f"- {line}\n")
    except OSError as exc:
        print(f"plan proof reach: could not append to {path}: {exc}", file=sys.stderr)


def _cmd_findings(args) -> int:
    cards = _records(plan_seam._stdin_json([]))
    details = _records(_json_file(args.detail_file, "the children detail"))
    operators = _records(_json_file(args.operator_cards_file, "the operator cards"))
    try:
        reading = findings(cards, details, operators, caller_slug=_caller(args.caller),
                           local=_local(args.proof_local))
    except Exception as exc:  # noqa: BLE001 — input to a critic, never a crash
        print(f"plan proof reach: could not read the plan ({exc!r}) — no "
              "finding is written", file=sys.stderr)
        reading = Reading([], 0, 0)
    _append_structural(args.structural_file, reading.lines)
    _append_note(args.note_file, reading.lines)
    if not reading.lines:
        print(f"no criterion out of reach — {reading.criteria} criteria read on "
              f"{reading.proofs} proof card(s)")
    for line in reading.lines:
        print(line)
    return 0


def _cmd_operator_cards(args) -> int:
    try:
        cards = operator_cards()
    except Exception as exc:  # noqa: BLE001 — an empty list under-reports
        print(f"plan proof reach: could not read the operator cards ({exc}) — "
              "writing none, so only the epic's own are read", file=sys.stderr)
        cards = []
    try:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(cards, fh, ensure_ascii=False, indent=1)
    except OSError as exc:
        print(f"plan proof reach: could not write {args.out}: {exc}", file=sys.stderr)
    print(f"{len(cards)} open operator card(s) written to {args.out}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("findings", help="proof-reach findings; children-json on stdin")
    f.add_argument("--detail-file", required=True,
                   help="children-detail records, for titles and blocked_by")
    f.add_argument("--operator-cards-file", default=None,
                   help="operator-cards --out records, for cross-epic operator cards")
    f.add_argument("--structural-file", default=None,
                   help="the seam's structural file, appended to")
    f.add_argument("--note-file", default=None,
                   help="an existing mechanical note to append the findings to")
    f.add_argument("--caller", default=None,
                   help="the epic's repo: label slug, read for a PROOF that carries "
                        "no one repo: label the map holds (default: "
                        f"$GITHUB_REPOSITORY, then {proof_reach.SELF})")
    f.add_argument("--proof-local", default=PROOF_LOCAL,
                   help="the repo's proof-local declaration, read when present")
    f.set_defaults(fn=_cmd_findings)

    o = sub.add_parser("operator-cards", help="every open operator card, as JSON")
    o.add_argument("--out", required=True, help="where the records are written")
    o.set_defaults(fn=_cmd_operator_cards)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
