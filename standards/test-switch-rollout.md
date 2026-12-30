# Test, switch and rollout standard: how a change is tested, turned on and taken back

A repo's stage (`standards/release-stage.md`) decides what applies. The reasons
and the CEO's decisions are in agent-bureau's decision records
`adr-test-switch-and-roll-out.md` and `adr-two-versions-side-by-side.md`. **"Planned" means nothing is behind it yet:**
never write that it is checked. **"Proposed" means the CEO hasn't decided it.**

This standard changes neither the merge gate nor the release train. Those need
the CEO's own yes.

## What runs when

| When | What runs | State |
|---|---|---|
| Pull request, `prelaunch` | The small run: the tests the change can reach, a short test of each critical area, style and build | Planned. Until then, every suite the change can reach |
| Group of changes, `live` | Every test, before the group merges. Then the release goes to a few people first | Planned. Until then, every suite the change can reach |
| `main`, every hour, `prelaunch` | Every test | Planned |
| `main`, every night | Every test, and the harder tests that the decision record names | Every suite: where pull requests narrow. The rest: see the decision record |
| Every week | Old and doubled tests, switches past their day | Planned |

Integration tests at night are decided for DeltaSolv. Elsewhere they're proposed,
and so are the nightly practice of going back and the weekly run.

- **Merging on the small run is decided for DeltaSolv.** Another repo needs the CEO's yes.
- **A DeltaSolv release goes out right after the small run,** until its first
  customer works in it daily. From then on it waits for every test. Decided, not
  switched on: first somebody counts the faults the small run would have let
  through. If the hourly run finds a fault, no release goes out until it's
  repaired. Until all that is built, and in every other repo, nothing changes.
- **Critical areas (proposed list):** sign-in, permissions, the wall between
  customers' data, money, data saved or lost, release and going back, imports.
- **How to narrow a run:** the five rules in `standards/engineering.md`, "CI:
  narrow per change, whole every night". For the small run also: a changed file
  that is new, shared, or missing from the record of which test runs which code
  runs everything. Tests that guard the repo's own files always run.
- **Never switch a test off quietly.** Give the reason for a removed test in the
  pull request. (Proposed.)
- **Not written yet:** the faster way for a failure in a `live` product, or for
  a change the CEO calls urgent.

## Switches

**`prelaunch`:** new features ship switched on, in every repo except this one,
bureau-pipeline. A switch that lets something be deleted for good, sends messages
to people or charges money always starts off, and only the CEO turns it on.

**`live`:** every new feature ships switched off, and the CEO turns it on in
stages: off, our own company, a named group of companies, everyone. (The stages
in between are proposed.) An agent proposes the step and never turns a switch.
(Proposed.) If the repo has no switches, say so on the card.

**When you add a switch** (proposed):

- Test the feature on, off, and turned off while somebody uses it.
- Decide and test what happens to work saved on a phone and not sent yet.
- File the card that removes the switch, with an owner and a day.

**Two weeks after everyone has the feature, the switch leaves the code,** with
its "off" part and that part's tests. One that isn't for a rollout may stay,
with a written reason and a day to look again. (The exception is proposed.)

**Never behind a switch** (proposed): sign-in, permissions, the firewall, a
database change, how money or hours are worked out, a phone change that needs a
new build, and a repair to something people already use.

## A release never blocks work

The version people use and the next one run side by side on one database. **No
release waits for a person because people are working.** A release that would
destroy data, or a non-routine infrastructure delete or replacement, still waits
for the CEO.

1. **New copies start before old ones stop.** If the new ones fail, the old stay.
2. **A database change adds first; removing comes in a later release,** when no
   running version uses the old part. A column never changes its meaning.
   How to rename in steps: `adr-two-versions-side-by-side.md`.
3. **The old version leaves once its running work is done,** within a set time.
4. **Code never demands one exact database version.** Exceptions are written down.
5. **Long work can start again by itself,** never runs twice at once, repeats
   nothing that was finished, and stops after a set number of tries.
6. **A wait for running work has a limit.** Decided for DeltaSolv, proposed
   elsewhere. Don't add a wait to a release script without the CEO's yes.

**On the day a design is approved, answer:** what happens to work in flight
during a release? Can a customer be made, or a file be loaded, while one goes out?

**Two checks are decided and not built,** for the apps named in
`adr-two-versions-side-by-side.md`: a database change must work with the live
version, and a new server must still answer open pages and supported phones. An
exception is written down with its reason. In a `live` repo the CEO approves it,
in a `prelaunch` one a reader who didn't write it. Everything else here is
guidance.

## When something breaks after a release

**In `prelaunch`, repair it.** For a `live` product, an agent proposes steps 1
and 2 and the release brake; the CEO decides. (Decided: the switch
goes first. The rest is proposed.)

1. **Turn the feature's switch off.**
2. **Go back one release** if no switch covers the fault, then set the brake, or
   the next merge brings the fault back. How both work: `standards/release-train.md`.
3. **Repair it** in a normal pull request.

**Going back returns the program, never the data.** What people saved or deleted,
sent emails, database changes and infrastructure stay. Phones go back separately.
