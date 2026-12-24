# ADR: up to four pull requests tested and merged as one set, where a repo asks

- **Status:** Proposed — built by DRE-12939, off in every repo until its declaration says otherwise.
- **Date:** 2026-12-23
- **Changes:** the section "One at a time, not in batches" of
  [adr-merge-on-current-main.md](adr-merge-on-current-main.md), for repos that switch sets on.
  Everything else in that record stands.

## Context

A repo with `"require_current_main": true` tests each pull request on the latest `main`
and merges one at a time. The wait is one test run for every pull request ahead in the
line. On December 19 we turned batches down for two reasons: a red batch costs more runs
than it saves, and it names the clash less exactly.

Both reasons are about how often a set goes red. We replayed 117 pull requests that
arrived at DeltaSolv's gate, with its real test times. With sets of four, and no two
members changing the same file, the average wait fell to between 17 and 19 minutes, with
the red sets counted in.

The CEO approved it on December 23, 2026: "yes, merge without going live, sets of four".

## Decision

### One setting, and off means off

`"merge_sets": 4` beside `"require_current_main": true` in
`.github/bureau/merge-recheck.json`. Any value but a whole number from 2 to 4, or the key
without the latest-main rule, means one at a time. Removing the line switches it off, and a
set being tested at that moment is dropped. `tests/test_merge_set_off_is_unchanged.py` and
`tests/test_merge_set_off_sweep_is_unchanged.py` hold a repo without the setting to the
exact calls the gate and the sweep made before sets existed.

### The slot stays, and its holder leads the set

The holder of the merge slot is the only one that can make a set. Where the gate would
have refreshed it, it takes up to three more that wait at their current commit, longest
wait first. The slot is given back once, after they all land.

### These always go alone

A `repair/` branch, a Dependabot pull request, a proof record, any `bot/` branch, a change
under `.github/`, a database change, a change in one of the repo's order-sensitive folders,
and one whose files could not all be read. Two that change the same file never share a set,
which covers a drawing, anything built from the drawings, and a shared record.

### The set is a pull request, and `main` moves to the tested commit

Each member is merged onto `bot/merge-set`, which starts at `main`'s tip and opens as a
draft. Its checks are the test. Green, `main` moves to that branch's last commit without
force, so what lands is byte for byte what was tested, and GitHub refuses the move if
`main` has gone anywhere else.

`bot/merge-set` is one exact name, as the rule on bot branches asks. The gate never
evaluates that pull request as it does others: it lands it or takes it apart. The critic
does not review it, because each member has its own review.

### Nothing merges that the gate would not merge alone

Just before the move the gate runs its whole decision again for every member. Each must
still answer `merge`, be open, and sit at the commit that was tested. The members are read
from the branch's commits. Its description is for people, and is never read back.

### A red set

Three or four: the first half is tested again together, and the rest go alone at that
commit. Two: both go alone. The note on each names the checks that failed and who it was
tested with. A set whose checks run past 45 minutes is dropped, and its leader goes alone.

## What we turned down

- **GitHub's merge queue**, for the reasons in the earlier record.
- **Merging the set's pull request with GitHub's button.** That adds a commit nobody
  tested, and puts the members one step away from `main`'s own line, where the release
  notes, the sweep and the repair of a red `main` read each merge's number.

## What it asks of a repo

- **`main` must accept a direct move by the qa-bot.** Where branch protection requires a
  pull request, GitHub refuses the move, and every set would be tested and then dropped.
  Do not switch sets on in such a repo. Nobody loosens a protection to make sets work: a
  protected repo needs the set's own pull request merged the ordinary way, which is not
  built.
- **Its CI must run on a draft pull request** from a `bot/` branch.
- **GitHub must mark each member as merged** when `main` reaches its commit. The tests
  assume it. A trial in a sandbox repo has to show it before any repo switches sets on. A
  member GitHub did not mark keeps its branch and is named in the gate's log.
