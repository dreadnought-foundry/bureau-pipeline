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
without the latest-main rule, means one at a time. Removing the line switches it off.

The change that removes it needs the merge slot like any other, and the leader of a set
being tested holds the slot. So through the gate the change waits: it merges once that set
has landed or been dropped, and no set forms after it. If a person takes the line out of
`main` by hand while a set is being tested, the gate drops the set the next time it looks.

`tests/test_merge_set_off_is_unchanged.py` and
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

Each merge must be of exactly two commits: the one before it on the branch, which is `main`'s
tip for the first, and the member's head. The gate reads both from GitHub's answer to that
merge. Anything else, and no set is made.

`bot/merge-set` is one exact name, as the rule on bot branches asks. The gate never
evaluates that pull request as it does others: it lands it or takes it apart. The critic
does not review it, because each member has its own review. The gate and the sweep take a pull
request for a set only when the merge bot opened it, from a branch in this repo.

### Nothing merges that the gate would not merge alone

Just before the move the gate runs its whole decision again for every member. Each must
still answer `merge`, be open, and sit at the commit that was tested. No answer is not a
yes. The members are read from the branch's commits. Its description is for people, and is
never read back.

Read last, after those decisions: every member's reviews, and the gate is asked again about
one whose reviews changed; whether the leader still holds the merge slot; and where `main`
is.

Two more things must hold. The branch is at the commit the gate recorded when it made the
set, in its own comment on the set's pull request. GitHub must say that comment was never
edited, and no answer is not a yes. And every check that
ran on a member also ran on the set. A skipped check did not run.

Two checks are left out of that: the critic's own, `QA critic review`, and the Verifier's,
`call / verify`. They are about one pull request, and a set gets neither. The gate reads
each member's review and verification themselves, in the decision it makes just before the
move. Each of the two is matched by its name, the App that posted it and the workflow it
came from, so a check that only shares the name still counts.

### A red set

Three or four: the first half is tested again together, and the rest go alone at that
commit. Two: both go alone. The note on each names the checks that failed and who it was
tested with. A set whose checks run past 45 minutes is dropped, and its leader goes alone.

### One member never holds up the others

A pull request whose own checks are not green is not invited. One the gate would not merge
with its set, or gives no answer on, goes alone at that commit. One GitHub can't merge
because of a conflict is left out, and a note on it says so, once at each commit. When that
one is the holder, it gives the slot back, and the next in line is sent to the gate at once
to lead a set of the rest (DRE-13521). A set counts those that wait for their turn first,
then those the gate would merge but that haven't asked yet. Every other member hears
that its set was dropped, and three dropped sets at one commit send a pull request alone.

### A landing that stops partway is finished

The gate notes on the set's pull request that it is landing, then each member it has
finished: the card told, the review follow-up filed, the branch removed. If the run stops,
or GitHub is slow to mark a member as merged, the sweep sends the set back. The gate reads
the members from the merges on `main` and finishes the rest, once each.

## What we turned down

- **GitHub's merge queue**, for the reasons in the earlier record.
- **Merging the set's pull request everywhere.** That adds one more merge commit, and puts
  the members one step away from `main`'s own line. Where `main` accepts a direct move, the
  set still lands that way. Only a protected `main` gets the other one, below.

## What it asks of a repo

- **`main` must accept a direct move by the qa-bot, or the merge of a pull request by it.**
  Nobody loosens a protection, or adds an exception to one, to make sets work. The next
  section says what happens on a protected `main`. A check that the protection requires must
  be one that runs on the set's draft, or GitHub refuses the merge. One that runs again when a
  pull request is marked ready is waited for, 45 minutes in all from when the set was made,
  and the note then names the check it was waiting for.
- **Its merge gate file should pass `gate_minutes: 30`.** Deciding on four and finishing
  four takes longer than one. Every other repo keeps the 10 minutes it had. A landing that
  runs out of time is finished by the next run.
