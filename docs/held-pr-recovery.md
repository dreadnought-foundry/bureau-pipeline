# Releasing a held PR — one recovery, not two

When the fix loop runs out of budget it stops and posts a 🛑 hold on the PR:

> 🛑 Fix budget exhausted — 2 review rounds in a row made no progress (the stop
> budget is 2). A round that finds something new, leaves the earlier fixes
> working and stays in scope does not spend that budget. Holding for a human
> decision.

There is **one** way out of that state, and it is the one the hold comment
asks for.

## Which stop was it? (DRE-2817, DRE-6533)

The hold names one of three stops, and each asks you for something different.

| The hold says | What happened | What you are being asked |
| -- | -- | -- |
| *N review rounds in a row made no progress* | The reviewer kept landing on the same ground — at least one of the last rounds said it re-found a problem an earlier round already named, that an earlier fix came undone, or that the change grew past the card. Two such rounds in a row stop it | Settle it. The loop is circling and another round of it will not help |
| *N reviews in a row did not say whether they found new ground* | The last three reviews each sent the PR back without saying whether the finding was new or a repeat, so none of them could be read as progress. The reviewer may have found something new each time — agent-bureau #3481 did, three times — and the record cannot show it | Read the last few findings. If each was new and each was fixed, release it; if they repeat, settle it as above |
| *it reached the hard ceiling of N fix attempts* | The reviewer kept finding **new**, real problems and the loop ran out of runway. Nothing went backwards; it just never finished | Decide whether the remaining work belongs on this PR at all, or should be split |

Each round also leaves a one-line record on the PR beside the fix attempt it
authorised:

> 📊 fix-convergence: round 4 is CONVERGING — the finding is new, every earlier
> fix still holds, and the change is still what the card asked for.
> Non-converging rounds in a row: 0 of 3 — the loop stops at 2 when one of
> them says it is circling, and at 3 when none of them says either way.
> Attempts so far: 3 of a 6-attempt ceiling.

So "why did this stop" is answerable from the thread without reading four
verdicts.

**The budget counts convergence, not attempts.** It used to be three attempts,
whether the loop was closing in or going in circles — and on PR #199 it was
closing in: four rounds, four different real defects, every earlier fix
verified. The cap fired anyway and cost a night. The classification comes off
the **critic's** verdict (a `convergence:` line it writes on every re-review),
never off the fixing agent's account of its own progress. A verdict that says
nothing counts as no progress: the claim has to come from the reviewer. It
spends a budget of its own, though — three such rounds in a row, the retired
counter's number — so a reviewer that forgot to say is not read as one going
in circles (DRE-6533). The reviewer is now told which round it is on, so the
line is rarely left out.

## The recovery

Comment on the PR, from your own account, with a first line that starts with
the words **Operator decision**:

    **Operator decision** — <your answer here>

Any casing works, bold/plain/heading all work, and your answer can continue on
that same line or below it. It has to be written by a member of the project (an
owner, a member or anyone who can write to it), not a bot, and newer than the critic verdict the hold is about — **not** newer than the hold
itself. Those are two different moments: the verdict lands, the loop runs, and
seconds to minutes later the bot posts the 🛑 saying it is holding for you. An
answer written in that gap used to be thrown away by the bot's own later
paperwork; since DRE-3412 it counts.

Then stop. **Your comment starts the fix loop by itself** (DRE-3451), normally
within a minute: agent-fix's job gate admits a User-authored PR comment, and
its first step validates it with `fix_context.standing_decision` — the same
four predicates the sweep reads — before the job resolves the PR or spends
anything. Once the attempt is actually starting, the run posts the same
`🔓 fix-restart-on-operator-decision` receipt the sweep posts, so the sweep
sees the answer as consumed and does not dispatch a second agent onto the
branch, and it takes the card out of the parked lane the way the sweep does.

