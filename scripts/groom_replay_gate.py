#!/usr/bin/env python3
"""The judge of a change to the verify step (DRE-7972).

`groom_replay.py` (DRE-7239) replays a stored proposal through the verify
leg, and `groom_replay_cases.py` (DRE-7971) keeps every removal a person
recorded as a case. Nothing said whether a pull request reached the verify
step, or whether a case steady on `main` (DRE-9503) failed on it. This module
says both, and writes each case's `main` block. It runs no model and makes no
Linear or door read: it reads `git diff`, the cases, and the verified
proposal a replay leaves behind.

  * `reach --base <sha> --head <sha> [--gate-set …]` — true when a path the
    diff changes is in `VERIFY_STEP_PATHS`, and true with the reason when
    `git diff --name-only --no-renames <base>...<head>` or the gate set
    cannot be read (fail open, the CI rule in `standards/engineering.md`).
    A rename names its old path, so renaming a listed file away reaches.
    `cards` is the number of distinct cards in the gate set, 0 when it cannot
    be read. Under GitHub Actions it writes `reached=` and `cases=` to
    `$GITHUB_OUTPUT`.

        groom-replay-gate: reach <true|false> cards=<n> — <why>

  * `judge --proposal <proposal-verified.json> [--targets …] [--cases …]
    [--out …]` — one line per case, then a count line, then a `failed
    closed` line for each way the run failed closed; exit 1 when a case
    steady on `main` fails its `expect` on the change, when such a case was
    not checked, or when no case was checked at all.

        groom-replay-gate: <case> expect=<expect> main=<pass|fail|none> head=<ended|none> search=<door|linear|none> <pass|fail|not judged>[ — REGRESSED| — UNCHECKED: <why>| — now passes| — not steady: <n> of 2 passes in a row]
        groom-replay-gate: <n> cases — <p> pass, <f> fail, <x> not judged, <r> regressed
        groom-replay-gate: failed closed — rate-limited: could not read <repo> for <case> (<card>), not a finding about this change — re-run all jobs: re-running only the failed job re-reads the same lookup
        groom-replay-gate: failed closed — <u> case(s) is/are steady on main and was/were not checked: <case> (<card>, <why>), …
        groom-replay-gate: failed closed — no case was checked: the replay judged none of the <n> cases

  * `record-main --proposal <proposal-verified.json> --at <ISO> [--cases …]`
    — the same lines, and each case's `main` block rewritten from a replay of
    `main`. It is the only writer of `main`. A card the replay did not judge
    gets `passes: null` and of its earlier block only the count is kept, as
    the card says: its ratchet waits for the next replay that judges it.
    Under GitHub Actions it writes the count line to `$GITHUB_OUTPUT` as
    `count=`, which the week's pull request body carries. A regression never
    fails it, but a replay that judged no case does, when a case passes on
    `main` (below): it writes nothing, prints the `no case was checked` line
    after the count line, and exits 1.

## The ratchet

A case that has never passed on `main` exists precisely because the verify
step got that card wrong, so it cannot block every change to the step. Only
a case steady on `main` can fail a run — it is `regressed` when it ends, on
the change, where it fails its `expect`. Every other case is reported as
pass, fail or not judged, and one that passes is `now passes`: the next
Sunday's replay on `main` records it once the change merges.

Steady is `groom_replay_cases.steady` (DRE-9503): `main.passes` is true and
`main.passes_in_a_row` is at least `GATE_MIN_PASSES`, 2. `record-main`
writes the count — the earlier count plus one when the replay judged the
case and it passed, 0 when it failed, unchanged when it did not judge it —
and `build` puts only a steady case in the gate set. The count is of weeks,
not of replays: a pass counts only when `--at` falls in a later
`groom_scorecard` week (Sunday to Saturday, Pacific) than the earlier
block's `at`, so a dispatch that re-runs a week after its pull request
merged reads the block that week already counted and leaves the count
where it is (`same_reading`). A fail inside the same week still resets it
to 0 — a fail is new information whenever it comes — and an `at` that does
not read as a time is a new reading. A case that passes on
`main` and is not yet steady ends its line `not steady: <n> of 2 passes in a
row` and never fails the run: bureau-pipeline #1532 sat red on DRE-3701,
whose answer flips between Cancel and Planning on one pin, because one
Sunday's Cancel made it a merge gate.

A case card is judged when its row in the verified proposal carries a
`verify` record whose verdict is an answer — not `excluded`, and not
`unverified` — and it ends somewhere that says something
(`groom_replay_cases.passes`). Anything else — a crashed leg, a card the
window did not reach, a card left out of the gate set — is `not judged`,
never a pass.

## Failing closed (DRE-8741)

`not judged` is never silent either. A case steady on `main` is in the
gate set because the replay is meant to check it, so when the run leaves it
`not judged` it is `unchecked`: its line ends with why — the
`unverified` record's reason (`agent step failed`, …), `excluded` and its
reason, `no verify record`, or `not on the replayed proposal` — and the run
fails. A run that judged no case at all fails too, whatever `main` says.
Gate run 41370789518 is why: its one verify leg crashed on startup, the
record said `unverified (agent step failed)`, and the judge read the card's
`not-verified` as off Planning, a pass.

`record-main` fails closed on the same reading (DRE-9690). A replay of
`main` that judged no case, over cases of which at least one has
`passes: true` on `main`, would turn every one of them `not judged` and let
`build` empty the gate set — so it writes nothing and exits 1, and the
Sunday job stops before `build`. bureau-pipeline #1610 is why: a stale
artifact judged none of 20 cases, `record-main` wrote all 20 `not judged`
and exited 0, and the gate set went from 13 cards to 0. With no case passing
on `main` there is nothing to lose, and the `not judged` blocks are written.

## A rate-limited lookup (DRE-8859)

An unchecked case whose reason holds `lookup failed: ` and `rate limited: `
was left so by a lookup leg GitHub throttled — the fleet shares one
installation — and that is infrastructure, not a finding about the change.
It still fails the run: an unchecked case is unchecked whatever the cause.
But the `--out` document lists it under `rate_limited`, and a line before
the others names it so and says to re-run every job: the lookup leg ended
`success`, so re-running only the failed `judge` re-reads the same record.
Gate run 41439594582 is why: three re-runs of `judge` alone read it again.

`--targets` names the `verify-targets.json` of the same run, and each case's
line says which search its card was judged on: the row's
`matched_work.source`, `door` or `linear`, else `none`. It is reported and
never changes a verdict.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess  # nosec B404 — a fixed-arg `git diff`, argv list, never a shell
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import groom_lookups  # noqa: E402 — the words a rate-limited lookup leaves
import groom_replay  # noqa: E402 — where a card ended
import groom_replay_cases  # noqa: E402 — the cases, `passes`, the gate set
import groom_scorecard  # noqa: E402 — the week a replay of `main` counts for
import groom_verify_agent  # noqa: E402 — the two verdicts that are no answer

ROOT = Path(__file__).resolve().parent.parent

TAG = "groom-replay-gate:"

#: The files a replay exercises: the verify agent, its lookups, routing and
#: brief, the replay itself, the workflow that runs them — and the two modules
#: whose code the fold calls to decide where a card ends. `groomer` holds the
#: Cancel refusals, `proposal_id`, `assert_disjoint`, `proof_line`,
#: `defang_reason`, `open_children` and `_FILE_REF`; `groom_verify` holds
#: `SPARE` and `SOURCE_NAMES`, which decide the cards the window judges.
#: Split from one string, not written as a tuple literal: DRE-6940's
#: `check_model_home_scope.py` reads a tuple holding `groomer.py` as a command
#: that runs it, and this one only names files — the gate reads no model home.
VERIFY_STEP_PATHS = tuple("""
    scripts/groom_verify_agent.py scripts/groom_lookups.py
    scripts/groom_routing.py scripts/groom_replay.py
    briefs/groom-verify.md .github/workflows/groomer.yml
    scripts/groomer.py scripts/groom_verify.py
