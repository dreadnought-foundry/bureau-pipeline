# The effort-sweep census — how an operator runs it

`scripts/effort_sweep_census.py` (DRE-9759, epic DRE-9621) turns the effort sweep into the
numbers the CEO decides on. For each swept group, at `held` and at `swept`, it reports how many
cards finished and what a finished card cost. It reads GitHub Actions job logs through your own
`gh` and each card's state through `linear_ops.py state-of`. It calls no model and changes nothing,
so `model tokens spent by the census 0` in its output is literal. Report any session spend of
your own beside it. The script's docstring holds the rules. This page covers running it.

Run it once the window has closed, as the early-stop census was run under DRE-9617
(`docs/early-stop-census.md`).

## 1. Sign `gh` in to every owner the repo map names

The census reads every repository in `config/repo-map.json`. Today that is three owners:
`dreadnought-foundry`, `EveryBite` and `DeltaSolv`. For each repository it reads three things:

* the workflow directory, `gh api repos/<owner>/<repo>/contents/.github/workflows`, and each file
  in it (needs Contents: read);
* the runs of each stub it finds there, `gh api repos/<owner>/<repo>/actions/workflows/<file>/runs`
  (needs Actions: read);
* each run's job log, `gh run view <id> --repo <owner>/<repo> --log` (needs Actions: read).

Sign in with an account that reaches all three owners:

```sh
gh auth login
gh auth status
```

## 2. Check that `gh` reaches each owner

A repository `gh` cannot read is counted in `unresolved` and named on stderr, and its cards are
missing from every figure. That can look like a real answer, so check one repository for each
owner first, the workflow directory included:

```sh
python3 -c 'import json; m = json.load(open("config/repo-map.json")); seen = {}
for full in m.values(): seen.setdefault(full.split("/")[0], full)
print("\n".join(seen.values()))' |
while read -r repo; do
    gh api "repos/$repo/contents/.github/workflows" --jq 'length' >/dev/null \
        && gh api "repos/$repo/actions/runs?per_page=1" --jq '.total_count' >/dev/null \
        && echo "ok $repo" || echo "CANNOT READ $repo"
done
```

Every line must read `ok`. A `CANNOT READ` line means you sign `gh` in to an account that reaches
that owner before you count.

## 3. Give it the Linear key and PyYAML

Each card in a cohort is looked up with `python3 scripts/linear_ops.py state-of <card>`, which
reads Linear with `LINEAR_API_KEY`. Export a key that can read the DRE team:

```sh
export LINEAR_API_KEY=<a key that reads the DRE team>
python3 scripts/linear_ops.py state-of DRE-9759   # prints a state name, such as Done
```

A card whose state cannot be read stops the census with exit 2 and no summary line, because a
missing key would otherwise make every card read as unfinished.

The census reads the workflow files with PyYAML. If `python3 -c 'import yaml'` fails, run
`pip install -r requirements-dev.txt`.

## 4. Count

```sh
python3 scripts/effort_sweep_census.py count
# a window other than the declaration's, or a gh that is not first on PATH:
python3 scripts/effort_sweep_census.py count --from YYYY-MM-DD --until YYYY-MM-DD --gh /path/to/gh
```

With no `--from` and `--until`, the window is read from `config/effort-sweep.json` through
`effort_sweep.load`. The runs read are the ones created from `from` up to today in Pacific time,
so the fix, critic, medic and verifier runs on a card that was still in review when the window
closed are counted too. The census lists runs one Pacific day at a time, so a long window takes a
while. Expect a few `gh` calls for each repository, caller and day, then one for each run.

The script exits 2 and prints no summary when there is no window (no declaration and no dates), when
the repo map cannot be read, when `gh` cannot be run at all, or when a card's state cannot be
read.

## 5. Read the output

The first line is the summary, then eight cohort lines (`workhorse`, `medic`, `verifier`, `proof`,
each `held` then `swept`), then one callers line for each repository:

