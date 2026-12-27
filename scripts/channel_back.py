#!/usr/bin/env python3
"""Put `stable` back to a commit it has been on, by a person's hand.

`promote_channel` only ever moves the channel forward, and `force` does not
change that. This is the other direction, in promote-channel.yml's `go-back`
job, one command per step:

    plan      reads and decides; prints what going back undoes. Writes nothing.
    hold      sets CHANNEL_HOLD, the channel's one pause, and reads it back. The
              tag moves only after this succeeds, so a crash in between leaves
              the old version, held.
    record    after the move: the decision line and the two channel records.
    hold-now  for an ordinary promotion: CHANNEL_HOLD as it stands this moment.
              A run's `vars` may date from when the run was queued, so a run
              queued before the hold must not rely on them.

No proof is run again: `plan` accepts only a commit the `pipeline-channel`
release records say `stable` has been on. A read that fails refuses.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import channel_hold as ch  # noqa: E402
import channel_record  # noqa: E402
import promote_channel as pc  # noqa: E402
from dead_run import pacific  # noqa: E402
from gh_read_retry import GhReadError, is_rate_limit_refusal, read as gh_read  # noqa: E402

HOLD = "CHANNEL_HOLD"
RECORD_PAGES = 5        # 100 moves a page, newest first
SHOWN = 20              # merged changes named in the preview
REASON_CHARS = 300
READS = 5               # of CHANNEL_HOLD, before a failure counts


class Refused(RuntimeError):
    """Why the channel does not go back. Nothing has been written."""


def say(*lines: str) -> None:
    """To the log and to the run's summary, the same words."""
    print("\n".join(lines), flush=True)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as fh:
            fh.write("\n".join(line.replace("::error::", "**Not done.** ")
                               for line in lines) + "\n\n")


def pause() -> None:
    time.sleep(float(os.environ.get("CHANNEL_BACK_WAIT", "2")))


def one_line(text: str) -> str:
    return " ".join((text or "").split())[:REASON_CHARS]


def way_out(repo: str) -> str:
    return (f"Way out, once the fix is on {pc.TRUNK}: gh variable delete {HOLD} "
            f"--repo {repo} (the next proven commit then promotes itself).")


def been_on(reader, repo: str) -> dict:
    """{sha: when it was recorded}, newest first, for every commit the release
    records say `stable` moved to or from."""
    found: dict = {}
    for page in range(1, RECORD_PAGES + 1):
        got = ch._read(reader, f"repos/{repo}/deployments?environment="
                       f"{channel_record.ENVIRONMENT}&task={channel_record.TASK}"
                       f"&per_page=100&page={page}", "the channel's release records")
        for entry in got:
            payload = entry.get("payload")
            payload = json.loads(payload) if isinstance(payload, str) else payload
            for key in ("to_sha", "from_sha"):
                if (payload or {}).get(key):
                    found.setdefault(payload[key], ch._when(entry.get("created_at")))
        if len(got) < 100:
            break
    return found


def compare(reader, repo: str, base: str, head: str) -> dict:
    return ch._read(reader, f"repos/{repo}/compare/{base}...{head}?per_page=1",
                    f"how {head[:7]} compares with {base[:7]}")


def plan(reader, repo: str, *, wanted: str, reason: str, by: list) -> tuple[str, str]:
    """(from, to), having said what it undoes. Raises Refused or Unreadable."""
    stable = ch._ref_sha(reader, repo, f"tags/{pc.CHANNEL}", f"the {pc.CHANNEL} tag")
    seen = been_on(reader, repo)
    say(f"{pc.CHANNEL} is at {stable}. Before that it was on:",
        *[f"- {sha} (recorded {pacific(when) if when else 'at an unread time'})"
          for sha, when in seen.items() if sha != stable][:5])
    if any(pc.is_machine_actor(name) for name in by):
        raise Refused(f"only a person may put {pc.CHANNEL} back, and this run was "
                      f"started by {', '.join(n or 'nobody named' for n in by)}")
    if not one_line(reason):
        raise Refused("going back needs a reason")
    if not wanted.strip():
        raise Refused("name the commit to go back to in `sha`; the last few are above")
    ref = urllib.parse.quote(wanted.strip(), safe="")
    to = ch._read(reader, f"repos/{repo}/commits/{ref}", f"commit {wanted}").get("sha")
    if to == stable:
        raise Refused(f"{pc.CHANNEL} is already at {to}")
    if compare(reader, repo, pc.TRUNK, to).get("status") not in (pc.BEHIND, pc.IDENTICAL):
        raise Refused(f"{to} is not on {pc.TRUNK}")
    undone = compare(reader, repo, to, stable)
    if undone.get("status") == pc.BEHIND:
        raise Refused(f"{to} is ahead of {pc.CHANNEL}: that is an ordinary promotion")
    if undone.get("status") != pc.AHEAD:
        raise Refused(f"{to} is not behind {pc.CHANNEL} (compare={undone.get('status')!r})")
    if to not in seen:
        raise Refused(f"{pc.CHANNEL} has not been on {to} in its last {len(seen)} "
                      f"recorded commits, so nothing says it ever worked there")
    _status, lacking = ch._compare(reader, repo, to, stable)
    chain, _ = ch.first_parent(lacking, stable)
    changed = sorted(f["filename"] for f in undone.get("files") or []
                     if f.get("filename", "").startswith(".github/workflows/"))
    say(f"Going back from {stable} to {to} undoes {len(chain)} merged "
        f"change{'' if len(chain) == 1 else 's'}:",
        *[f"- {c.sha[:7]} {one_line(lacking[c.sha]['commit'].get('message', '').partition(chr(10))[0])}"
          for c in chain[:SHOWN]],
        *([f"- and {len(chain) - SHOWN} more"] if len(chain) > SHOWN else []),
        f"Workflow files that change back: {', '.join(changed) or 'none read'}. A repo "
        f"already passing an input one of them gained would stop starting.",
        "A run already going may fail once: its workflow file is the newer one, "
        "and its next job reads the older scripts. The run after it is whole.",
        "Whether any of it needs newer data than the older version can read is "
        "unknown: nothing in this repository records that. Read the list.")
    return stable, to