""".split())

#: Every other `scripts/groom*.py` module a listed script imports, and why a
#: replay does not exercise it. A replay runs `groom_replay base` in place of
#: `groomer.py propose`, then the verify legs, then renders the page.
#: `unlisted_imports` names any import in neither list.
NOT_REPLAYED = {
    "scripts/groom_context.py": (
        "the verify agent reads only `SECTIONS`, the names in a count-failed "
        "message, and `groomer` only to name an empty pack on the page; "
        "`groom_verify` calls its GitHub readers from `check`, which "
        "`propose` runs and a replay skips"),
    "scripts/groom_judgement.py": (
        "the ranked read, which a replay turns off and never calls, since it "
        "skips `propose`; `groomer` reads its reason labels only to word the "
        "page"),
    "scripts/groom_memory.py": (
        "read by `propose` (`read_memory`), which a replay skips; `groomer` "
        "reads its words only for the page"),
    "scripts/groom_priority.py": (
        "read by `propose`, which a replay skips; `groomer` reads its date "
        "parser only for the page's stale-priority lines"),
    "scripts/groom_readiness.py": (
        "read by `propose`, which a replay skips"),
    "scripts/groom_sandbox.py": (
        "read by `propose --sandbox`, which a replay skips, and by `drain`, "
        "which a replay refuses; `targets` reads only the proposal's own "
        "`sandbox` flag, never this module (DRE-8782)"),
}

#: The import walk's family: shared plumbing outside it (`linear_ops`,
#: `sanitize_untrusted`, …) is not walked, or most pull requests here would
#: replay the set.
FAMILY = "groom"

(PASS, FAIL, NOT_JUDGED) = ("pass", "fail", "not judged")
REGRESSED = "REGRESSED"
UNCHECKED = "UNCHECKED"
NOW_PASSES = "now passes"
NOT_STEADY = "not steady: {n} of {need} passes in a row"
FAILED_CLOSED = "failed closed"
#: The verdicts that are no answer about the card: nothing judged it.
NO_ANSWER = (groom_verify_agent.EXCLUDED, groom_verify_agent.UNVERIFIED)
SEARCHES = ("door", "linear")
NO_SEARCH = "none"
NO_PATH = "no verify-step path changed"
#: An unchecked case whose reason holds both was left unchecked by a lookup
#: leg GitHub throttled (DRE-8859): `fold`'s `lookup failed: <repo> did not
#: answer — rate limited: …`.
RATE_LIMITED_SAID = groom_lookups.RATE_LIMITED.format(message="")
DID_NOT_ANSWER = " did not answer"
SOME_REPO = "the card's repo"
RATE_LIMITED_LINE = ("rate-limited: could not read {repo} for {case} ({card}), "
                     "not a finding about this change — re-run all jobs: "
                     "re-running only the failed job re-reads the same lookup")


class GateError(Exception):
    """An input the gate cannot act on — said, and exit 2."""


# --------------------------------------------------------------------------- #
# the import walk                                                              #
# --------------------------------------------------------------------------- #

def groom_imports(path: Path) -> set[str]:
    """`scripts/<name>.py` for every `groom*` module the file imports,
    anywhere in it."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    return {f"scripts/{name}.py" for name in names if name.startswith(FAMILY)}