```
effort-sweep-census: window <from>..<until> · runs read <n> · cards <n> · unresolved <n> · cost unknown <n> · medic only <n> · first open line <YYYY-MM-DD or none> · model tokens spent by the census 0
effort-sweep-cohort: <cohort> arm=<held|swept> level=<level> cards=<n> finished=<n> finish_rate=<pct> cohort_cost_per_finished=$<x.xx> card_cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx> runs_after_until=<n> cost_unknown=<n>
effort-sweep-callers: <owner>/<repo> agent-task.yml=<caller files or none> agent-fix.yml=<…> medic.yml=<…> verify.yml=<…> proof-task.yml=<…> qa-review.yml=<…> shadow=<shadow caller files or none>
```

* `cards` is the cards with a `window=open` sweep line for that cohort and arm. `finished` is
  the ones in `Done`. Every other state, `Canceled` included, is not finished.
* `card_cost_per_finished` is what the epic judges on. It is the cost of every run on the finished
  cards, all six workflows and every cohort, divided by those cards.
  `cohort_cost_per_finished` counts only that cohort's own runs. A critic run counts in the first
  figure and never in the second, because the critic is never swept.
* `fix_runs_per_finished` is the quality figure beside the cost.
* `runs_after_until` is the cohort's runs on finished cards made after `until`. Those ran at the
  group's own level whatever the card's arm, so on a `swept` line it is how much of the comparison
  was spent at `high`.
* `cost unknown` on the summary counts runs whose cost could not be read. On a cohort line,
  `cost_unknown` counts that cohort's finished cards left out of both cost figures because of
  such a run. A card left out is never counted at zero: both cost figures divide by the finished
  cards whose cost is known. A figure with nothing to divide by prints `n/a`.
* `medic only` counts the ids whose `window=open` lines all come from medic runs. That is an epic
  whose plan run failed, or a card that failed only in a workflow outside the six. Those ids are in
  no cohort and no figure.
* `first open line` is the Pacific date of the earliest run carrying a `window=open` line. When it
  is later than `from`, the sweep started late in practice, and the reading should say so.
  `first open line none` with `cards 0` means no run printed a sweep line at all, so the figures
  are not "the sweep found nothing": nothing was swept, or no stub passes `--card` to
  `model_fallback.py select` yet.
* `unresolved` counts each thing that could not be read: a repository, a workflow file, a run log,
  a run's creation time (its log is then never fetched), a repository where no file calls any of the six, or a day for which GitHub answered 1,000 runs,
  the most a date-filtered run list gives. Each one is named on stderr. Any `unresolved` above 0
  means the figures are incomplete.

## How the runs are found

Every repository runs the six reusable workflows (`agent-task.yml`, `agent-fix.yml`, `medic.yml`,
`verify.yml`, `proof-task.yml`, `qa-review.yml`) through stubs of its own, named as it likes.
bureau-pipeline's build stub is not named like a product repository's, for example. So the census
holds no stub name. It reads each repository's `.github/workflows/` and takes as a caller every
file with a job whose `uses:` names one of the six as
`dreadnought-foundry/bureau-pipeline/.github/workflows/<reusable>@<ref>`, at any ref. The callers
lines show what it found. On bureau-pipeline today the line reads, after the repository name:

```
agent-task.yml=self-agent-task.yml agent-fix.yml=self-agent-fix.yml medic.yml=self-medic.yml verify.yml=none proof-task.yml=self-proof-task.yml qa-review.yml=pr-review.yml shadow=self-proof-shadow.yml,shadow-replay.yml
```

Which of the six a run ran is read off its caller file, not off the job that ran. A run of a file
whose jobs call two of the six counts as a run of both: a run of a file calling `agent-fix.yml` and
another reusable counts in `fix_runs_per_finished`, and an id whose open lines come from a file
calling `medic.yml` and another reusable is not `medic only`. Such a file is named under each
reusable it calls on the callers line, so look there for a file named twice.