- **Its CI must run on a draft pull request** from a `bot/` branch, every check that runs
  on a card's pull request included, but for the review and the verification of that one pull
  request. Where one is left out, sets are tested and dropped.
- **GitHub must mark each member as merged** when `main` reaches its commit. The tests
  assume it. A trial in a sandbox repo has to show it before any repo switches sets on. A
  member GitHub did not mark keeps its branch and is named in the gate's log.

## On a protected `main` (DRE-13521)

The trial of December 26, 2026 showed that GitHub refuses the direct move (HTTP 422) where
a protection asks for a pull request. So:

1. The gate tries the direct move first, as everywhere. A repo that accepts it sees no change.
2. If GitHub refuses it and `main` has not moved, the gate marks the set's own pull request
   ready, reads `main` once more, and merges it at the tested commit. GitHub refuses if the
   branch is at any other commit.
3. That leaves one merge commit on `main` whose files are the tested ones, because the set
   was made on `main`'s last commit. The members' own merges are below it.
4. If GitHub refuses that too, the set is dropped, GitHub's own words are in the note, and
   the members go on one by one, each alone at its commit. Nothing stays stuck, and none of
   them is tested in a set again before a new commit.

**A protection that asks for an approving review, or for a check that never runs on a set's
draft (the critic's, the verifier's), refuses every set.** Do not switch sets on there. In a
real repo, turn the protection on first, with an up-to-date branch asked for, see one
ordinary pull request merge, and only then switch sets on.

`main` can move between the last read and the merge. GitHub compares the set's commit and
not `main`'s, so the set would land beside a change it was not tested with. The gate says so
on the set, and `main`'s own checks test the two together. A protection that also asks for an
up-to-date branch closes that moment: GitHub then refuses, and the set is dropped. The merge
slot already keeps every other merge by the gate out of it.

The release notes and the repair of a red `main` read the members in place of that one merge
(`set_landing.py`), and so does the merge slot. The sweep's look for a fault that `main` has
fixed reads which checks ran on each of `main`'s own commits. There the one merge alone is
right: no check ran on `main` for the members below it. The sweep finishes a landing that stopped partway, once per member. The
critic doesn't review the set's own pull request: every member had its own review.

What the trial must show on a protected `main`: the merge happens at exactly the tested
commit, every member shows as merged, each card closes once, and `main`'s own checks pass.
Then somebody moves `main` on purpose, right before the merge. That is the one move by hand
in this trial.

## The trial, before any repo switches sets on

In the sandbox repo, with nobody turning a protection off or adding an exception to one.

1. The merge bot can make the branch, open the draft and move `main`.
   Record the bot's name as GitHub shows it on the draft it opened.
2. Every check that runs on a card's pull request runs on the set's draft.
3. Each member shows as merged. Record how long that took, and that each has its own merge
   commit on `main`. If one does not show as merged, the trial stops there.
   Record the two parents GitHub names for a merge it made itself.
4. The four cards close once each, the release notes list all four, and the reviews that
   follow a merge arrive.

Then, on purpose:

5. Stop the run just after `main` moves. The sweep finishes every member, once.
6. Turn a member red while the set is tested. The others land.
7. Reject a member while the set lands. Nothing lands with it.
8. Merge something else while the set lands. The set is dropped and made again.
   Not tried in the trial: see below.
9. Take the setting out while a set is tested. The set is dropped.
   Not tried in the trial: see below.
10. Move the set's branch to a commit the gate did not record. The set is dropped.
11. Edit one of the gate's own notes on a set's draft. The merge bot's token reads the time of
    the edit, and nothing lands.

Steps 8 and 9 can't happen through the gate. Every merge it makes needs the merge slot, and
the set's leader holds it. Only a person changing `main` by hand could cause either, and
nobody does that for a trial. The code for both stays, and tests alone cover it
(`tests/test_merge_set_run.py`).

A wrong guess about the name, the parents or the time of an edit is safe: no set forms.