If that run never arrives — GitHub drops the comment event, or the run is
evicted by concurrency — the reconcile sweep is the backstop and picks the
answer up on its next pass, normally within about fifteen minutes
(`restart_answered_blockers`, DRE-2409). Either way your answer buys exactly
one restart; a further answer buys another.

**A skip says which rule refused.** The run prints it — `bot-author`,
`not-a-member`, `access-not-read`, `older-than-latest-verdict`,
`mention-only`, `decision-consumed`, `no-blocker` — and the sweep posts a note
on the pull request for the two a person can act on: the near-miss notice below
when the wording was not recognized, and `answer-not-from-a-member` when the
writer is not a member of the project. That second note names no one, comes once for each
newer answer and at most three times on one pull request.

`access-not-read` means GitHub did not say whether the writer can write to the
project. The answer still stands: the card says so once, the sweep reads it
again, and you need do nothing unless the card asks you to answer again. It
asks when an older answer from a member is waiting behind this one, or when
three fix runs could not read it. After those three runs the card also goes
back to Triage.

## `gh workflow run agent-fix.yml` is not a second way out

The runbook habit — "if a PR is stuck, dispatch the fix workflow by hand" —
is **not an independent recovery, and it never was.** Once the attempt budget
is spent, a hand dispatch has no attempt to add: it resolves the budget, finds
it spent, and stops. Doing it anyway used to make things strictly worse.

