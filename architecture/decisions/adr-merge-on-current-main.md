# ADR: merge on the current main, one pull request at a time, where a repo asks

- **Status:** Accepted — built by DRE-10712, under epic DRE-10702.
- **Date:** 2026-12-19
- **Cards:** DRE-10710 (the rule, `scripts/order_sensitive_refresh.py` rule 7),
  DRE-10711 (the slot, `scripts/merge_slot.py`), DRE-10713 (the sweep's
  hand-off), DRE-10712 (the gate's wiring, this record), DRE-10719 and
  DRE-10733 (the pre-launch rule and the red-main hold, the same script).

## Context

The merge gate does not require an up-to-date branch (DRE-2416): every
refresh restarts CI, and on a busy repo `main` moves again before it ends.
The accepted cost was that two pull requests, each green alone, can break
`main` together. DeltaSolv paid it twice in two days. #245 and #246 were each
green and approved against `main` at T; #245 merged; #246 then merged onto T
plus #245, a pair no test run had ever seen, and `main` went red.

A repo now asks for the stronger rule with `"require_current_main": true` in
`.github/bureau/merge-recheck.json`. There, a pull request merges only once
its required checks have passed against the `main` it is about to join, and
only while it holds the repo's merge slot, so merges into that repo happen
one at a time. A repo without the key makes no new read and no new write.

## Decision

### The gate's own ordering, not GitHub's merge queue

GitHub's merge queue does this job for repos that can use it, and we do not
use it, for three reasons:

1. **The queue needs branch protection or a ruleset on `main`.** That is a
   setting only the CEO changes, and DeltaSolv's `main` has none. The gate is
   the single writer of the merge rules (DRE-2416), and this keeps it that way.
2. **Every consumer's CI would need a `merge_group` trigger.** A repo whose
   workflows do not take it never reports on the queue's ref, and the queue
   waits forever. That is a change in every repo's CI, not one switch.
3. **GitHub, not the qa-bot, would make the merge.** Author ≠ merger is held
   by identity: the qa-bot merges, pinned to the head its verdicts bind. A
   queue merge is GitHub's, on a ref the critic never saw.

### One at a time, not in batches

*Changed on 2026-12-23 for repos that ask for sets: see
[adr-merge-sets.md](adr-merge-sets.md).*

A batch tests several pull requests on top of each other and merges them
together. When a batch fails it has to be bisected, which costs more test
runs than it saved, and the clash it names is less exact: "one of these four"
instead of "this one, against these merges". One at a time costs one test
run per behind pull request and names the exact merges each was tested with.

### Every branch the gate merges goes through the slot

The slot applies to every `decision=merge` on every branch the gate
evaluates: `agent/`, `repair/`, `dependabot/`, `bot/standards-sync`,
`bot/onboard`, `bot/onboard-<slug>` and `bot/test-durations`. A merge that
skipped it could land while the holder is mid-test against the `main` before
it, which is the failure this exists to stop. A `repair/` pull request does
not skip it either: it is **handed a free slot first** by the sweep
(DRE-10713). And a holder kept back by a red `main` (DRE-10733's wait, whose
reason opens `main is red at`) gives the slot up, because it cannot merge
until the repair has, and the repair cannot merge without the slot.

### The slot is a numbered series of refs, each change one create

The slot lives in the product repo as `refs/bureau/merge-slot/<n>`, each ref
pointing at an annotated tag whose one-line message is the record (held by
#N at head H, or free). The highest number is the slot. Every change of
holder — claim, break a stale claim, re-point, release — creates the next
number, and GitHub answers 422 to a create of a name that already exists, so
of two writers that read the same slot exactly one moves it and the other
learns it lost. No write deletes the current ref to change its holder: two
claimants that each deleted and re-created it would both believe they held
it. Old numbers are pruned well below the current one.

### The slot is claimed before the currency read, and main is read again

The gate used to read `compare/main...<head>` once, early, and every later
decision read that file. A run that read it while `main` was at T, then spent
tens of seconds on its other reads while another pull request merged and
released the slot, would claim the freed slot, decide on the stale
`behind_by` 0, and merge onto T plus the other merge, untested: #245 and #246
again. `gh pr merge --match-head-commit` pins the head, never the base, and
DeltaSolv's `main` has no branch protection, so GitHub would not refuse it.

So the claim comes **before the currency read**: after `slot=claimed` the
gate reads the compare record again and decides the refresh and the merge on
that read alone. That closes the gap because every gate merge in a
switched-on repo is made by the slot's holder, and the holder releases only
after its merge has landed: a read made after a successful claim sees every
gate merge before it, and no gate merge can land between that read and this
pull request's merge. A re-read that fails, or carries no integer
`behind_by`, gives the slot back and merges nothing.

The one merge it does not see is **a person's merge** made outside the gate
— the GitHub button, or a direct push — between that read and this merge.
Nothing the gate can read closes that without branch protection, and the
repo's own run on `main` and the red-main repair still catch it.

### The sweep is woken by event, and its scoped pass has its own group

Each give-back — after a merge, a clash, a hold, a red-main wait, a refused
update or a failed re-read — fires one `repository_dispatch` of type
`reconcile` with `client_payload.reason` `merge-slot`, under the qa-bot
token the gate already merges with. It names **no workflow file**: GitHub
starts every workflow on the default branch that takes that event, which is
each repo's sweep stub whatever its file is called, and a stub's name is the
repo's to choose. A repo whose stub does not take the event is still served
by the sweep's `*/15` cron, which runs the same hand-off. A failed wake is
logged and never fails the step.

The scoped `merge-slot` pass runs in its own concurrency group,
`reconcile-merge-slot` (DRE-10713). GitHub keeps one pending run per group,
so a wake that arrived while a full sweep was running would otherwise
replace the pending scheduled full pass, and that pass's proof dispatch,
Green Light replies and deploy start would wait for the next cron. A stub
that does not pass the reason through runs each wake as a full pass in the
`reconcile` group, where one full pass replacing another loses nothing.

### What happens to the other branch writers

- **The fix agent's push ends a pull request's turn**, unless it is a merge
  of `main` onto the recorded head: the slot is held at a head that is the
  recorded one or a merge whose first parent is (`merge_slot.holds_at`), so
  the gate's own `update-branch`, and a fix agent that merges `main` in,
  keep it; a fix commit does not, and the next claimant breaks the stale
  slot.
- **The sweep's and the cleanup's refreshes skip the slot's pull request**
  (DRE-10713): the stale-merge-ref refresh (DRE-3138) and the cleanup
  agent's refresh lane leave the holder alone, so nothing but the gate moves
  the head it is testing.

## Consequences

- One more test run for each pull request whose branch is behind when its
  turn comes, and merges that wait in line: the second of two approved pull
  requests merges a test run later than it would have.
- Every evaluation in a switched-on repo prints one `current-main:` line
  (registered in `config/proof-reach.json`), so a proof can read what the
  gate did.
- A repo without the switch is unchanged, and
  `tests/test_merge_gate_current_main_wiring.py` holds the gh calls it makes
  equal to the ones recorded before this change.
