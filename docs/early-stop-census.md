# The early-stop census — how an operator runs it

`scripts/early_stop_census.py` (DRE-9632) counts the Claude Opus 5.5 build runs that stopped
with no pull request, no hand-back, no escalation and no blocker note, and how many of those runs'
last messages announce a next step without taking it. agent-bureau's ADR
`architecture/decisions/adr-prompting-opus-5-5-and-fable-5-2.md` (decision D1) waits on that
number. The script's docstring holds the rules. This page covers running it.

The only copy of each run's last message is the scrubbed transcript that
`scripts/upload_agent_log.py` keeps in the agent-log store, and reading the store takes your own
AWS sign-in. The script never calls AWS. You sync the store to a local directory, and the script
reads that directory. It calls no model either, so `model tokens spent by the census 0` in its
output is literal. Report any session spend of your own beside it.

## 1. Sync the logs under your own AWS profile

The bucket is `upload_agent_log.BUCKET`, in `upload_agent_log.REGION`. Read both from the script
rather than copying them, so this page cannot go stale:

```sh
BUCKET=$(python3 -c 'import sys; sys.path.insert(0, "scripts"); import upload_agent_log; print(upload_agent_log.BUCKET)')
REGION=$(python3 -c 'import sys; sys.path.insert(0, "scripts"); import upload_agent_log; print(upload_agent_log.REGION)')
aws s3 sync "s3://$BUCKET/agent-logs/" ./agent-logs/ \
    --profile <your-profile> --region "$REGION" \
    --exclude '*' --include '*-execute.json.gz' --include '*-execute-before-continue1.json.gz'
```

The `--include` filters download only the `execute` jobs, which are the only jobs the census
counts, and the first-session record a continued build keeps (below). Leave them off and the
census still reads every log, but the `logs read` count changes.
If uploads ran with `BUREAU_AGENT_LOG_BUCKET` set, the logs are in that bucket instead.

## 2. Confirm `gh` can read every owner in the map

Before the census asks GitHub about a run, it turns the store's `<slug>` into
`<owner>/<repo>` through `config/repo-map.json`. Your `gh` has to be able to read Actions runs
under every owner that map names. If `gh` cannot read an owner, every run under that owner comes
back as `unresolved`, and that looks like a real answer. Check one repo for each owner first:

```sh
python3 -c 'import json; m = json.load(open("config/repo-map.json")); seen = {}
for full in m.values(): seen.setdefault(full.split("/")[0], full)
print("\n".join(seen.values()))' |
while read -r repo; do
    gh api "repos/$repo" --jq .full_name || echo "CANNOT READ $repo"
done
```

Every line must print the repository's name. Any `CANNOT READ` line means you sign `gh` in to an
account that reaches that owner before you count. This check is `gh api repos/<owner>/<repo>`,
once for each owner.

## 3. Count

```sh
python3 scripts/early_stop_census.py count --logs ./agent-logs
# or, with a gh that is not first on PATH:
python3 scripts/early_stop_census.py count --logs ./agent-logs --gh /path/to/gh
```

The first line is the summary, with its fields in this order:

```
early-stop-census: window <first date>..<last date> · logs read <n> · Opus 5.5 build runs <n> · unresolved <n> · died before an exit <n> · ended with no exit <n> · announce a next step without taking it <n> · model tokens spent by the census 0
```

The census counts runs, not logs. A re-run keeps its run id and stores a new log for each
attempt, so the census reads only the latest attempt of each run, which is the one that decided
how the run ended. The earlier attempts count in `logs read` and nowhere else. That is why
`logs read` can be larger than the build runs plus the exclusions.

A continued run is judged by its first session (DRE-9619). Since DRE-9619 a build that ends its
turn with no exit is continued, at most twice, and the run's own log is then the last session's.
The session that stopped early is kept beside it as `<run-id>-<attempt>-execute-before-continue1.json.gz`
(and `…2` for the second continuation). When that record is there, the census reads it in place of
the run's own log, so a run whose continuation opened the pull request still counts in
`ended with no exit`. The count measures how often a build stops early, not how often the
continuation rescued it. Logs uploaded before DRE-9619 have no such record and are read as before.

Every Opus 5.5 build run is exactly one of three things. It took an exit, it died before an exit,
or it ended with no exit. A run **died** when it was cut off from outside: a usage limit (429),
the turn cap, a timeout or a lost runner. The census reads that from the run's final result
record, and a transcript with no result record at all counts as died too. A died run did not
choose to stop, so it is kept out of `ended with no exit` and out of the next-step count, and it
gets no `early-stop-run:` line. Only `ended with no exit` speaks to how the agents are prompted.

An `unresolved` run is an Opus 5.5 `execute` run that the census could not place. Either its slug
is not in `config/repo-map.json`, so `gh` was never asked, or GitHub could not name its workflow.
It is never counted as a build run, and never counted as excluded.

After the summary comes one `early-stop-run: <slug> | <run-id> | announces-next-step yes|no |
<last 200 characters>` line for each build run that stopped with no exit. Those lines let a person
check the rule against the actual text.

The script exits 2 and prints no summary when `--logs` is not a directory, when
`config/repo-map.json` cannot be read or is not a JSON object, or when `gh` cannot be run at all.

## 4. Post the result

Post the summary line on the operator card that asked for the count. The logs were scrubbed
before they were uploaded. Even so, the `early-stop-run:` lines quote the agents' own last
messages, so post them only where that card asks for them.
