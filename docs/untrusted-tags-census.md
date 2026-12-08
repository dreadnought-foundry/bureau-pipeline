# The untrusted-tags census — how an operator runs it

`scripts/untrusted_tags_census.py` (DRE-9931, epic DRE-9851) takes the epic's reading. The
untrusted-tags switch (`config/untrusted-tags.json`, read by `scripts/untrusted_tags.py`) turns
the tagged card-text fence on from one Pacific date, `from`. The census compares the cards first
built in the 14 days before `from` with the cards first built in the 14 days from it. For each
side it reports the build pass rate and the cost per finished card. It reads GitHub Actions job
logs through your own `gh` and each card's state through `linear_ops.py state-of`. It calls no
model and changes nothing, so `model tokens spent by the census 0` in its output is literal.
Report any session spend of your own beside it. The script's docstring holds the rules. This page
covers running it.

It reuses the effort-sweep census (`scripts/effort_sweep_census.py`, `docs/effort-sweep-census.md`)
by import: the same callers, run lists, cost reading and Linear reader. So the setup below is that
census's setup.

## When to run it

**No earlier than `from + 27`**, the 14th day after the after window's last day (`from + 13`).
A card first built late in the after window needs those days to go through review, fixes and
merge. Counted earlier, it reads as open when it would have finished, and the after arm's pass rate
reads low.

## 1. Sign `gh` in to every owner the repo map names

The census reads every repository in `config/repo-map.json`. For each one it reads three things:

* the workflow directory, `gh api repos/<owner>/<repo>/contents/.github/workflows`, and each file
  in it (needs Contents: read);
* the runs of each caller it finds there, `gh api repos/<owner>/<repo>/actions/workflows/<file>/runs`
  (needs Actions: read);
* each run's job log, `gh run view <id> --repo <owner>/<repo> --log` (needs Actions: read).

Sign in with an account that reaches every owner in the map:

```sh
gh auth login
gh auth status
```

Then check one repository for each owner, the workflow directory included:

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

Every line must read `ok`. A repository `gh` cannot read is counted in `unresolved` and its cards
are missing from every figure, which can look like a real answer.

## 2. Give it the Linear key and PyYAML

Each card in an arm is looked up with `python3 scripts/linear_ops.py state-of <card>`, which reads
Linear with `LINEAR_API_KEY`:

```sh
export LINEAR_API_KEY=<a key that reads the DRE team>
python3 scripts/linear_ops.py state-of DRE-9931   # prints a state name, such as Done
```

A card whose state cannot be read stops the census with exit 2 and no summary line. The census
reads the workflow files with PyYAML. If `python3 -c 'import yaml'` fails, run
`pip install -r requirements-dev.txt`.

## 3. Count

```sh
python3 scripts/untrusted_tags_census.py count
# a date other than the switch file's, or a gh that is not first on PATH:
python3 scripts/untrusted_tags_census.py count --from YYYY-MM-DD --gh /path/to/gh
```

With no `--from`, the date is read from `config/untrusted-tags.json` through
`untrusted_tags.load()`. The script exits 2 and prints no summary line when no date is declared
there (`{"from": null}` or no file) and no `--from` is given, when the file is malformed, when
`--from` is not a real date, when the repo map cannot be read, when `gh` cannot be run, or when a
card's state cannot be read.

Runs are listed one Pacific day at a time, from `from - 14` to today in Pacific time, for every
caller. The build callers (`agent-task.yml`) alone are also listed for the 14 look-back days
`from - 28` to `from - 15`, only to find cards first built there. Expect a few `gh` calls for each
repository, caller and day, then one for each run.

## 4. Read the output

Each line below is one line in the output:

```
untrusted-tags-census: from <YYYY-MM-DD> · before <YYYY-MM-DD>..<YYYY-MM-DD> · after <YYYY-MM-DD>..<YYYY-MM-DD> · runs read <n> · unresolved <n> · cost unknown <n> · mismatched <n> · model tokens spent by the census 0
untrusted-tags-arm: arm=before cards=<n> finished=<n> open=<n> pass_rate=<pct> cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx> cost_unknown=<n>
untrusted-tags-arm: arm=after cards=<n> finished=<n> open=<n> pass_rate=<pct> cost_per_finished=$<x.xx> fix_runs_per_finished=<x.xx> cost_unknown=<n>
untrusted-tags-effort: steady=<yes|no> pairs=<n> moved=<agent>/<model>:<level>|<level>,… or none
untrusted-tags-callers: <owner>/<repo> agent-task.yml=<files or none> agent-fix.yml=<…> medic.yml=<…> verify.yml=<…> proof-task.yml=<…> qa-review.yml=<…> shadow=<files or none>
```

