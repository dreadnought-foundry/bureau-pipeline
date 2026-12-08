#!/usr/bin/env python3
"""A proof's setup on the sandbox, staged by a separate write identity (DRE-9733).

A proof run observes, holding only the read-only identity
`config/proof-reach.json` declares: a run that could write could make its own
rows pass (`briefs/proof.md`). So a proof whose setup needs a write has that
write made before the run starts, by a different identity, in a step no model
runs — and this script is that step.

## The block

A PROOF card may carry one fenced block with the info-string `proof-stage`,
holding one JSON object: `{"stage": [<op>, …], "cleanup": [<op>, …]}`. Each op
is `{"op": <a bot-pr op of config/operator-do.json>, …its fields}`, the shape
`operator_do_ops` reads in a plan's `ops`. The planner writes it with the
plan; nothing at run time writes or edits it.

    block(card_text) -> dict | None
    check_card(card_text, repo_map, card_repo, main_sha, *, card=None) -> list[str]
    gate(...) -> (go, held)        the read pool's slot and the App's grant, before the mint
    apply(...) -> hand-off         reads main with the staging token, then runs `stage`
    cleanup(...) -> hand-off       runs `cleanup` after the proof agent

## The check

The `stage` list and the `cleanup` list are each wrapped as their own plan,
`{"card", "kind": "bot-pr", "step": "proof-stage <phase> for <card>",
"reason": REASON, "ops": <the list>}`, and handed to
`operator_do_ops.check(plan, card_text, repo_map, card_repo, row=True)` — the
row call, which reads the plan's `kind` as declared. Its refusals hold: every
name an op writes to is quoted in the card's prose, outside fenced code. Four
rules of this script's own come on top, each naming the op: a kind other than
`bot-pr`, a `repo` other than `SANDBOX`, a `branch` opening `agent/` (that
prefix ties a branch to a card), and a block that is not one JSON object with
the two lists. Each refusal opens with its list, `stage: ` or `cleanup: `, or
with `proof-stage: ` for the block itself.

The check makes no network read and needs no token: a `sha` field a block
writes `main` is checked as `PLAN_TIME_SHA`. Only `apply` (and `cleanup`, for
a list that names `main`) reads the sandbox's `main` head — with the staging
token it was handed in `GH_TOKEN`, never another — puts the sha in place and
checks the resolved lists again before the first op.

## The run

Each op's argv is `operator_do_ops.render`'s, run with no shell by
`run_command`, in an environment holding the staging token and nothing else.
The first op GitHub refuses stops the list, and nothing after it runs. One
line per op:

    proof-stage: <phase> <n>/<total> <op> — <ran|refused|skipped> — <command_line> — identity <slug> on <SANDBOX>

## The hand-off

`$RUNNER_TEMP/proof-stage.json`, which the proof agent reads and copies into
its record: `{"staged", "why", "identity", "read_identity", "repo", "ops":
[{"phase", "op", "command", "outcome"}]}`. `apply` lists the stage ops only:
the cleanup step runs whenever the stage step did, whatever it wrote — a
branch-create refused because an earlier run left the branch behind is then
cleared — and appends the cleanup ops itself. A hold before the stage step
(`check`, `gate`) lists both, the cleanup ops `skipped`, since the cleanup
step will not run.

Exit codes: `check` 0 passes, 1 refused, 3 no block; `gate` 0 go, 1 held
back; `apply` and `cleanup` 0 every op ran, 1 not; 2 a file that cannot be read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import operator_do_ops  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPO_MAP_PATH = ROOT / "config" / "repo-map.json"

#: The one repository a proof-stage op writes on.
SANDBOX = "dreadnought-foundry/agent-bureau-demo"
#: The one kind a proof-stage block holds.
KIND = "bot-pr"
PHASES = ("stage", "cleanup")
STAGE_ONLY = ("stage",)
#: What `main` is checked as wherever it is checked before it is read: the
#: plan check, the fixture test and the top of the stage step. Forty zeros,
#: so a commit sha nothing could ever point a branch at.
PLAN_TIME_SHA = "0000000000000000000000000000000000000000"
#: The card a check wraps its plans under when it is not told the card's
#: identifier. It changes no refusal: `operator_do_ops.check` reads `card` only
#: for the `agent/<card>-` branch allowance, and this script refuses that
#: prefix before it.
UNNAMED_CARD = "DRE-0"
REASON = ("a proof's setup on the sandbox repository dreadnought-foundry/agent-bureau-demo, "
          "staged before the proof run observes it")
#: The read pool's slots that are not the staging App's.
READ_SLOTS = ("2", "3", "4")
SLOT_ONE = ("the read pool picked slot 1, the staging App, so the two identities would "
            "be one App")
UNREAD_MAIN = "could not read the sandbox's main head with the staging identity"
READ_MAIN = ["gh", "api", f"repos/{SANDBOX}/git/ref/heads/main", "--jq", ".object.sha"]
COMMAND_SECONDS = 300
INFO_STRING = "proof-stage"
SHAPE = "the block is not one JSON object with the two lists stage and cleanup"

EXIT_OK, EXIT_REFUSED, EXIT_UNREADABLE, EXIT_NO_BLOCK = 0, 1, 2, 3

_FENCE = re.compile(r"(`{3,}|~{3,})\s*(.*)$")
_SHA = re.compile(r"[0-9a-f]{40}")
_OP_REFUSAL = re.compile(r"(stage|cleanup): op (\d+) ")


# --- the block --------------------------------------------------------------


def block(card_text: str | None) -> dict | None:
    """The parsed `proof-stage` block, or None when the card carries none.
    A block that is not one JSON object, or a second block, is a
    `ValueError` whose text is the refusal `check_card` gives."""
    found, fence, body = [], None, None
    for line in (card_text or "").splitlines():
        stripped = line.strip()
        if fence is None:
            opened = _FENCE.match(stripped)
            if opened:
                fence = opened.group(1)
                body = [] if opened.group(2).strip() == INFO_STRING else None
            continue
        if stripped.startswith(fence) and not stripped.strip(fence[0]):
            if body is not None:
                found.append("\n".join(body))
            fence, body = None, None
        elif body is not None:
            body.append(line)
    if fence is not None and body is not None:
        found.append("\n".join(body))  # an unclosed fence runs to the end
    if not found:
        return None
    if len(found) > 1:
        raise ValueError(f"proof-stage: the card carries more than one {INFO_STRING} block")
    try:
        parsed = json.loads(found[0])
    except json.JSONDecodeError as exc:
        raise ValueError(f"proof-stage: {SHAPE} — it is not JSON ({exc.msg})") from None
    if not isinstance(parsed, dict):
        raise ValueError(f"proof-stage: {SHAPE} — it is a {type(parsed).__name__}")
    return parsed


def _shape(found: dict) -> str | None:
    if set(found) != set(PHASES) or not all(isinstance(found[p], list) for p in PHASES):
        keys = ", ".join(sorted(found)) or "none"
        return f"proof-stage: {SHAPE} — its keys are {keys}"
    return None


# --- the check --------------------------------------------------------------


def _ops_table(doc: dict) -> dict:
    """`{op name: (kind, op row)}`, read off the loaded file."""
    return {name: (kind, row) for kind, entry in doc["kinds"].items()
            for name, row in entry["ops"].items()}


def _kind_of(op, doc: dict) -> tuple:
    name = op.get("op") if isinstance(op, dict) else None
    return _ops_table(doc).get(name, (None, None)) if isinstance(name, str) else (None, None)


def _label(op) -> str:
    """The op's name as `operator_do_ops.check` labels it."""
    name = op.get("op") if isinstance(op, dict) else None
    return name if isinstance(name, str) and re.fullmatch(r"[a-z][a-z-]*", name) else "unnamed"