def unlisted_imports(root: Path = ROOT) -> list[str]:
    """Every `groom*` module a listed `.py` file under `root` imports that is
    in neither `VERIFY_STEP_PATHS` nor `NOT_REPLAYED`, sorted."""
    found: set[str] = set()
    for path in VERIFY_STEP_PATHS:
        if path.endswith(".py") and (Path(root) / path).is_file():
            found |= groom_imports(Path(root) / path)
    return sorted(found - set(VERIFY_STEP_PATHS) - set(NOT_REPLAYED))


# --------------------------------------------------------------------------- #
# reach                                                                        #
# --------------------------------------------------------------------------- #

def changed_paths(base: str, head: str) -> list[str]:
    """The paths `git diff --name-only --no-renames <base>...<head>` names,
    in the current directory's repository, or GateError with why they could
    not be read. `--no-renames` names a rename's old path as a deletion,
    where rename detection would name only the new one."""
    argv = ["git", "diff", "--name-only", "--no-renames", f"{base}...{head}"]
    try:
        done = subprocess.run(argv, capture_output=True, text=True,  # nosec B603
                              timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        raise GateError(f"`git diff {base}...{head}` could not run: {e}")
    if done.returncode != 0:
        said = (done.stderr or "").strip().splitlines()
        raise GateError(f"`git diff {base}...{head}` exited {done.returncode}"
                        + (f": {said[0]}" if said else ""))
    return [p for p in done.stdout.splitlines() if p.strip()]


def gate_cases(path: Path) -> int:
    """The number of distinct cards the gate set replays."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise GateError(f"the gate set {path} could not be read: {e}")
    if not groom_replay._is_proposal(doc):
        raise GateError(f"the gate set {path} is not a proposal")
    return len({row.get("identifier") for row in groom_replay._rows(doc)
                if row.get("identifier")})


def reach(base: str, head: str, gate_set: Path) -> tuple[bool, int, str]:
    """`(reached, cases, the line)`. An unreadable gate set or diff is true,
    and says why."""
    unread = []
    try:
        cases = gate_cases(gate_set)
    except GateError as e:
        cases = 0
        unread.append(str(e))
    try:
        changed = changed_paths(base, head)
    except GateError as e:
        changed = []
        unread.append(str(e))
    matched = [p for p in changed if p in VERIFY_STEP_PATHS]
    if unread:
        reached, why = True, f"failed open: {'; '.join(unread)}"
    else:
        reached, why = bool(matched), ", ".join(matched) or NO_PATH
    word = "true" if reached else "false"
    return reached, cases, f"{TAG} reach {word} cards={cases} — {why}"


def _github_output(pairs: dict) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if not target:
        return
    with open(target, "a", encoding="utf-8") as fh:
        for key, value in pairs.items():
            fh.write(f"{key}={value}\n")


# --------------------------------------------------------------------------- #
# judge                                                                        #
# --------------------------------------------------------------------------- #

def _on_proposal(proposal: dict, card: str) -> bool:
    return any(row.get("identifier") == card
               for row in groom_replay._rows(proposal))


def judged(proposal: dict, card: str) -> bool:
    """The card's row carries a verify record whose verdict is an answer —
    neither `excluded` nor `unverified`."""
    mark = groom_replay._records(proposal).get(card)
    return mark is not None and mark.get("verdict") not in NO_ANSWER


def why_not_judged(proposal: dict, card: str, head: str | None) -> str:
    """Why the replay did not judge the card, in a few words: the record's
    verdict and its reason when it carries one."""
    if not _on_proposal(proposal, card):
        return "not on the replayed proposal"
    mark = groom_replay._records(proposal).get(card)
    if mark is None:
        return "no verify record"
    verdict = groom_replay._one_line(mark.get("verdict")) or groom_verify_agent.UNVERIFIED
    if verdict in NO_ANSWER:
        reason = groom_replay._one_line(mark.get("reason"))
        return f"{verdict} ({reason})" if reason else verdict
    return f"{verdict}, ended {head or NO_SEARCH}"


def searches(rows) -> dict[str, str]:
    """`{card: door|linear}` off a `verify-targets.json`'s rows."""
    out = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("card"), str):
            continue
        work = row.get("matched_work")
        source = work.get("source") if isinstance(work, dict) else None
        if source in SEARCHES:
            out.setdefault(row["card"], source)
    return out


