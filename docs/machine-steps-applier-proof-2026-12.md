# PROOF record — DRE-9784: PROOF: the rows applier checks a rows file and prints under its own tag on the released commit (epic DRE-9716)

**Status: PASS.**

## How this was recorded

- Proof run 132, id `48019100682`: https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/48019100682 — dispatched as a first proof run, recorded 2026-12-08 00:25 PT.
- Released commit observed: `4ae33e3bc9488c7a2305f8a545e3f0796278ffdb` (`4ae33e3`), the commit the `stable` tag names — the merge of DRE-9783's pull request #1646, committed 2026-12-07 23:40 PT. Both build merges in this repository are in it: #1643 (DRE-9782, `82906ed2`) and #1646 (DRE-9783). Every local reading below was made on a detached worktree of that commit (`git worktree add --detach /tmp/rel stable`), never on `main`.
- proof local run: none — no local run declared; no criterion on this card is a `Local screen:` row.
- The fixtures were three throwaway temporary directories made on the runner (`/tmp/ms-good.JTvO`, `/tmp/ms-badrepo.V9r6`, `/tmp/ms-badcard.S1Ws`), each holding one file, `.github/bureau/machine-steps/DRE-1-fixture.json`. The well-formed one reads:

```json
{
  "card": "DRE-1",
  "kind": "variable",
  "step": "List the repository variables of bureau-pipeline.",
  "reason": "A proof fixture for DRE-9784.",
  "ops": [
    {
      "op": "variable-list",
      "repo": "dreadnought-foundry/bureau-pipeline"
    }
  ],
  "continues": null
}
```

  The `repo` fixture is the same file with `"repo": 123`; the card fixture is the same file with `"card": "DRE-2"` under the file name `DRE-1-fixture.json`. They live on the runner only and are not committed.

## Identities

- **github read:** `GH_READ_TOKEN` — `proof identity: github read — app agent-bureau-bot-3, owner dreadnought-foundry, permissions contents:read actions:read pull-requests:read metadata:read (variables:read not granted to this installation)`. Used for every GitHub read below: pull requests #1646 and #1632, the check runs at #1646's merged head, and the branch `agent/DRE-9721-machine-steps`.
- **refused write:** `GH_TOKEN=$GH_READ_TOKEN gh api --method POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-48019100682 -f sha=4ae33e3bc9488c7a2305f8a545e3f0796278ffdb` — GitHub answered `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}` (`HTTP 403`). No ref was created.
- **github write:** `GH_TOKEN`, the worker token — used only to push this record branch, `agent/DRE-9784-proof-record`.
- **linear:** `LINEAR_API_KEY` — the heartbeats and the actor marker on DRE-9784 only; no card was read or written otherwise. linear requests: 7 of 40 — the five heartbeats, the actor marker, and one roster read by the name guard (`name_redact.py guard`) run over this record.
- **aws:** none — `proof identity: aws — none, PROOF_ROLE_ARN not provided`. No criterion on this card needs it.
- **console proof-reader:** not used — no criterion on this card is a `Sandbox press:` row.
- No live state was created or changed; the dry run below ran with `GH_TOKEN` and `GH_READ_TOKEN` unset, so no credential was even in reach of the commands it printed.

## Criteria