The summary line:

* `from` is the switch date. `before` is `from - 14` to `from - 1`, and `after` is `from` to
  `from + 13`, all Pacific dates.
* `runs read` counts the runs whose every attempt's log was read.
* `unresolved` counts each thing that could not be read: a repository, a workflow file, a day's
  run list, a run's creation time, a run log, or a run on an arm card in a window that logged no
  `effort-level:` line. Each is named on stderr. Any `unresolved` above 0 means the figures are
  incomplete.
* `cost unknown` counts the runs carrying any card's `untrusted-tags:` line whose cost could not
  be read.
* `mismatched` counts the cards whose first build run falls in a window but whose line there says
  the other state: `state=on` before `from`, or `state=off` from it. Those cards are in no arm.
* `model tokens spent by the census 0` is literal: the census calls no model.

The two arm lines:

* A card is in an arm by its **first build run**, the earliest read run of an `agent-task.yml`
  caller carrying its line. It is in `before` when that run was created in the before window and
  says `state=off`, and in `after` when it was created in the after window and says `state=on`. A
  card first built in the look-back days, or after the after window, is in no arm and no figure.
* `cards` counts the arm's cards. `finished` counts those in `Done`. `open` counts those in any
  state other than `Done` or `Canceled`, so a canceled card is in `cards` and in neither count.
* `pass_rate` is `finished / cards`, the epic's build pass rate.
* `cost_per_finished` is the dollars of every run on the arm's finished cards whose every run's
  cost is known, divided by those cards. That is every run carrying the card's line, of every
  caller, up to the census day.
* `cost_unknown` counts the arm's finished cards left out of `cost_per_finished` because one of
  their runs' cost is unknown. A card left out is never counted at zero.
* `fix_runs_per_finished` is the runs of an `agent-fix.yml` caller on the finished cards, divided
  by `finished`.
* A figure with nothing to divide by prints `n/a`.

The effort line:

* Every run on an arm card created in either window logs `model_fallback.py`'s
  `effort-level: agent=<agent> group=<group> model=<model> level=<level> source=<source>` line in
  its `Select model` step. `pairs` counts the distinct `(agent, model)` pairs those lines name,
  across both windows together.
* `moved` lists each pair that ran at more than one level, with its levels in the order they were
  first seen, runs taken in creation order, such as `engineer/claude-opus-5-5:high|medium`.
  `steady` is `yes` exactly when `moved` is `none`.
* **A `steady=no` effort line means the two arms were not run at the same effort, so the pass
  rates cannot be read as the tags' effect alone.** Say so with the reading.

The callers lines name, per repository, the files found calling each reusable workflow, in the
effort-sweep census's format. A file named under `shadow=` is a shadow caller: its runs are never
listed or read.

## How clean the arms are

The run line reaches a repository when its `stable` channel reaches the commit that prints it.
**The arms are clean only for cards first built after the line reached their repository's
`stable`.** A card first built before then printed no line and is in no arm. The switch card's date
allows for that: it is set late enough for `stable` to carry the line to every repository before
the before window opens. If `mismatched` is above 0, a repository's `stable`
reached the switch late, and the reading should say which cards.

## Which log lines are read

The census reads each attempt's log once. It takes the sessions and the cost from the effort-sweep
census's `read_log`, and its own two lines with a reader that applies the same rules:

* Only lines carrying their own timestamp are read, so a multi-line `env:` echo is not.
* A job whose name contains `bureau-shadow:` is skipped, its lines and its cost with it.
* In each job, every line from a `===== BEGIN UNTRUSTED CARD TEXT =====` line to a
  `===== END UNTRUSTED CARD TEXT =====` line is skipped, and every line from a `Context prompt:`
  line to the action's `Running Claude with prompt from file:` line is skipped. Card text quoting
  either line is not read.
* `untrusted-tags: card=<DRE-N> state=<on|off>` is matched whole, so an `untrusted-tags-check:`
  line never matches.

A run's cost is the sum over its attempts, and it is unknown, never zero, when any attempt's cost
cannot be read.

## Post the result

Post the output, summary line first, on the operator card that asked for the reading. It holds
card ids, dollars and workflow file names, and nothing from any agent's transcript.