A shadow replay is never counted. A job calling one of the six whose `with:` sets `shadow` to
anything but a literal `false` makes its file a shadow caller, and a shadow caller's runs are
never listed or read. Inside a run that is read, a job whose name contains `bureau-shadow:` (the
name proof-task gives its job in shadow mode) is skipped, its lines and its cost with it.

## Which log lines are read

`gh run view --log` prints each line as `<job>`, `<step>` and `<timestamp> <text>`, separated by
tabs. A card's text reaches a job log in two places, and neither is read:

* **A step's `env:` echo.** The continuation lines of a multi-line value, such as a card
  description, carry no timestamp, and only lines that carry their timestamp are read.
* **The Claude Code action's prompt echo.** The action prints its whole prompt, the card's text
  inside it, as `Context prompt: …`, with a timestamp on every line and the text at column 0. So in
  each job every line from a `Context prompt:` line up to the action's
  `Running Claude with prompt from file:` line is skipped. Nothing the run printed is lost: the
  sweep line is printed by the earlier `Select model` step, and the action's records come after
  that line. When the action failed before handing the prompt over, that line never comes, and the
  rest of the job is skipped: its records go unread and the run is counted as `cost unknown`. A
  runner `##[` line does not end the skip, because a card quoting a failing run carries one too.
* **And the card-text fence, inside that echo or anywhere else.** Every line between `===== BEGIN UNTRUSTED CARD TEXT =====` and
  `===== END UNTRUSTED CARD TEXT =====` is skipped, wherever in a job the two appear, and a fence
  left open is skipped to the end of its job. A card cannot print either line bare:
  `scripts/sanitize_untrusted.py` prefixes `[defanged] ` to any card line naming them. So no quote
  inside the fence, a quoted `Running Claude with prompt from file:` line included, ends a skip.

What could still be read is card text a workflow puts into a prompt outside that fence, which the
untrusted-content standard forbids: a `Running Claude with prompt from file:` line quoted there
would end the prompt-echo skip early.

* **The sweep line**, `effort-sweep: card=<DRE-N> cohort=<…> arm=<…> level=<…> model=<…>
  window=<open|closed>`, matched whole. The prefix is imported as `effort_sweep.SWEEP_TAG`.
* **The cost** comes from the Claude Code action's own result record, which the action prints to
  the job log as pretty-printed JSON. Each session prints an init record (`"type": "system"`,
  `"subtype": "init"`) and, when it reports, a result record (`"type": "result"`) holding
  `"total_cost_usd": <dollars>`. The census reads that quoted-key line, one for each session, and
  adds them. A run with a continuation or a second rung has several. A re-run's attempts are all
  read and added.

The quoted-key line was confirmed on real bureau-pipeline runs on 2026-12-08: a build
(`agent-task.yml`, run 47945770129, `"total_cost_usd": 2.7309…`), a fix (`agent-fix.yml`, run
47948401651), a medic (`medic.yml`, run 47952975103), a proof (`proof-task.yml`, run 47886718238)
and a critic (`qa-review.yml`, run 47951275506). bureau-pipeline has no live `verify.yml` caller
to sample, but the record is printed by the same vendor action in all six, so its shape does not
depend on the stub's name. `scripts/execution_result.py` (`  total_cost_usd: <n>`, unquoted) and
`scripts/death_receipt.py` (`Run death: … · $<n>`) print the same number again on some paths.
The census does not read them, because reading them as well would count a session twice.

A run's cost is **unknown** when a result record has no number, when it printed fewer result
records than sessions (a session that died before it reported), or when it printed none at all.
Such a run counts in `cost unknown`, and its card is left out of every cost figure.

## Post the result

Post the output, summary line first, on the operator card that asked for the census. It holds
card ids, dollars and workflow file names, and nothing from any agent's transcript.