def not_allowed(error: str) -> bool:
    """GitHub says this token may not, ever; a throttle is a 403 too, and is not."""
    return "HTTP 403" in error and not is_rate_limit_refusal(error)


def live_hold(repo: str) -> str:
    """CHANNEL_HOLD as it stands now; `""` when it is not set."""
    try:
        return gh_read(["api", f"repos/{repo}/actions/variables/{HOLD}",
                        "--jq", ".value"], log=lambda line: print(line, file=sys.stderr))
    except GhReadError as e:
        if "HTTP 404" in e.stderr:
            return ""
        raise


def hold_now(repo: str) -> str:
    """What an ordinary promotion is handed. An unread hold holds, once a few
    tries have failed; a token that may not read variables could not have set
    one here either, so that run goes on with its own `vars`, as before."""
    for left in reversed(range(READS)):
        try:
            return " ".join(live_hold(repo).split())
        except GhReadError as e:
            print(f"{HOLD} could not be read: {e}", file=sys.stderr)
            if not_allowed(e.stderr):
                return ""
        if left:
            pause()
    return pc.HOLD_UNREAD


def reads_back(repo: str, text: str) -> bool:
    """Whether CHANNEL_HOLD now reads `text`. One failed read is not a no."""
    for _ in range(READS):
        try:
            if live_hold(repo) == text:
                return True
        except GhReadError as e:
            print(f"{HOLD} could not be read: {e}", file=sys.stderr)
        pause()
    return False


def set_hold(repo: str, *, frm: str, to: str, reason: str, by: str) -> int:
    today = pacific(datetime.now(timezone.utc)).split()[0]
    mine = (f"who={by} since={today} a person put {pc.CHANNEL} back from {frm[:7]} to "
            f"{to[:7]}, because: {one_line(reason)}")
    try:
        already = live_hold(repo)
        text = f"{already} | {mine}" if already else mine
        done = subprocess.run(["gh", "variable", "set", HOLD, "--repo", repo, "--body", text],
                              capture_output=True, text=True)
        if done.returncode != 0:
            # A token that may not write variables needs a person to have set
            # the hold first, and it counts only if it reads back now.
            if not (already and not_allowed(done.stderr)):
                raise RuntimeError(done.stderr.strip())
            text = already
        if not reads_back(repo, text):
            was = "was already set, and could not be read again" if text == already else (
                "was set, and could not be read back as written")
            say(f"::error::{HOLD} {was}, so nothing moved. Automatic promotion may be "
                f"held. Run this again, or:", way_out(repo))
            return 1
    except RuntimeError as e:      # GhReadError is one
        say(f"::error::{HOLD} could not be set, so nothing moved: {one_line(str(e))}. "
            f"Set it yourself, then run this again: gh variable set {HOLD} --repo "
            f"{repo} --body \"who=<you> since={today} <why>\"")
        return 1
    say(f"Automatic promotion is held. {HOLD} reads: {text}", way_out(repo))
    return 0


def record(repo: str, *, frm: str, to: str, reason: str, by: str) -> None:
    """The line Channel Watch reads as the newest decision, then the two
    best-effort records every move leaves, marked as a go-back."""
    why = (f"moving {pc.CHANNEL} to {to}, back from {frm}. Reason on record: who={by} a "
           f"person put {pc.CHANNEL} back, because: {one_line(reason)}. Clear the hold "
           f"variable to resume. {way_out(repo)}")
    say(f"{pc.OUTCOME_WENT_BACK}: {why}")
    channel_record.write_release(repo=repo, from_sha=frm, to_sha=to, env=os.environ,
                                 went_back={"by": by, "reason": one_line(reason)})
    channel_record.write_decision(
        channel_record.ChannelDecision("no-op", "rolled-back", why),
        repo=repo, candidate=to, from_sha=frm, env=os.environ)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("plan", "hold", "record", "hold-now"))
    parser.add_argument("--repo", required=True)
    parser.add_argument("--mode", default="check")
    for name in ("--sha", "--reason", "--from", "--to"):
        parser.add_argument(name, default="", dest=name[2:].replace("from", "frm"))
    parser.add_argument("--by", action="append", default=[])
    args = parser.parse_args(argv)
    if args.command == "hold-now":
        pc._write_output(hold=hold_now(args.repo))
        return 0
    if args.command == "plan":
        try:
            frm, to = plan(ch.GhReader(), args.repo, wanted=args.sha,
                           reason=args.reason, by=args.by)
        except (Refused, ch.Unreadable, ValueError) as e:
            unread = "" if isinstance(e, Refused) else "could not read "
            say(f"::error::{pc.CHANNEL} was not put back: {unread}{one_line(str(e))}.")
            return 0 if args.mode == "check" else 1
        if args.mode != "yes":
            say("Check only: nothing was moved and nothing is held.")
            return 0
        pc._write_output(**{"go": "true", "from": frm, "to": to})
        return 0
    facts = dict(frm=args.frm, to=args.to, reason=args.reason, by=args.by[0])
    if args.command == "hold":
        return set_hold(args.repo, **facts)
    record(args.repo, **facts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
