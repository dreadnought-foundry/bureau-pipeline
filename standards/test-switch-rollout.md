# Test, switch and rollout standard: how a change is tested, turned on and taken back

A repo's stage (`standards/release-stage.md`) decides what applies. Every rule
here carries one of four words:

- **Decided:** the CEO decided it, and it's in force now. That doesn't mean a
  check holds it.
- **Planned:** the CEO decided it, and nothing is built behind it yet. Never
  write that it is checked.
- **Proposed:** the CEO hasn't decided it. Don't act as if it were a rule.
- **Guidance:** how we keep to a decision. It's in force too, and no check holds it.

Every rule stands here in full. The reasons are kept in a private record that nobody
needs for the work. This standard changes neither the merge gate nor the release
train. Those need the CEO's own yes. Version and build numbers have their own section
in `standards/release-stage.md`.

## Where it applies

- **Every repo follows this standard, except a repo the CEO has excepted.** In a
  `prelaunch` repo each rule is on from the day it is built. (Decided)
- **A `live` repo keeps every check it has.** (Decided)
- **In a `live` repo a new way of testing or releasing arrives switched off,** and the
  CEO turns it on. (Guidance)
- **What a machine does is built once, in the shared pipeline,** not separately in each
  repo. (Guidance)

## What runs when

| When | What runs | State |
|---|---|---|
| Pull request, `prelaunch` | The small run: the tests the change can reach, a short test of each critical area, style and build | Planned. Until then, what the repo runs today |
| Group of changes, `live` | Every test, before the group merges. Then the release goes to a few people first | Planned. Until then, what the repo runs today |
| `main`, every hour, `prelaunch` | Every test | Planned |
| `main`, every night, `prelaunch` | Every test | Decided. A repo where every test runs on each change and after each merge has the same result another way |
| `main`, every night, `live` | Every test | Decided, wherever pull requests narrow |
| `main`, every night | Harder tests: attacks on the critical areas | Planned. Integration tests: only where the CEO decided them for a repo |
| Every week | Old and doubled tests, switches past their day | Proposed |

- **A group of changes** is new: finished pull requests of a `live` repo that are
  tested together before they merge. It is not the `Batch closes:` batch, which a
  `live` repo never reads. How a group is made isn't decided. (Planned)
- **In a `prelaunch` repo a change may merge on the small run,** once that is built,
  unless the CEO has dropped the small run for that repo. (Planned) In a `live` repo
  it needs the CEO's own yes. (Decided)
- **A release takes only code that passed every test.** A repo where the CEO has
  decided otherwise keeps to this too, until that is built. (Guidance)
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

## Text changes

**Planned, except rules 1 and 2. The CEO decided all of it, and the pipeline doesn't
do it yet.** Until the pipeline does this by itself, every change gets the tests it
gets today. Nobody skips one. This is for `prelaunch` repos. A `live` repo keeps
every check it has. (Decided)

1. **What it is:** only words that people read and no program uses, such as labels,
   help pages, messages, What's new, documents and page text. (Decided) Anything a
   program reads makes the whole change an ordinary one: a status, a code, a link, a
   column name in an import file, the placeholder for a name or a number. (Guidance)
2. **One text change per repo per day.** It goes out at the end of the working day,
   or when it holds ten, whichever comes first. A wrong word that blocks somebody
   may go alone. Help for something that isn't live waits until it is. (Decided)
3. **Somebody who didn't write it reads it.** The technical writer reads the words,
   and somebody else reads the technical writer's own. Where a page's look changes,
   the design critic reads too. This takes the place of the full tests and the code
   review. (Planned)
4. **Machine check one: only text changed.** The changed files and lines decide, never
   a person. If the check isn't sure, the change is an ordinary one. The program for it
   is `scripts/text_only.py`. No repo uses it yet; each is connected by its own card.
   (Planned) It knows words, not meaning: a reader who sees that a text is about signing
   in, agreeing to something, people's data, a price, a limit, a role or safety says so
   in the record of the read, and the full tests run. (Guidance)
5. **Machine check two:** the project builds, and its pages open. (Planned)

**Tests first:** a What's new line and the record of a read each need a test written
first, as before. (Decided) Whether that changes in `prelaunch` repos isn't decided.
(Proposed)

## Practices

- **Only a step with a big impact on the infrastructure gets a practice,** a trial
  run on a copy before it is done for real. (Decided) Propose one, and the CEO
  decides. (Guidance)
- **Don't propose a practice for anything else.** Say on the card what was checked
  in its place. (Guidance)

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
for the CEO. (Decided) A replaced permission that holds no data no longer needs to
wait, but a release asks about it until that is built. (Planned)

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
6. **A wait for running work has a limit.** The CEO sets it for each repo,
   and the repo's release document names it. (Decided) Don't add a wait to a release
   script without the CEO's yes. (Decided)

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

## Not decided, not being built

- **A nightly practice of going back one release.** Under the rule on practices,
  nobody pursues it unless the CEO asks. (Guidance)