def rate_limited(why: str | None) -> bool:
    """Did a throttled lookup leave the case unchecked? Its reason holds
    `groom_lookups.LOOKUP_FAILED` and `rate limited: `."""
    return bool(why) and (groom_lookups.LOOKUP_FAILED in why
                          and RATE_LIMITED_SAID in why)


def limited_repo(why: str) -> str:
    """The repo a rate-limited reason names — between `lookup failed: ` and
    ` did not answer` — or `the card's repo` when it names none."""
    after = why.split(groom_lookups.LOOKUP_FAILED, 1)[-1]
    repo, sep, _ = after.partition(DID_NOT_ANSWER)
    return repo.strip() if sep and repo.strip() else SOME_REPO


def _main_word(passes) -> str:
    return {True: PASS, False: FAIL}.get(passes, NO_SEARCH)


def judge_case(case: dict, proposal: dict, search: dict[str, str]) -> dict:
    """One case, judged on the change."""
    card = case["card"]
    head = groom_replay.ended(proposal, card) if _on_proposal(proposal, card) else None
    passes = groom_replay_cases.passes(case, head, judged=judged(proposal, card))
    result = {True: PASS, False: FAIL}.get(passes, NOT_JUDGED)
    on_main = (case.get("main") or {}).get("passes")
    steady = groom_replay_cases.steady(case)
    return {"case": case["case"], "card": card, "expect": case["expect"],
            "main": _main_word(on_main), "head": head,
            "search": search.get(card, NO_SEARCH), "result": result,
            "passes": passes,
            "passes_in_a_row": groom_replay_cases.passes_in_a_row(case.get("main")),
            "steady": steady,
            "regressed": steady and passes is False,
            "unchecked": steady and passes is None,
            "why": why_not_judged(proposal, card, head) if passes is None else None,
            "now_passes": on_main is not True and passes is True}


