# The untrusted-tags census — how an operator runs it

`scripts/untrusted_tags_census.py` (DRE-9851) takes the reading the untrusted-tags epic decides
on: the build pass rate and the cost per finished card for the cards first built in the 14 days
before the switch date, and for the cards first built in the 14 days from it. The switch is
`from` in `config/untrusted-tags.json` (DRE-9847). Every run of the six workflows a card passes
through says whether its tags were on, in one line its `Select model` step prints:

```
untrusted-tags: card=<DRE-N> state=<on|off>
```

The census reads those lines out of GitHub Actions job logs through your own `gh`, and each card's
state through `linear_ops.py state-of`. It calls no model and changes nothing, so
`model tokens spent by the census 0` in its output is literal. Report any session spend of your
own beside it. The script's docstring holds the rules. This page covers running it.

It is built on the effort-sweep census (`scripts/effort_sweep_census.py`,
`docs/effort-sweep-census.md`) and imports it: callers, shadow jobs, which log lines are read and
how a run's cost is read are exactly that census's. Read its sections "How the runs are found"
and "Which log lines are read" for the detail.

## When to run it

The before window is `from − 14` to `from − 1` and the after window is `from` to `from + 13`, both
Pacific dates. Run the census **no earlier than `from + 27`**, 14 days after the after window's
last day. A card first built on the window's last day needs that long to reach review, be fixed
and finish, and a card still open on the day you count is counted unfinished.

## 1. Sign `gh` in to every owner the repo map names

The census reads every repository in `config/repo-map.json`. Today that is three owners:
`dreadnought-foundry`, `EveryBite` and `DeltaSolv`. For each repository it reads the workflow
directory and each file in it (needs Contents: read), the runs of each caller it finds there, and
each run's job log with `gh run view <id> --repo <owner>/<repo> --log` (both need Actions: read).

Sign in with an account that reaches all three owners, then check one repository for each owner:

```sh
gh auth login
gh auth status
python3 -c 'import json; m = json.load(open("config/repo-map.json")); seen = {}
for full in m.values(): seen.setdefault(full.split("/")[0], full)
print("\n".join(seen.values()))' |
while read -r repo; do
    gh api "repos/$repo/contents/.github/workflows" --jq 'length' >/dev/null \
        && gh api "repos/$repo/actions/runs?per_page=1" --jq '.total_count' >/dev/null \
        && echo "ok $repo" || echo "CANNOT READ $repo"
done
```

Every line must read `ok`. A repository `gh` cannot read is counted in `unresolved` and its cards
are missing from every figure, which can look like a real answer.

## 2. Give it the Linear key and PyYAML

Each card in an arm is looked up with `python3 scripts/linear_ops.py state-of <card>`, which reads
Linear with `LINEAR_API_KEY`. Export a key that can read the DRE team:

```sh
export LINEAR_API_KEY=<a key that reads the DRE team>
python3 scripts/linear_ops.py state-of DRE-9851   # prints a state name, such as Done
```

A card whose state cannot be read stops the census with exit 2 and no summary line, because a
missing key would otherwise make every card read as unfinished. The census reads the workflow
files with PyYAML: if `python3 -c 'import yaml'` fails, run `pip install -r requirements-dev.txt`.

## 3. Count

```sh
python3 scripts/untrusted_tags_census.py count
# another date than the switch's, or a gh that is not first on PATH:
python3 scripts/untrusted_tags_census.py count --from YYYY-MM-DD --gh /path/to/gh
```

With no `--from`, the date is read from `config/untrusted-tags.json`. While it is
`{"from": null}` the census exits 2 and says no date is declared; when the file is missing it exits
2 and says the file is absent. The runs read are the ones
created from the before window's first day up to today in Pacific time, so the fix, critic,
medic, verifier and proof runs on a card still in review when the after window closed are counted
too. Agent Task runs are read from 14 days earlier still, so a card first built just before the
before window opened is seen to have been, and is in neither arm. That lookback is the limit:
Agent Task runs are listed from `from − 28` only, so a card whose true first build predates that
and is rebuilt inside a window is placed in an arm as if it were new. Runs are listed one Pacific day
at a time, so expect a few `gh` calls for each repository, caller and day, then one for each run.

The script exits 2 and prints no summary when there is no date, when the switch file is
malformed, when the repo map cannot be read, when `gh` cannot be run at all, or when a card's
state cannot be read.

## 4. Read the output

Each item is one line, in this order:

