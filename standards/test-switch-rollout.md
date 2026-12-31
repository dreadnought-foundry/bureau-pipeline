# Test, switch and rollout standard: how a change is tested, turned on and taken back

A repo's stage (`standards/release-stage.md`) decides what applies. Every rule
here carries one of four words:

- **Decided:** the CEO decided it, and it's in force now. That doesn't mean a
  check holds it.
- **Planned:** the CEO decided it, and nothing is built behind it yet. Never
  write that it is checked.
- **Proposed:** the CEO hasn't decided it. Don't act as if it were a rule.
- **Guidance:** how we keep to a decision. It's in force too, and no check holds it.

The reasons are in agent-bureau's decision records `adr-test-switch-and-roll-out.md`
and `adr-two-versions-side-by-side.md`, called "the decision record" below. This
standard changes neither the merge gate nor the release train. Those need the
CEO's own yes.

## What runs when

| When | What runs | State |
|---|---|---|
| Pull request, `prelaunch` | The small run: the tests the change can reach, a short test of each critical area, style and build | Planned. Until then, every suite the change can reach |
| Group of changes, `live` | Every test, before the group merges. Then the release goes to a few people first | Planned. Until then, every suite the change can reach |
| `main`, every hour, `prelaunch` | Every test | Planned |
| `main`, every night | Every test | Decided, wherever pull requests narrow |
| `main`, every night | Harder tests: attacks on the critical areas | Planned. Integration tests: per repo, in the decision record |
| `main`, every night | The practice of going back one release | Proposed |
| Every week | Old and doubled tests, switches past their day | Proposed |

- **A group of changes** is new: finished pull requests of a `live` repo that are
  tested together before they merge. It is not the `Batch closes:` batch, which a
  `live` repo never reads. How a group is made isn't decided. (Planned)
- **Merging on the small run** is decided per repo, in the decision record. Without
  an entry there, it needs the CEO's yes. (Decided)
- **Whether a release waits for every test** is decided per repo, in the decision
  record. Until that is built, nothing changes. (Planned)
- **Critical areas:** sign-in, permissions, the wall between customers' data,
  money, data saved or lost, release and going back, imports. (Proposed list)
- **How to narrow a run:** the five rules in `standards/engineering.md`, "CI:
  narrow per change, whole every night". (Decided)
- **For the small run also:** a changed file that is new, shared, or missing from
  the record of which test runs which code runs everything. Tests that guard the
  repo's own files always run. (Planned)
- **Never switch a test off quietly.** (Decided) Give the reason for a removed
  test in the pull request. (Proposed)
- **A faster way** for a failure in a `live` product, or for a change the CEO
  calls urgent, isn't written yet. (Planned)

## Switches

- **`prelaunch`:** new features ship switched on, in every repo except this one,
  bureau-pipeline. (Decided)
- **Three kinds of switch always start off:** one that lets something be deleted
  for good, sends messages to people or charges money. (Decided)
- **`live`:** every new feature ships switched off and is turned on in stages.
  (Decided) The stages: off, our own company, a named group of companies,
  everyone. (Proposed)
- **In a `live` repo, and for the three kinds everywhere, the CEO turns the feature
  on.** (Decided) An agent never does. (Guidance) An agent may propose the next
  step. (Proposed) Who besides the CEO may turn one off
  isn't decided; until it is, an agent doesn't. (Guidance)
- **If the repo has no switches,** say so on the card. (Guidance)
- **When you add a switch,** test the feature on, off, and turned off while
  somebody uses it. Decide and test what happens to work saved on a phone and
  not sent yet. File the card that removes the switch, with an owner and a day.
  (Proposed)
- **Two weeks after everyone has the feature, the switch leaves the code,** with
  its "off" part and that part's tests. (Decided) One that isn't for a rollout
  may stay, with a written reason and a day to look again. (Proposed)
- **Never behind a switch:** sign-in, permissions, the firewall, a database
  change, how money or hours are worked out, a phone change that needs a new
  build, and a repair to something people already use. (Proposed)

## A release never blocks work

The version people use and the next one run side by side on one database. **No
release waits for a person because people are working.** A release that would
destroy data, or a non-routine infrastructure delete or replacement, still waits
for the CEO. (Decided)

1. **New copies start before old ones stop.** If the new ones fail, the old stay.
   (Decided)
2. **A database change adds first; removing comes in a later release,** when no
   running version uses the old part. (Decided; a check comes to each repo, see
   below) A column never changes its meaning. (Guidance)
3. **The old version leaves once its running work is done.** (Decided) Give that
   work a longest time. (Guidance)
4. **Code never demands one exact database version.** Exceptions are written down.
   (Guidance)
5. **Long work can start again by itself,** never runs twice at once, repeats
   nothing that was finished, and stops after a set number of tries. (Guidance)
6. **A wait for running work has a limit.** It is decided per repo, in the decision
   record, and not built yet. (Planned) Don't add a wait to a release script
   without the CEO's yes. (Decided)

**On the day a design is approved, answer:** what happens to work in flight
during a release? Can a customer be made, or a file be loaded, while one goes
out? (Guidance)

**Two checks come to each repo in a change of its own:** a database change must
work with the live version, and a new server must still answer open pages and
supported phones. An exception is written down with its reason. In a `live` repo
the CEO approves it, in a `prelaunch` one a reader who didn't write it. (Planned)

## When something breaks after a release

- **In `prelaunch`, fix forward:** go straight to step 3. (Proposed)
- **In a `live` product, the switch goes first.** (Decided) An agent proposes
  steps 1 and 2 and the release brake, and the CEO decides. (Proposed) Until that's
  decided, an agent does none of the three by itself. (Guidance)

1. **Turn the feature's switch off.** (Decided)
2. **Go back one release** if no switch covers the fault, then set the brake, or
   the next merge brings the fault back. How both work:
   `standards/release-train.md`. (Proposed)
3. **Repair it** in a normal pull request. (Decided)

**Not a rule:** going back returns the program, never the data. What people saved
or deleted, sent emails, database changes and infrastructure stay. Phones go back
separately.
