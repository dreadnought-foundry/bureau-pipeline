# Release-stage standard — `prelaunch` or `live`, and who decides

Every fleet repo has a stage. It decides how hard the gate holds a pull
request before it merges. The CEO decided this on 2026-12-14, in his words:
"If it's not in production we should be running it hot and fast" (epic
DRE-10702). This standard says what each stage means. `scripts/release_stage.py`
is the one reader of it, and the gate, the review, the repair rail and the
console read the stage through that reader, never on their own.

## The two stages

- **`prelaunch`** — no customers yet. The gate merges on a green build and the
  review comes after.
- **`live`** — today's gate, unchanged. A repo with no mark is live by default.

## Where the mark lives

The mark is a top-level `stage` field in the repo's
`.github/bureau/release.json`, the file the release train already reads,
beside `stage_decisions`, the CEO's recorded decisions, oldest first:

```json
"stage": "prelaunch",
"stage_decisions": [
  {"stage": "prelaunch", "decided_at": "2026-12-14T08:30:00-08:00", "decided_by": "CEO",
   "words": "If it's not in production we should be running it hot and fast", "source": "DRE-10702"}
]
```

Each decision carries all five keys: `stage`, `decided_at` (ISO-8601 with an
offset), `decided_by`, `words` (his words, quoted) and `source` (the Linear
card the decision is recorded on). `decided_by` is exactly `"CEO"`.

The stage is read from the repo's default branch, never from a pull request's
head, so a pull request cannot mark its own repo.

## The effective stage

A repo is `prelaunch` only when the file parses as a JSON object, `stage` is
exactly `"prelaunch"`, and the LAST entry of `stage_decisions` is well-formed,
says `"prelaunch"` and was decided by `"CEO"`. Everything else reads `live`:
no file, JSON that does not parse, no `stage`, any other value or type, a
`prelaunch` mark with no decisions, a last decision that disagrees or is
malformed, or a read that failed. Every doubt reads `live`, the full gate.

## What `prelaunch` changes

- **The gate merges on a green required build.** It does not wait for the
  critic to finish.