def _names_main(ops: list, doc: dict) -> bool:
    return any(op.get(field) == "main"
               for op in ops if isinstance(op, dict)
               for field, ftype in ((_kind_of(op, doc)[1] or {}).get("fields") or {}).items()
               if ftype == "sha")


def _resolve(ops: list, main_sha: str, doc: dict) -> list:
    """`ops` with every `sha` field written `main` set to `main_sha`."""
    out = []
    for op in ops:
        _kind, row = _kind_of(op, doc)
        if row is None:
            out.append(op)
            continue
        out.append({field: (main_sha if row["fields"].get(field) == "sha" and value == "main"
                            else value) for field, value in op.items()})
    return out


def _plan(phase: str, ops: list, card: str | None) -> dict:
    card = card or UNNAMED_CARD
    return {"card": card, "kind": KIND, "step": f"proof-stage {phase} for {card}",
            "reason": REASON, "ops": ops}


def _own_refusals(ops: list, doc: dict) -> list:
    """This script's rules, on top of `operator_do_ops.check`'s."""
    why = []
    for n, op in enumerate(ops, start=1):
        if not isinstance(op, dict):
            continue  # operator_do_ops.check names it
        head = f"op {n} {_label(op)}"
        kind, _row = _kind_of(op, doc)
        if kind is not None and kind != KIND:
            why.append(f"{head}: a {kind} op — a proof-stage block holds {KIND} ops only")
        if "repo" not in op:
            why.append(f"{head}: names no repo — a proof-stage op writes on the sandbox "
                       f"repository {SANDBOX} only")
        elif op["repo"] != SANDBOX:
            why.append(f"{head}: repo `{op['repo']}` is not {SANDBOX} — a proof-stage op "
                       "writes on the sandbox repository only")
        branch = op.get("branch")
        if isinstance(branch, str) and branch.startswith("agent/"):
            why.append(f"{head}: branch `{branch}` opens agent/ — that prefix ties a branch "
                       "to a card, and a proof-stage branch is the sandbox's own")
    return why