def case_line(judged_case: dict) -> str:
    j = judged_case
    tail = (f" — {REGRESSED}" if j["regressed"]
            else f" — {UNCHECKED}: {j['why']}" if j["unchecked"]
            else f" — {NOW_PASSES}" if j["now_passes"]
            else " — " + NOT_STEADY.format(n=j["passes_in_a_row"],
                                           need=groom_replay_cases.GATE_MIN_PASSES)
            if j["main"] == PASS and not j["steady"] else "")
    return (f"{TAG} {j['case']} expect={j['expect']} main={j['main']} "
            f"head={j['head'] or NO_SEARCH} search={j['search']} "
            f"{j['result']}{tail}")


def judge(cases: list[dict], proposal: dict,
          search: dict[str, str] | None = None) -> tuple[list[str], dict]:
    """`(lines, the --out document)` — the case lines and the count line;
    `failed_closed` reads the document for the rest."""
    done = [judge_case(case, proposal, search or {}) for case in cases]
    count = {word: sum(1 for j in done if j["result"] == word)
             for word in (PASS, FAIL, NOT_JUDGED)}
    regressed = [j["case"] for j in done if j["regressed"]]
    lines = [case_line(j) for j in done]
    lines.append(f"{TAG} {len(done)} cases — {count[PASS]} pass, "
                 f"{count[FAIL]} fail, {count[NOT_JUDGED]} not judged, "
                 f"{len(regressed)} regressed")
    doc = {"cases": [{k: v for k, v in j.items() if k != "passes"} for j in done],
           "regressed": regressed,
           "now_passes": [j["case"] for j in done if j["now_passes"]],
           "not_judged": [j["case"] for j in done if j["result"] == NOT_JUDGED],
           "unchecked": [j["case"] for j in done if j["unchecked"]],
           "rate_limited": [j["case"] for j in done
                            if j["unchecked"] and rate_limited(j["why"])],
           "checked": count[PASS] + count[FAIL]}
    return lines, doc


def failed_closed(doc: dict) -> list[str]:
    """The `failed closed` lines for a `judge` document: first one for each
    unchecked case a rate-limited lookup left so, naming it infrastructure
    (DRE-8859); then one naming every case steady on `main` that was not
    checked, with why, and one when no case was checked at all. Empty when
    the run checked what it had to."""
    limited = set(doc.get("rate_limited") or [])
    lines = [f"{TAG} {FAILED_CLOSED} — " + RATE_LIMITED_LINE.format(
                 repo=limited_repo(c["why"]), case=c["case"], card=c["card"])
             for c in doc["cases"] if c["case"] in limited]
    unchecked = [c for c in doc["cases"] if c["unchecked"]]
    if unchecked:
        n = len(unchecked)
        said = ", ".join(f"{c['case']} ({c['card']}, {c['why']})" for c in unchecked)
        lines.append(f"{TAG} {FAILED_CLOSED} — {n} "
                     + ("case is steady on main and was" if n == 1
                        else "cases are steady on main and were")
                     + f" not checked: {said}")
    if not doc["checked"]:
        lines.append(no_case_checked(len(doc["cases"])))
    return lines


def no_case_checked(n: int) -> str:
    """The `failed closed` line for a run that judged none of its `n` cases."""
    return (f"{TAG} {FAILED_CLOSED} — no case was checked: the replay "
            f"judged none of the {n} case{'' if n == 1 else 's'}")


# --------------------------------------------------------------------------- #
# record-main                                                                  #
# --------------------------------------------------------------------------- #

def _week(at) -> str | None:
    """The `groom_scorecard` week an instant falls in, by the Saturday it
    ends on, or None when `at` does not read as a time."""
    try:
        return groom_scorecard.default_week_ending(datetime.fromisoformat(at))
    except (TypeError, ValueError):
        return None


def same_reading(earlier_at, at) -> bool:
    """Does a replay at `at` re-read a week the block written at
    `earlier_at` already counted — the same `groom_scorecard` week, or an
    earlier one? False when either does not read as a time."""
    before, now = _week(earlier_at), _week(at)
    return before is not None and now is not None and now <= before