```
untrusted-tags-census: from <date> · before <first>..<last> · after <first>..<last> · runs read <n> · unresolved <n> · cost unknown <n> · mismatched <n> · model tokens spent by the census 0
untrusted-tags-arm: arm=before cards=<n> finished=<n> open=<n> pass_rate=<pct> cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx> cost_unknown=<n> days_to_census=<min>..<max>
untrusted-tags-arm: arm=after cards=<n> finished=<n> open=<n> pass_rate=<pct> cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx> cost_unknown=<n> days_to_census=<min>..<max>
untrusted-tags-effort: steady=<yes|no> pairs=<n> moved=<agent>/<model>:<level>|<level>,… or none
untrusted-tags-callers: <owner>/<repo> agent-task.yml=<caller files or none> agent-fix.yml=<…> medic.yml=<…> verify.yml=<…> proof-task.yml=<…> qa-review.yml=<…> shadow=<shadow caller files or none>
```

### Which cards are in an arm

A card's runs are the runs carrying an `untrusted-tags: card=<that card>` line. A card is in an arm
only through its **first Agent Task run**: the earliest run of an `agent-task.yml` caller that
carries its line. It is in `before` when that run was created in the before window with
`state=off`, and in `after` when it was created in the after window with `state=on`. A fix,
critic or medic run never puts a card in an arm, and every run on an arm's card counts toward its
cost.

### The summary line

* `from`, `before` and `after` are the switch date and the two windows, Pacific dates, both ends
  inclusive.
* `runs read` counts every run whose log was read, whether or not it carried a tags line.
* `unresolved` counts each thing that could not be read: a repository, a workflow file, a run log,
  a run's creation time, a repository where no file calls any of the six, a day for which GitHub
  answered 1,000 runs, or a counted run with no `effort-level:` line. Each is named on stderr.
  Any `unresolved` above 0 means the figures are incomplete.
* `cost unknown` counts RUNS whose cost could not be read: a session that printed no
  `total_cost_usd`, or printed fewer results than sessions.
* `mismatched` counts the cards whose first Agent Task run fell in a window with the other
  state: `state=on` in the before window, or `state=off` in the after window. That happens when a
  repository's `stable` reached the switch late. Those cards are in no arm. A large count means
  the switch did not land fleet-wide on `from`, and the reading should say so.
* `model tokens spent by the census` is always 0.

### The two arm lines

* `cards` is the cards in the arm. `finished` is the ones in `Done`. `open` is the ones in any state
  other than `Done`, `Canceled` or `Duplicate`, so `cards − finished − open` is the canceled and
  duplicate ones.
* `pass_rate` is `finished / cards`. That is the epic's build pass rate.
* `cost_per_finished` is the dollars of every run, all six workflows, on the arm's finished cards
  whose cost is known, divided by those cards. That is the epic's token cost per finished card.
* `fix_runs_per_finished` is the runs of an `agent-fix.yml` caller on the arm's finished cards,
  divided by every finished card. It is the quality figure beside the cost.
* `cost_unknown` counts the arm's finished cards left out of `cost_per_finished` because one of
  their runs' cost is unknown. A card left out is never counted at zero.
* `days_to_census` is `<min>..<max>`: over the arm's cards, the Pacific days from each card's
  first Agent Task run to the day you ran the census. It prints `n/a` for an arm with no cards.

A figure with nothing to divide by prints `n/a`.

Both arms are counted on the same day, so the before arm's cards have had longer to finish — at
`from + 27`, 28 to 41 days against 14 to 27. An unfinished card counts in `cards` but not in
`finished`, so that alone lifts the before arm's `pass_rate`. Compare the two `days_to_census`
spans before you read a gap: a `pass_rate` gap no larger than what those extra days could buy is
not evidence of the tags' effect. Say so beside the figures.

### The effort line

The tags are judged with effort held steady, and that is read off the runs, never off a file.
Every counted run — a run of a card in either arm, created inside either window — logs
`model_fallback.py`'s `effort-level: agent=… group=… model=… level=… source=…` line in its
`Select model` step.

* `pairs` counts the distinct `(agent, model)` pairs those lines name, across both windows.
* `moved` lists each pair that ran at more than one level, as `<agent>/<model>:<level>|<level>`,
  levels in the order they were first seen, or `none`.
* `steady` is `yes` exactly when `moved` is `none`.

A `steady=no` line means the two arms were not run at the same effort, so the pass rates cannot
be read as the tags' effect alone. Say so beside the figures, and name the pairs `moved` lists. A
commit that touches `config/models.yaml` without moving a counted run's level, such as a
planner-only change, leaves the line steady; a level moved from the console with no commit does
not.

### The callers lines

One `untrusted-tags-callers` line per repository, in the effort census's callers format: the
caller files the census found for each of the six reusables, and the shadow callers it never
read. Check that each repository names its `agent-task.yml` caller — a repository with
`agent-task.yml=none` contributes no card to either arm.

## Post the result

Post the output, summary line first, on the operator card that asked for the reading. It holds
card ids, dollars, model ids and workflow file names, and nothing from any agent's transcript.