| Criterion | Result |
| -- | -- |
| On the released commit, `config/machine-steps.json` holds `dir` `.github/bureau/machine-steps/`, `switch` `MACHINE_STEPS_LIVE` and `applied_in` `["bureau-pipeline"]`, and `config/pipeline-acts.json` declares the act `machine-step` with kind `recovery`. The record quotes both entries as read from the released commit. | Met. Read on the checkout of `4ae33e3`. `config/machine-steps.json` (its `_readme` omitted here): `"dir": ".github/bureau/machine-steps/",` `"switch": "MACHINE_STEPS_LIVE",` `"applied_in": ["bureau-pipeline"]`. `config/pipeline-acts.json` lines 1317–1321, in `acts`: `{` `"name": "machine-step",` `"tag": "machine-step",` `"adopted": true,` `"kind": "recovery",` — the entry goes on with `"state": "unchanged"`, `"next_actor": "operator"`, `"discharges": null`, `"subscriber": "machine-steps.yml"`, `"cadence_s": null` and `"emits": {"file": "scripts/machine_steps.py", "anchor": "pipeline_act.receipt(\"machine-step\""}`. |
| On a checkout of the released commit, `python3 scripts/machine_steps.py check --root <dir>` is run over a temporary directory holding one well-formed rows file, `.github/bureau/machine-steps/DRE-1-fixture.json` with one `variable-list` op on `dreadnought-foundry/bureau-pipeline` and `continues` null. It exits 0, and its output names one file passing and the directory it read. The record quotes the command and its whole output. | Met. `$ python3 scripts/machine_steps.py check --root /tmp/ms-good.JTvO` printed, whole: `machine-step: check — 1 rows file(s) pass in /tmp/ms-good.JTvO/.github/bureau/machine-steps/` — exit 0. The fixture is quoted under How this was recorded. |
| On the same checkout, the same command over a temporary directory holding one rows file whose op carries `"repo": 123` exits 1, and its output names that file and the `repo` field. Over a directory holding one rows file whose `card` differs from its file name, it exits 1 and names that file. The record quotes each command and its whole output. | Met. `$ python3 scripts/machine_steps.py check --root /tmp/ms-badrepo.V9r6` printed, whole: ``machine-step: check refused — .github/bureau/machine-steps/DRE-1-fixture.json: op 1: `repo` must be text`` and `machine-step: check refused — .github/bureau/machine-steps/DRE-1-fixture.json: the plan's repo 123 is not an owner/name` — exit 1. `$ python3 scripts/machine_steps.py check --root /tmp/ms-badcard.S1Ws` (file `DRE-1-fixture.json`, `"card": "DRE-2"`) printed, whole: `machine-step: check refused — .github/bureau/machine-steps/DRE-1-fixture.json: the plan is DRE-2's, and the file name is DRE-1's` — exit 1. |
| On the same checkout, `python3 scripts/machine_steps.py check --root .` exits 0, and its output names zero files passing and the `.github/bureau/machine-steps/` directory it read. The record quotes the command and its whole output. | Met. `$ python3 scripts/machine_steps.py check --root .` on the checkout of `4ae33e3`, which has no `.github/bureau/machine-steps/` directory, printed, whole: `machine-step: check — 0 rows file(s) pass in ./.github/bureau/machine-steps/` — exit 0. |
| On the same checkout, a dry run of `operator_do.run` over the same fixture plan, called once with `tag="machine-step:"` and once with no tag, prints each command it would run without running it. Every line of the first call opens with the `machine-step` tag and none with the `operator-agent` tag. Every line of the second call opens with the `operator-agent` tag. The record quotes the Python command and its whole output. | Met. `$ env -u GH_TOKEN -u GH_READ_TOKEN python3 -c "import json, sys; sys.path.insert(0, 'scripts'); import operator_do; plan = json.load(open('/tmp/ms-good.JTvO/.github/bureau/machine-steps/DRE-1-fixture.json')); a = operator_do.run('DRE-1', plan, dry_run=True, tag='machine-step:'); b = operator_do.run('DRE-1', plan, dry_run=True); print(json.dumps(a)); print(json.dumps(b))"` printed, whole, and exited 0: line 1 (first call) `machine-step: DRE-1 would run: gh variable list -R dreadnought-foundry/bureau-pipeline`; line 2 (second call) `operator-agent: DRE-1 would run: gh variable list -R dreadnought-foundry/bureau-pipeline`; lines 3 and 4, the two transcripts, each `{"card": "DRE-1", "kind": "variable", "dry_run": true, "commands": [{"command": "gh variable list -R dreadnought-foundry/bureau-pipeline", "writes": false}], "failed": false, "pull_request": null}`. Both transcripts say `"dry_run": true` and carry no `exit`, so nothing ran. |
| DRE-9783's pull request is merged, and its check named `act registry consumers` concluded success at the merged head. The record names the pull request, its merge commit and that check run's URL, read as the proof-reader identity. | Met. As agent-bureau-bot-3 (read): `gh api repos/dreadnought-foundry/bureau-pipeline/pulls/1646` — #1646 `feat(DRE-9783): a rows file in a pull request is checked by CI and applied after merge by fixed code with a receipt`, branch `agent/DRE-9783-machine-steps`, `"merged": true`, merged 2026-12-07 23:40 PT, merge commit `4ae33e3bc9488c7a2305f8a545e3f0796278ffdb`, head `088b6ef2f0d4e944d29db2969ab846ae20a7b90d`. `gh api "repos/dreadnought-foundry/bureau-pipeline/commits/088b6ef2f0d4e944d29db2969ab846ae20a7b90d/check-runs?check_name=act%20registry%20consumers"` — `total_count` 1: `act registry consumers`, `status` `completed`, `conclusion` `success`, completed 2026-12-07 23:13 PT, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/48008771435/job/147281321883 |
| Pull request #1632 is closed and not merged, and its branch `agent/DRE-9721-machine-steps` still exists. The record names the close time in PT, read as the proof-reader identity. | Met. As agent-bureau-bot-3 (read): `gh api repos/dreadnought-foundry/bureau-pipeline/pulls/1632` — `feat(DRE-9721): a rows file in a pull request is checked by CI and applied after merge by fixed code that posts a receipt`, `"state": "closed"`, `"merged": false`, `"merged_at": null`, closed 2026-12-07 21:23 PT. `gh api repos/dreadnought-foundry/bureau-pipeline/branches/agent%2FDRE-9721-machine-steps` — `{"name":"agent/DRE-9721-machine-steps","sha":"13b335f689352dcca379c661de11f0c56d9fa275"}`, the pull request's own head `13b335f6`. |