- **A serious fault holds** (DRE-13702; the CEO, 2026-12-24: "Wait only for a
  serious fault"). The critic's request for changes says `serious:yes` or
  `serious:no` right after its cause. Serious means a security gap, lost or
  wrong data, one company seeing another's data, a broken main flow, or a
  database step that cannot be undone. So is any fault that could make an
  allergen answer, a "free from" claim or a nutrition number wrong, or that
  touches a wall between customers. `serious:yes`, a missing word and a
  word nobody can read hold until a newer verdict replaces that one. So do a
  crashed review and a pull request too large to review, by their red check.
  With `serious:no` nothing waits and no fix run starts. The word is posted
  only on an ordinary `agent/` branch that leaves
  `.github/bureau/release.json` alone (`scripts/serious_word.py`).
- **A project can have its changes wait for the review, except in folders it
  opens.** It sets `"review_first_except": ["docs/"]` in its
  `.github/bureau/merge-recheck.json`, each folder from the repo's root and with
  a slash at the end. From then on a change merges on green only when every path
  it touches is inside an open folder, upper and lower case included, and a
  moved file counts at its old and its new path. Every other change needs the
  critic's APPROVE for its version, as in a `live` repo, and a request for
  changes on it carries no `serious:` word, so the fix run starts. An empty list
  opens nothing. A new folder, or one misspelled in the list, waits. So does a
  change to that settings file, the one that switches this on included, a list
  that is not in this form, and a change whose files cannot all be read. When
  the setting's own name is misspelled, every change waits. The
  list is read from the default branch. A project without the setting merges as
  before.
  Beside the list it can say what it accepts. `"approve"` is what it gets
  without the word. With `"review_first_accepts": "no serious fault"`, a
  finished review of that very version that says `serious:no` is enough as well:
  the change merges, and the findings become a card. A missing review, one of an
  earlier version, `serious:yes` and a missing word still wait. A change to the
  settings file needs the APPROVE either way.
  Under either word the review also has to say that it read every file, with
  `files-not-read: none` on a line of its own (`briefs/critic.md`). Without that
  line it counts as unfinished, and the change waits.
  The price: a `repair/` of a red `main` waits for its review as well, and until
  it merges the red `main` holds every other change in the project.
- **A Verifier FAIL of the head still holds.** The gate never merges past a
  Verifier verdict for the head it would merge that does not pass. A Verifier
  verdict for an earlier head, or none, is not waited for: the Verifier checks
  a head after the critic approves it.
- **The critic still reviews every pull request**, often after the merge. The
  findings of a merged one become one follow-up card that blocks nothing.
- **CI runs only the suites a pull request's paths can reach**, keeping the
  cross-checks where one area's files gate another's.
- **Tests and switches by stage:** `standards/test-switch-rollout.md`.
- **A red `main` names the merge that broke it and its author.**
- **While `main` is red and its repair is in flight, the gate merges the
  repair and nothing else**, so the repair lands before any other change
  does. Once the hold lifts, the sweep sends every pull request it held back
  to the gate, and agents keep building throughout.
- **"Red" counts only the checks the commit itself triggered**, never a
  scheduled or dispatched run attached to `main`'s head.
- **A repair is in flight** while Red-Main Repair's run at `main`'s head is
  unfinished, or while our own pull request for that head commit is open. An
  open repair pull request keeps the hold until it merges or is closed, even
  if it has stalled, because Red-Main Repair sends no other repair while one
  is open. A stalled one is in the ordinary fix lane, whose spent budget holds
  it for a person, and every held pull request names it. A repair pull
  request left open for an earlier commit holds nothing.
- **When no repair is in flight, nothing is held.** The repair card and the
  console's alert hand that `main` to a person, as today. That happens when
  Red-Main Repair backed off, spent its two attempts, or its agent paused for
  a person, an exit that opens no pull request. It also happens when the
  failing workflow is one Red-Main Repair does not repair.
- **One pull request may close a batch of cards.** Its body may carry one
  `Batch closes:` line, bold or not, naming the other cards it delivers:
  `**Batch closes:** DRE-101, DRE-102`. After the colon it holds card ids and
  nothing else, at most 12 of them, and it is read outside fenced code only.
  When the pull request merges, each named card closes the way the branch's
  own card does, with the same merge comment. A named card in any lane but
  the queue or a planning lane before Green Light stays open: a person
  building it by hand, a build or review of its own, a decision waiting on
  the CEO, or a card in Triage. So does an epic, a `PROOF:` card, a card
  labeled for another repository, and a card the merge would not close on its
  own branch, such as a `no-code` or `DEMO:` card. A line that names more than
  12 cards, holds anything but ids, or appears twice is refused and closes
  nothing beyond the branch's own card, and the refusal is commented on that
  card. Check the line before the pull request opens:
  `python3 .bureau-pipeline/scripts/batch_cards.py check --body-file <file>`
  exits 1 and says why when it would be refused. A `live` repository never
  reads the line. `scripts/batch_cards.py` is its one reader (DRE-10829).
  The sweep's Urgent fast path reads the same line on an open card's
  description, through the same reader (DRE-10831): an Intake card named
  there by an open card labeled for the same repository stays in Intake, for
  the batch's pull request to close, and is not built a second time. That
  hold reads no stage, so every repository's sweep gives the same answer.
  The card-quality section says when a card carries the line (DRE-10830);
  until a card does, the hold finds nothing.

## What holds in both stages

- Tests first.
- No secrets in git.
- Every customer's data walled off, row-level security included.
- No agent migrates a live database or deploys.

## Version and build numbers

**The version says which goal is reached. The build counts the releases.** The
CEO decided on 2026-12-31, for every project in both stages: a release changes
only the build, a version is a goal the CEO sets, the hex is on the release,
`0.x` comes before the MVP, and the MVP is `1.0`. Decided the same day: an app
shows only the version, the rest opens from it, and a phone app shows our own
number too. The decision is recorded on DRE-15386, in agent-bureau's
`architecture/decisions/adr-version-and-build-numbers.md`. The rest is how that
is applied (DRE-15387). In this section "build" is that number, never a green
build in CI.

Lines marked "Proposal" have not been put to the CEO yet. **Nobody follows one
until the CEO has answered.** Until then a website, a library and the number in
the phone's store stay as they are today, also where a line below says
otherwise. A card that can't be built without the answer asks for it.

Every release has one full line: `1.4 (build 12 · 0a1b2c3d)`. It stands whole
where nothing can be tapped. An app shows only the version, `1.4`, and the rest
opens from it.

- **Version, `1.4`.** The last goal in the plan that was finished and released.
  Only the CEO changes it, through the plan. No agent and no release program
  raises, lowers or picks a version. It is written in the project's own files,
  and the app shows it from there. A pull request that changes it names the card
  the CEO's decision is recorded on.
- **Build, `12`.** The release script gives each new release that people get a
  higher build than any release before it, also at a new version. A failed
  release may leave a gap, and a number is never used twice. The count goes on
  from a start that DRE-15386's record writes down for each product, never below
  what people have already seen. An app that a server delivers reads it from
  `build` on `GET /health` (`standards/architecture.md`, "The release time on
  `/health`"). A phone app shows the build written into the release it runs. A
  repair or a small feature is a build, never a new version.
- **Hex, `0a1b2c3d`.** The first eight characters of the commit that is running.
- **Where.** The full line is the first line of the notes on the release's
  GitHub page, and it stands on top of the release post. An app's corner shows
  the version alone. Pointing at it or tapping it opens a small box with the
  build, the hex and the release time (`standards/design.md`, "The account
  block").
- **In a phone app** the version stands in Settings, under "About this app". A
  tap opens a screen titled `Version 1.4` with five rows: Build, Commit,
  Released, Store version and Update. "Store version" is the store's own number
  and may differ from ours. "Update" names the update that was sent straight to
  the phone. A row with nothing known is left out.
- **Only a part nobody can read is left out.** It is never guessed, and the
  other parts stay. The full line then reads `1.4 (0a1b2c3d)` with no build,
  `1.4 (build 12)` with no hex, and `build 12 · 0a1b2c3d` with no version. The
  release's tag never stands in for the version. A copy on a developer's own
  machine says `local copy` in place of the version, and shows no build. Its box
  shows the hex if it's known.
- **After going back to an older release,** people see that release's own
  version, build and hex, each where it's known. The next new release takes the
  highest build ever given, plus one.
- **Only the next goal and the MVP have a number in a plan.** The MVP is always
  `1.0`, also when it isn't next, and the goals before it count `0.x`. Every
  other later goal has a name and a place in the order. It gets its number from
  the CEO when it is next. So moving a goal renumbers nothing.
- **A product that shows a higher number before its MVP is renumbered once.** It
  waits for two things, both open in DRE-15386's record: the answer on whether
  the phone stores take a lower version, and the CEO's go. The build goes on
  counting that day. A product with customers that the CEO hasn't decided on
  keeps its number and its line.
- **The number in the phone's store. Proposal:** a store may want a higher
  version for each store release. A second one for the same goal adds a third
  number, `1.0.1`, and the CEO's yes to that store release covers it. An update
  sent straight to phones changes only the build. The store's internal number is
  separate and always rises.
- **Websites. Proposal:** visitors see no number. The release notes and the post
  carry the line.
- **Libraries. Proposal:** code that other code depends on keeps three-part
  numbers (https://semver.org/), with the hex on the release. Its maintainers set
  them by that rule.
- **Release titles and tags keep their own numbering.** Tags that exist are never
  renamed, and a tag's last number is not always the build. Tags never go down
  with the shown version: some tools find the newest release by the tag's number.

An app that still shows an older line keeps it until its own card changes it.
That gap is not a finding on an unrelated pull request.

## Who changes the mark

Only the CEO, by a recorded decision.

A pull request that changes `stage` or `stage_decisions` is always gated as
`live`, whatever the repo's stage. It needs the critic's approval like any
`live` pull request. The gate merges it only when the decision check reads
`verified` for its new last decision: the CEO's words found on the card its
`source` names, either in a comment the console signed as his, or in the
description of an epic he approved by moving it to `In Progress` from his own
Linear user. Nothing else counts. A console Approve on the epic's thread
never does, because the console posts it unsigned, as the same Linear user
every agent posts as (the CEO's ruling of 2026-12-18: only his signed answer
counts). The recorded words must be at least 40 characters and 6 words long,
and are matched as whole words, so a short quote cannot match almost anything
he ever wrote. The check is a machine reading the gate makes
(`python3 scripts/release_stage.py verify-decision`). The critic reviews the
change as code and does not judge the decision, because it holds no Linear key
and cannot read either source.

Every change is announced by the gate when it merges.

## `live`

`live` is today's gate, unchanged: green checks and the critic's approval
before the merge. Planned: every test on a group of changes, which is not the
`Batch closes:` batch, before the group merges. See
`standards/test-switch-rollout.md`.