def check_card(card_text: str | None, repo_map: dict, card_repo: str | None, main_sha: str,
               *, card: str | None = None) -> list:
    """One refusal sentence per refused op or malformed block, naming the op;
    empty when both lists pass or the card carries no block. `card_text` is
    the PROOF card's title and description as one text, `card_repo` the slug
    of its `repo:` label, `main_sha` what a `main` the block writes is
    checked as. No network read: nothing here runs a command."""
    try:
        found = block(card_text)
    except ValueError as exc:
        return [str(exc)]
    if found is None:
        return []
    shape = _shape(found)
    if shape:
        return [shape]
    doc = operator_do_ops.load()
    refusals = []
    for phase in PHASES:
        ops = _resolve(found[phase], main_sha, doc)
        refusals += [f"{phase}: {why}" for why in _own_refusals(ops, doc)]
        _ok, why = operator_do_ops.check(_plan(phase, ops, card), card_text, repo_map,
                                         card_repo, row=True)
        refusals += [f"{phase}: {w}" for w in why]
    return refusals


# --- the hand-off and the log lines -----------------------------------------


def _command(op, doc: dict) -> str:
    try:
        return operator_do_ops.command_line(op, doc)
    except (ValueError, KeyError, TypeError) as exc:
        return f"(no command: {exc})"


def _entry(phase: str, op, outcome: str, doc: dict) -> dict:
    return {"phase": phase, "op": _label(op), "command": _command(op, doc), "outcome": outcome}


def _say(entries: list, identity: str, counts: dict) -> None:
    seen = {}
    for e in entries:
        seen[e["phase"]] = seen.get(e["phase"], 0) + 1
        print(f"proof-stage: {e['phase']} {seen[e['phase']]}/{counts[e['phase']]} {e['op']} — "
              f"{e['outcome']} — {e['command']} — identity {identity or '<none>'} on {SANDBOX}")


def _handoff(staged: bool, why: str, identity: str, read_identity: str, ops: list) -> dict:
    return {"staged": staged, "why": why, "identity": identity or "",
            "read_identity": read_identity or "", "repo": SANDBOX, "ops": ops}


def _write(path: str | None, handoff: dict) -> None:
    if path:
        Path(path).write_text(json.dumps(handoff, indent=1) + "\n", encoding="utf-8")


def _refused_ops(refusals: list) -> set:
    return {(m.group(1), int(m.group(2))) for r in refusals if (m := _OP_REFUSAL.match(r))}


def _entries(found: dict | None, phases, refused: set, doc: dict, lists=None) -> list:
    """Every op of `phases`, `refused` where a refusal names it and `skipped`
    otherwise. `lists` overrides the block's own lists (the resolved ones)."""
    if not found or _shape(found):
        return []
    lists = lists or found
    return [_entry(phase, op, "refused" if (phase, n) in refused else "skipped", doc)
            for phase in phases for n, op in enumerate(lists[phase], start=1)]