def in_a_row(earlier: int, passes: bool | None, *, same_reading: bool = False) -> int:
    """The passes in a row after one replay of `main`: one more on a pass,
    0 on a fail, `earlier` when the replay did not judge the case — and
    `earlier` on a pass that re-reads a week already counted (DRE-9503)."""
    if passes is True and same_reading:
        return earlier
    return {True: earlier + 1, False: 0}.get(passes, earlier)


def refuses_to_record(cases: list[dict], doc: dict) -> bool:
    """Would recording this replay of `main` throw away an answer? True when
    it judged no case and at least one case passes on `main` (DRE-9690)."""
    return not doc["checked"] and any(
        (case.get("main") or {}).get("passes") is True for case in cases)


def record_main(cases: list[dict], proposal: dict, at: str) -> tuple[list[str], list[str]]:
    """`(lines, refused)`. Rewrite each case's `main` block, in place, from a
    replay of `main`, and return the same lines `judge` prints — judged
    against the block it replaces. When `refuses_to_record`, nothing is
    rewritten and `refused` holds the `no case was checked` line."""
    lines, doc = judge(cases, proposal)
    if refuses_to_record(cases, doc):
        return lines, [no_case_checked(len(doc["cases"]))]
    for case, judged_case in zip(cases, doc["cases"]):
        passes = {PASS: True, FAIL: False}.get(judged_case["result"])
        again = same_reading((case.get("main") or {}).get("at"), at)
        case["main"] = {"ended": judged_case["head"], "at": at, "passes": passes,
                        "passes_in_a_row": in_a_row(judged_case["passes_in_a_row"],
                                                    passes, same_reading=again)}
    return lines, []


# --------------------------------------------------------------------------- #
# the command line                                                             #
# --------------------------------------------------------------------------- #

def _load_json(path: str, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise GateError(f"{what} {path} could not be read: {e}")


def _proposal(path: str) -> dict:
    doc = _load_json(path, "the proposal")
    if not groom_replay._is_proposal(doc):
        raise GateError(f"the proposal {path} is not a proposal")
    return doc


def _cases(path: str) -> dict:
    try:
        return groom_replay_cases._load_cases(Path(path))
    except groom_replay_cases.CasesError as e:
        raise GateError(str(e))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cases = str(ROOT / groom_replay_cases.CASES_PATH)
    p = sub.add_parser("reach", help="does the change touch the verify step")
    p.add_argument("--base", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--gate-set", default=str(ROOT / groom_replay_cases.GATE_SET_PATH))
    p = sub.add_parser("judge", help="did a case steady on main fail")
    p.add_argument("--proposal", required=True)
    p.add_argument("--targets")
    p.add_argument("--cases", default=cases)
    p.add_argument("--out")
    p = sub.add_parser("record-main", help="write each case's main block")
    p.add_argument("--proposal", required=True)
    p.add_argument("--at", required=True)
    p.add_argument("--cases", default=cases)
    return parser


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "reach":
            reached, cases, said = reach(args.base, args.head, Path(args.gate_set))
            print(said)
            _github_output({"reached": "true" if reached else "false",
                            "cases": cases})
            return 0
        proposal = _proposal(args.proposal)
        doc = _cases(args.cases)
        if args.command == "record-main":
            lines, refused = record_main(doc["cases"], proposal, args.at)
            print("\n".join(lines + refused))
            if refused:
                return 1
            groom_replay_cases._write(Path(args.cases), doc)
            _github_output({"count": lines[-1]})
            return 0
        search = {}
        if args.targets:
            # Reported, never a verdict: an unreadable file is every case
            # `search=none`, and the run is judged all the same.
            try:
                search = searches(_load_json(args.targets, "the targets file"))
            except GateError as e:
                print(f"{TAG} {e} — every case is search={NO_SEARCH}",
                      file=sys.stderr)
        lines, out = judge(doc["cases"], proposal, search)
        closed = failed_closed(out)
        print("\n".join(lines + closed))
        if args.out:
            try:
                with open(args.out, "w", encoding="utf-8") as fh:
                    json.dump(out, fh, indent=2)
                    fh.write("\n")
            except OSError as e:
                raise GateError(f"{args.out} could not be written: {e}")
        return 1 if out["regressed"] or closed else 0
    except GateError as e:
        print(f"{TAG} {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":                                  # pragma: no cover
    sys.exit(main())