**The incident (PR #199 / DRE-2721, 2026-08-29 — DRE-2813).** The sweep arms
on a simple rule: it restarts only when NO worker-bot comment is newer than
the answer, which is what stops one answer re-dispatching every fifteen
minutes forever. A hand dispatch at 15:29 fixed nothing, concluded `success`
— and posted a fresh 🛑 hold comment as the worker bot. That hold was newer
than the 15:27 answer, so at 15:33 the sweep correctly stood down. Permanently.
A correct answer, a healthy sweep, a working restart, and a PR that never
moved, with nothing anywhere saying so. Belt-and-braces left the operator
worse off than answering alone.

**What a hand dispatch does now.** If the budget is spent and an operator
decision is standing that the loop has not acted on, the run does nothing,
posts **no hold**, and posts one notice tagged `dispatch-no-work` saying the
answer is already standing and the sweep owns the restart. That tag is the one
worker-bot comment the arming rule ignores (`fix_context.decision_consumed`),
so the notice cannot cancel your answer. Every other worker-bot comment — a
fix attempt, a restart receipt, a fresh blocker — still consumes it.

The run also stops reporting an unqualified `success`: it executes a step
named **No work done (this dispatch could not act)** and writes a
`NO WORK DONE:` line to the run's annotations and job summary.

## What the restart does, whichever route it came by

A comment-started run and the sweep's dispatch reach the same job through the
same budget reading, so the paragraph below is true of both. Neither is a hand
dispatch: an `issue_comment` start is not a `workflow_dispatch` at all, and the
sweep's dispatch is a machine dispatch (`gh workflow run` under the
workflow's `github.token` initiates as `github-actions`, DRE-2053), and it is
allowed to act: an operator decision re-arms **one** fix attempt, so the
answer buys real work rather than a repeat of the hold it was written against.
If that attempt does not satisfy the critic, the loop holds again and asks for
another answer.

## The sweep's five fix-loop recovery routes

The answered-blocker restart above is one of five. Each reads the PULL
REQUEST's own state — never a report, never a run listing — backs off while a
fix run is in flight, honours a human-parked card, leaves `DIRTY` PRs to the
conflict sweep, and dispatches at most once per sweep.

| Route | Fires when | Log line |
| -- | -- | -- |
| approved-but-red | The critic APPROVEd and a CI check is failing, so nothing event-driven will fix it. A workflow run holding a canceled check is not failing (DRE-3072): it is re-run once with a `canceled-check-rerun` receipt, told once with a `canceled-check-again` hold if a later attempt is canceled again, and never sent a fix agent. That re-run never goes back onto the runner service a job just failed on (DRE-8817): when a failed or canceled job hung at its time limit, was killed out of memory or lost its runner, and the `runs-on:` column its run's workflow file reads still names that job's service (or either is unknown), the re-run is held — said once with a `canceled-check-again … held:` receipt naming the job, its runner, its service, the column and its value — and re-run once on a later pass, once the column names another service, for six hours; after that it is an operator's. A job lost on our own machines, and on no other service, does not wait that long: 15 minutes after it was held it gets one more try on them (DRE-12430). An earlier attempt whose canceled jobs never got a runner — a run moved to another service before it started — does not count as the retry, and one whose jobs cannot be read does; the re-run receipt for that commit and run stops a second one (DRE-12430). A gate read that fails re-runs nothing and posts nothing on that pass. The one exception is fail-fast collateral (DRE-6780): a check canceled after another check in its own run had already failed, whose annotations name no time limit, is dropped, and the run is red on its failures with neither receipt — re-run on no attempt, and the sweep's usual gates (the 20-minute commit age, a no-commit fix run, a parked card) decide whether the fix agent goes this pass. A canceled check whose log already shows a failed test (DRE-7018) is a failure: the sweep reads each canceled job's log (not a collateral one's), names the failed tests in its log line, and the check is red through the same gates with neither receipt — while a run that also holds a plain canceled check, or one whose log could not be read, stays as above. It passes over a pull request whose last fix run at the current head pushed no commit (the worker bot's `pushed no new commit` line naming that head, DRE-6583) and goes on to the next, so one the fix agent cannot fix no longer takes every pass's dispatch. A no-commit line from a round the critic overtook — approved after the round was sent, so it had nothing to fix — is not counted: the fix exit marks that quiet line `approved` with a hidden `fix-exit-outcome` marker, and the sweep reads the marker, never the sentence (DRE-8785). Nor is a `nothing-to-fix` quiet line posted before the head's newest failed check finished — that round looked before the failure, as on #1617 where the fix agent looked mid re-run — so the head gets one more round; a line posted after, any escalation line, and any time that cannot be read count as before (DRE-9750). The fix run itself is handed the red checks and failing tests it read when it started, in `.bureau-pipeline/red-checks.md`, and told to fix a listed check even when a live look shows it running again (DRE-9750). Among the pull requests that pass every guard, the route serves the longest-red pull request first — the oldest of each head's latest failed-check completion time, with a tie or an unreadable time kept in listing order — so a stream of newer red pull requests no longer starves an older one (DRE-7617) | `approved-but-red: …` · `canceled-check: …` |
| dead-fix-run | The last fix run died of a model/API error, ran out of turns, or lost its machine (the worker bot's `fix-run-runner-lost` comment, DRE-6572, dispatched only once it is 10 minutes old so the runner's own retry goes first), and its trigger was consumed | `dead fix run: …` |
| answered-blocker | An operator decision landed after the loop's last 🛑 blocker | `answered blocker: …` |
| standing-verdict | A blocking verdict — the critic's REQUEST_CHANGES or, since DRE-5230, the Verifier's FAIL — binds the current head, is over 20 minutes old, and no worker-bot comment is newer than it — the fix run it should have started never arrived | `evicted-verdict: …` |
| committed-not-pushed | The last fix run finished its fix and GitHub refused the push (the worker bot's `fix-run-committed-not-pushed` comment, DRE-6351), the branch is still at the head that comment names, 30 minutes have passed, and no more than one such comment stands for that head — the delivery of the saved commits never landed | `committed-not-pushed: …` |

**The fourth is DRE-3130,** and it exists because the third-party failure it
covers leaves nothing to retry. On portico PR #407 (DRE-3004) GitHub cancelled
the qa-bot's REQUEST_CHANGES trigger while it was still pending — the DRE-2810
eviction — so there was no dead run, no blocker and no APPROVE: just a verdict
with nothing coming. The sweep printed the correct diagnosis every fifteen
minutes for ten hours and a person eventually ran the fix workflow by hand.

It disarms itself: the dispatch posts a worker-bot receipt, which is newer
than the verdict, so the same verdict is never dispatched twice. The fix budget
is read through `scripts/fix_budget.py` — the same reading the fix job's own
gate makes — so the sweep can never start a run that will refuse to work.

**The fifth is DRE-6352.** A fix run that commits and cannot push hands its
commits to the `deliver-rescue` follow-up and says so on the pull request.
That comment is newer than the verdict, so the four routes above read it as
the loop's last word — and when the delivery never lands, nothing comes. On
DRE-4883 a person restarted the loop by hand after twenty-five minutes. The
sweep now waits 30 minutes (the delivery's own ceiling is ten), checks the
branch has not moved, and restarts the fix loop once with a `🔁` receipt that
disarms it. It is bounded by the comment count rather than the fix budget,
because a lost push spends no fix attempt: if the restarted run's push is refused too, its
report parks the card with the reason, and the sweep never restarts that head
again. Every sweep prints one line —
`committed-not-pushed: <n> candidate(s), <m> waiting on delivery, <c> at the restart cap, <k> dispatched` —
even when it finds nothing.

## …and the repo that has no fix agent at all (DRE-4378)

All five routes above, plus the conflict sweep, end in `gh workflow run` on
this repo's fix stub. Some repos do not have one — `bureau-harness` is the
sandbox, and a fix agent loose on its pull requests is exactly what it must not
have. Before any of the six dispatches, the sweep asks one question once per
pass: **does this repo's `.github/workflows` listing, read and parsed, contain
the fix stub?**

If it provably does not, nothing is dispatched, nothing is recorded as a
failure, and the pull request gets one comment tagged `fix-agent-absent`
saying in plain English that this repo has no fix agent and the pull request
needs a person. Said **once per commit**: a new commit says it again, and the
fifteen-minute sweep never repeats itself.

If the absence cannot be PROVED — the listing read failed, or came back empty —
behaviour is unchanged: the dispatch is attempted and its failure is loud. An
unreadable listing is not an absent workflow (DRE-2525), and collapsing the two
would hide a real permission failure.

**Why the notice and not just a quiet log line.** bureau-harness #2255 held one
blocking review for 18 hours on 2026-09-18/19. Every sweep dispatched, GitHub
answered `HTTP 404: workflow agent-fix.yml not found on the default branch`,
the sweep exited 1 — about 75 failed runs and 75 emails to the CEO, none of
them addressed to anyone who could act. Making that silently green would have
handed the pull request to nobody instead: `verdict-left-behind` covers a
verdict on an OLDER commit, which is a different fault.

| You see | What it means |
| -- | -- |
| 🛑 `fix-agent-absent` on a pull request | This repo has no fix agent. Nothing is retrying. The pull request needs you. |

## …and the approved pull request the gate never merged (DRE-9123)

Not a fix-loop route: nothing is wrong with the work. On 2026-11-03 the merge
gate refreshed agent-bureau #4639 and #4641 from `main` for new tests. Both
new heads were green by about 8:04 AM PT, approved and CLEAN, and no gate run
looked at either again — its next look hangs on a wake from the last check's
completion, and none reached it. The review lane's own gate nudge waits for
the card to sit two hours, so a person merged both at 9:19.

`regate_green_unmerged` sends such a pull request back to the gate. It must be
an `agent/` branch, not a draft, CLEAN, with the critic's APPROVE bound to the
head (by sha, or carried by content as the gate carries it), no Verifier
verdict other than PASS or SKIP, and every check finished green by the gate's
own rule. Then:

* **A head the gate refreshed** goes back as soon as those hold. Every note a
  branch write of the gate's leaves opens `♻️ Merge gate:` — the two refreshes
  and the out-of-date update — and while that is the gate's newest note on the
  thread it is the gate's ask to be evaluated again.
* **Any other head** goes back once its last check finished more than
  `REGATE_MINUTES` (15) ago.

Once per head: the dispatch posts one `🔁 regate @<head>:` line on the pull
request naming why, and that head is not sent back again while the gate run
is in flight. After it, one exception (DRE-9205). On 2026-11-04 the regate's
own comment on agent-bureau #4725 woke an Agent Fix run, the gate it
dispatched answered `wait` on that run, and the run finished `skipped`
minutes later with no commit — nothing woke the gate again, and #4725 waited
24 minutes for a hand dispatch. So when the first dispatch's gate run waited
on an Agent Fix run that has since finished, and the head has not moved, the
next sweep sends the head back once more with one `🔁 regate @<head> again:`
line naming the fix run. Never while that fix run is still queued or
running, and never a third time. Every sweep prints
`regate: <n> candidate(s), <m> dispatched`.

**A merge that waits because the project's stage could not be read** (DRE-13710)
goes back by a rule of its own, `regate_unread_stage`, on any branch the pipeline
owns. The gate leaves one `⏳ Merge gate: stage unread @<head>` note. The sweep
reads the stage first, and sends the pull request back once it can be read, with
one `🔁 regate @<head> stage read:` line for each such note.

## A conflict stop, and a push the declared-file guard refused (DRE-10641)

Not a budget hold. A repo can declare its drawings, its generated files and
the command that rebuilds them in `.github/bureau/conflict-paths.json` on its
base branch. [`docs/conflict-paths-declaration.md`](conflict-paths-declaration.md)
is that file's contract. A repo with no such file sees none of this section.

**When the fix agent reads it.** A conflict round reads the declaration from
the base branch before any agent starts, and merges the base by it
(`agent-fix.yml`'s step `Merge the base by the repo's declaration`). The agent
then follows the plan the merge left and never settles a declared file by
taking one side. A fix-mode round on a conflicted pull request in a declared
repo does not merge the base at all: it pushes the critic's fixes alone and
leaves the merge to the next conflict round, which the sweep dispatches within
15 minutes.

**What a stop looks like.** When the declared merge cannot be finished
safely, the round stops before any agent starts and posts one comment whose
first line opens `✋ conflict-stop @<head8> on <base8> — <cause>:`. The card
gets one plain note naming the pull request and the cause. Nothing is pushed,
the card does not move, and a stopped round spends no attempt of either
budget.

| Cause | Who it is for | What they see | What releases it |
| -- | -- | -- | -- |
| `drawings` | a designer | The base branch and this branch both changed the same design file. The comment lists each file and, under it, the drawings both sides changed. Merge the base by hand keeping both sets of changes, and push | a new commit on the branch |
| `rebuild` | the repo's keeper | The declared rebuild command failed, ran past its 540-second limit, or did not rewrite a generated file it should have. It is not a design conflict | a new commit on the branch or on the base branch |
| `declaration` | the repo's keeper | `.github/bureau/conflict-paths.json` on the base branch breaks the contract, and the comment names the first thing wrong. No conflict round in the repo merges until it is fixed | a new commit on the base branch (or on the branch) |

While a stop stands, a later dispatch does nothing: the fix job's step 6c
(`scripts/resolve_fix_pr.sh`) ends a conflict-mode dispatch on a pull request
whose stop still stands, before checkout, and posts nothing. A `drawings` stop
stands for its head whatever the base does. A `rebuild` or `declaration` stop
stands only for its head and its base, because its fix can land on the base
branch. The next round after the release runs as normal.

**A push that kept one whole side of a declared file is refused.** Every fix
run's pre-push hook runs `conflict_paths.py guard --base <commit>` beside its
other guards, where `<commit>` is the base commit recorded before the agent
starts. Merges that commit already holds are not judged. Paths `main` declares
during the run are judged too. `docs/conflict-paths-declaration.md` has the
rest, a base that cannot be recorded included. A merge commit that kept the
base's or the branch's whole copy of a declared file, instead of the copy the declared merge
recorded, is refused, and the branch on GitHub is left as it was. `Push
rescue` asks the same guard before it delivers anything, so such a refused
merge is neither rescued nor saved: no second push, no patch, no artifact,
nothing handed on to the delivery follow-up. The run's report says so in one
comment opening `🔀 Conflict resolution round <n> refused by the
declared-file guard` (or `🔧 Fix attempt <n> refused by the declared-file
guard` in fix mode), quoting the guard's line. That comment is the mode's own
attempt marker, so a refused round spends its attempt and repeated refusals
end at that mode's budget. `Push rescue` asks about the branch it would push,
`refs/heads/<branch>`, not wherever the agent left `HEAD`, so a run that
stopped with `HEAD` back at its starting commit is refused the same way.

A guard that fails is not a refusal. When `conflict_paths.py guard` stops
with an error instead of judging the merge, `Push rescue` still pushes
nothing, and the report opens `🔀 Conflict resolution round <n> stopped: the
declared-file guard failed` (or `🔧 Fix attempt <n> stopped: the
declared-file guard failed`), quotes the error's last line, and says the
guard could not judge the work. It claims nothing about the merge, and it
spends the mode's attempt the same way. The error is in the run's log. Unlike
a refusal, the work is kept and only the push is withheld: `Push rescue`
writes the round's commits to the `rescue-<card>.patch` artifact without a
credential, and the report names it. Nothing hands it to the delivery
follow-up, because that would push work the guard never judged.

The refused work must not be pushed by hand. It holds the one-sided copy the
guard exists to keep off the branch. The next conflict round merges the base
by the declaration instead.

## Quick reference

| You see | Do |
| -- | -- |
| 🛑 hold, no answer on the PR yet | Comment **Operator decision** — … ; the loop starts within a minute |
| 🛑 hold, your answer is on the PR | Nothing. The comment started it, and the sweep is the backstop. |
| 🟡 `dispatch-no-work` notice | Nothing. Your answer is standing and still armed. |
| 🔓 restart receipt | Nothing. The fix loop is running again. |
| ⚠️ `operator-decision-near-miss` notice | Your comment did not parse — re-post it in the format above |
| 🔁 re-dispatch receipt on a blocking verdict | Nothing. The sweep started the fix run the verdict never got. |
| 🔁 `regate @<head>` line on an approved pull request | Nothing. It was green and unmerged, so the sweep sent it back to the merge gate once for that commit. If it is still open afterwards, the gate's own note says why. |
| 🔁 `regate @<head> again` line | Nothing. The gate's first look waited on a fix run that then finished without a commit, so the sweep sent it back the second and last time. |
| `fix-run-committed-not-pushed` comment | Nothing. The saved fix is being delivered; if the branch has not moved in 30 minutes the sweep restarts the fix loop once. |
| ⚡ `fix-run-runner-lost` comment | Nothing. The fix run's machine was taken away before the agent finished, which is not a failed fix; the pipeline retries once on that commit. A second lost machine on the same commit holds for you with a 🛑 line instead. |
| 🔄 `head-desync` notice | GitHub left the pull request on an older commit than its branch holds (DRE-6217, bp #780), so every check, the review and the merge gate were reading a commit the branch had already left. The sweep closed and reopened it once for that branch commit, which makes GitHub move the head. Nothing to do. If it is still behind on the next sweep, the sweep posts `head-desync-unresolved` once and stops: close and reopen it by hand, or push a new commit. |

Related: `scripts/fix_budget.py` (the decision), `scripts/fix_convergence.py`
(what spends the review budget), `scripts/fix_context.py` (the
predicates), `scripts/reconcile.py::restart_answered_blockers` and
`::redispatch_standing_verdicts` (the sweeps),
`tests/test_hand_dispatch_no_work.py` (the live sequence, driven end to end),
`tests/test_redispatch_standing_verdict.py` (PR #407's thread, driven the same
way), `tests/test_fix_convergence.py` (PR #199's round sequence and its
opposite, both as fixtures).