def _hold(found, why: str, refusals: list, identity: str, read_identity: str,
          out: str | None, doc: dict, lists=None, phases=PHASES) -> dict:
    """Nothing staged: every op of `phases` listed, the refused ones named,
    and said."""
    entries = _entries(found, phases, _refused_ops(refusals), doc, lists)
    handoff = _handoff(False, why, identity, read_identity, entries)
    _say(entries, identity, {p: len(found[p]) for p in PHASES} if entries else {})
    print(f"proof-stage: staged nothing — {why}")
    _write(out, handoff)
    return handoff


# --- the commands -----------------------------------------------------------


def command_env(token: str) -> dict:
    """The one environment every command gets: the staging token as
    `GH_TOKEN`, and nothing else the run holds."""
    return {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.environ.get("HOME", ""),
            "GH_TOKEN": token, "GH_PROMPT_DISABLED": "1"}


def run_command(argv: list, env: dict) -> tuple:
    """`(exit code, stdout, stderr)` for one argv, run with no shell."""
    try:
        done = subprocess.run(argv, env=env, capture_output=True, text=True,
                              timeout=COMMAND_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", f"did not finish in {COMMAND_SECONDS} seconds"
    except OSError as exc:
        return 127, "", str(exc)
    return done.returncode, done.stdout, done.stderr


def _read_main(token: str, runner) -> str | None:
    """The sandbox's `main` head as the staging identity reads it, or None."""
    if not token:
        return None
    code, stdout, _stderr = runner(list(READ_MAIN), command_env(token))
    sha = (stdout or "").strip()
    return sha if code == 0 and _SHA.fullmatch(sha) else None


def _run_list(phase: str, ops: list, token: str, runner, doc: dict) -> tuple:
    """`(entries, why)`: each op run in order, stopping at the first GitHub
    refuses; `why` is empty when every op ran."""
    entries, why = [], ""
    env = command_env(token)
    for n, op in enumerate(ops, start=1):
        if why:
            entries.append(_entry(phase, op, "skipped", doc))
            continue
        code, _stdout, stderr = runner(operator_do_ops.render(op, doc), env)
        if code == 0:
            entries.append(_entry(phase, op, "ran", doc))
            continue
        said = " ".join((stderr or "").split())[-300:] or "no output"
        why = f"{phase}: op {n} {_label(op)} was refused by GitHub (exit {code}): {said}"
        entries.append(_entry(phase, op, "refused", doc))
    return entries, why


# --- gate, apply, cleanup ---------------------------------------------------


def _slot_ok(read_slot) -> bool:
    return str(read_slot if read_slot is not None else "").strip() in READ_SLOTS


def _short(held, found: dict, card, doc: dict) -> str:
    """Why the staging App's grant falls short of the stage list, or empty."""
    stage = _plan("stage", _resolve(found["stage"], PLAN_TIME_SHA, doc), card)
    short = operator_do_ops.unmet(operator_do_ops.needs(stage, doc), held)
    return f"the staging App's grant on {SANDBOX} falls short: {'; '.join(short)}" if short else ""


def _grants(repos) -> dict:
    import operator_do  # the App's installation read; heavy, so only here
    return operator_do.grants(repos)


def gate(card_text: str, repo_map: dict, card_repo: str | None, *, read_slot, identity: str,
         read_identity: str, card: str | None = None, out: str | None = None,
         grants_reader=None) -> tuple:
    """`(go, held)`, before anything is minted: held back when the read pool
    picked any slot but 2, 3 or 4 (the grant is then not read), or when the
    staging App's grant on the sandbox, read with `operator_do.grants`, falls
    short of the stage list's needs. A hold writes the hand-off."""
    doc = operator_do_ops.load()
    found = block(card_text)
    if not found or _shape(found):
        return False, {}
    if not _slot_ok(read_slot):
        _hold(found, SLOT_ONE, [], identity, read_identity, out, doc)
        return False, {}
    held = (grants_reader or _grants)([SANDBOX])
    mine = held.get(SANDBOX) if isinstance(held, dict) else None
    said = (mine if isinstance(mine, str) else
            " ".join(f"{k}={v}" for k, v in (mine or {}).items()) or "nothing")
    print(f"proof-stage: grant {SANDBOX} — {said}")
    short = _short(held, found, card, doc)
    if short:
        _hold(found, short, [], identity, read_identity, out, doc)
        return False, held
    return True, held


def apply(card_text: str, repo_map: dict, card_repo: str | None, *, token: str, read_slot,
          held, identity: str, read_identity: str, card: str | None = None,
          out: str | None = None, runner=None) -> dict:
    """Stage the block's `stage` list and return the hand-off, written to
    `out`. In order: the plan-time check, the read pool's slot, the grant,
    the one read of the sandbox's `main` with `token`, the check over the
    resolved lists, then each op — and the first refusal stops it. Only the
    stage ops are listed: the cleanup step, which runs whenever this one did,
    appends its own."""
    runner = runner or run_command
    doc = operator_do_ops.load()
    try:
        found = block(card_text)
    except ValueError as exc:
        return _hold(None, str(exc), [], identity, read_identity, out, doc,
                     phases=STAGE_ONLY)
    if found is None:
        return _hold(None, "the card carries no proof-stage block", [], identity,
                     read_identity, out, doc, phases=STAGE_ONLY)
    refusals = check_card(card_text, repo_map, card_repo, PLAN_TIME_SHA, card=card)
    if refusals:
        return _hold(found, "; ".join(refusals), refusals, identity, read_identity, out, doc,
                     phases=STAGE_ONLY)
    if not _slot_ok(read_slot):
        return _hold(found, SLOT_ONE, [], identity, read_identity, out, doc,
                     phases=STAGE_ONLY)
    short = _short(held, found, card, doc)
    if short:
        return _hold(found, short, [], identity, read_identity, out, doc,
                     phases=STAGE_ONLY)
    sha = _read_main(token, runner)
    if sha is None:
        return _hold(found, UNREAD_MAIN, [], identity, read_identity, out, doc,
                     phases=STAGE_ONLY)
    resolved = {p: _resolve(found[p], sha, doc) for p in PHASES}
    refusals = check_card(card_text, repo_map, card_repo, sha, card=card)
    if refusals:
        return _hold(found, "; ".join(refusals), refusals, identity, read_identity, out, doc,
                     lists=resolved, phases=STAGE_ONLY)
    entries, why = _run_list("stage", resolved["stage"], token, runner, doc)
    _say(entries, identity, {p: len(found[p]) for p in PHASES})
    if why:
        print(f"proof-stage: staged nothing whole — {why}")
    handoff = _handoff(not why, why, identity, read_identity, entries)
    _write(out, handoff)
    return handoff


def cleanup(card_text: str, repo_map: dict, card_repo: str | None, *, token: str,
            identity: str, read_identity: str, card: str | None = None,
            out: str | None = None, runner=None) -> dict:
    """Run the block's `cleanup` list with `token` and append it to the
    hand-off at `out`. `main` is read only when the list names it."""
    runner = runner or run_command
    doc = operator_do_ops.load()
    handoff = None
    if out and Path(out).exists():
        try:
            handoff = json.loads(Path(out).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            handoff = None
    if not isinstance(handoff, dict):
        handoff = _handoff(False, "", identity, read_identity, [])
    handoff.setdefault("ops", [])
    try:
        found = block(card_text)
    except ValueError:
        found = None
    entries, why = [], ""
    if not found or _shape(found):
        why = "the card carries no well-formed proof-stage block"
    else:
        sha = PLAN_TIME_SHA
        if _names_main(found["cleanup"], doc):
            sha = _read_main(token, runner)
        if sha is None:
            why = UNREAD_MAIN
            entries = _entries(found, ("cleanup",), set(), doc)
        else:
            refusals = check_card(card_text, repo_map, card_repo, sha, card=card)
            ops = _resolve(found["cleanup"], sha, doc)
            if refusals:
                why = "; ".join(refusals)
                entries = _entries(found, ("cleanup",), _refused_ops(refusals), doc,
                                   {"cleanup": ops})
            else:
                entries, why = _run_list("cleanup", ops, token, runner, doc)
        _say(entries, identity, {"cleanup": len(found["cleanup"])})
    if why:
        print(f"proof-stage: the cleanup did not finish — {why}")
    handoff["ops"] = list(handoff["ops"]) + entries
    _write(out, handoff)
    return handoff


# --- the CLI ----------------------------------------------------------------


def _card_repo(args, repo_map: dict) -> str | None:
    if args.card_repo:
        return args.card_repo
    if args.repo:
        return next((slug for slug, full in repo_map.items() if full == args.repo), None)
    return None


def _cmd_check(args, text: str, repo_map: dict, card_repo) -> int:
    try:
        found = block(text)
    except ValueError:
        found = {}
    if found is None:
        print("proof-stage: the card carries no proof-stage block — nothing to stage")
        return EXIT_NO_BLOCK
    refusals = check_card(text, repo_map, card_repo, PLAN_TIME_SHA, card=args.card)
    if not refusals:
        print("proof-stage: check passes — the stage and cleanup lists, main checked as "
              "PLAN_TIME_SHA")
        return EXIT_OK
    for refusal in refusals:
        print(f"proof-stage: refused — {refusal}")
    if args.out:
        _hold(found or None, "; ".join(refusals), refusals, args.identity, args.read_identity,
              args.out, operator_do_ops.load())
    return EXIT_REFUSED


def _read_grants(path: str | None) -> dict:
    try:
        held = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    except (OSError, json.JSONDecodeError):
        return {}
    return held if isinstance(held, dict) else {}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "gate", "apply", "cleanup"):
        p = sub.add_parser(name)
        p.add_argument("--card-file", required=True,
                       help="the PROOF card's title on the first line, its description below")
        p.add_argument("--card", help="the PROOF card's DRE-<n>")
        p.add_argument("--card-repo", help="the slug of the card's repo: label")
        p.add_argument("--repo", help="the card's owner/name, read back to its slug")
        p.add_argument("--identity", default="", help="the staging App's slug")
        p.add_argument("--read-identity", default="", help="the read identity's App slug")
        p.add_argument("--out", help="the hand-off file, $RUNNER_TEMP/proof-stage.json")
        if name in ("gate", "apply"):
            p.add_argument("--read-slot", default="", help="steps.readpool.outputs.n")
        if name == "gate":
            p.add_argument("--grants-out", help="where the grant read is kept for apply")
        if name == "apply":
            p.add_argument("--grants", help="the grant gate read")
        if name == "apply":
            p.add_argument("--github-output", help="where staged= and wrote= are appended")
    args = parser.parse_args(argv)
    try:
        text = Path(args.card_file).read_text(encoding="utf-8")
        repo_map = json.loads(REPO_MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"proof-stage: could not read the card or the repo map — {exc}", file=sys.stderr)
        return EXIT_UNREADABLE
    card_repo = _card_repo(args, repo_map)
    if args.command == "check":
        return _cmd_check(args, text, repo_map, card_repo)
    if args.command == "gate":
        go, held = gate(text, repo_map, card_repo, read_slot=args.read_slot,
                        identity=args.identity, read_identity=args.read_identity,
                        card=args.card, out=args.out)
        if args.grants_out:
            Path(args.grants_out).write_text(json.dumps(held) + "\n", encoding="utf-8")
        return EXIT_OK if go else EXIT_REFUSED
    token = os.environ.get("GH_TOKEN", "")
    if args.command == "apply":
        handoff = apply(text, repo_map, card_repo, token=token, read_slot=args.read_slot,
                        held=_read_grants(args.grants), identity=args.identity,
                        read_identity=args.read_identity, card=args.card, out=args.out)
        wrote = any(e["phase"] == "stage" and e["outcome"] == "ran" for e in handoff["ops"])
        if args.github_output:
            with open(args.github_output, "a", encoding="utf-8") as fh:
                fh.write(f"staged={'true' if handoff['staged'] else 'false'}\n"
                         f"wrote={'true' if wrote else 'false'}\n")
        return EXIT_OK if handoff["staged"] else EXIT_REFUSED
    handoff = cleanup(text, repo_map, card_repo, token=token, identity=args.identity,
                      read_identity=args.read_identity, card=args.card, out=args.out)
    ran = [e for e in handoff["ops"] if e["phase"] == "cleanup"]
    return EXIT_OK if ran and all(e["outcome"] == "ran" for e in ran) else EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
