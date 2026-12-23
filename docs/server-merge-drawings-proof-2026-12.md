# PROOF record — DRE-10899: PROOF: a server-side merge in a repo that declares its drawings is left to the conflict round, and an undeclared repo merges as before (epic DRE-10648)

**Status: PASS.**

## How this was recorded

- Run: proof run `50982220215` (attempt 1), https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/50982220215 — dispatched as the card's first proof run.
- Released commit observed: `60f673802a9e35a0ed37a53fbd75be8870b766ba` (`60f6738`). The tag `stable` points at it (`gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable` answered `commit 60f673802a9e35a0ed37a53fbd75be8870b766ba`), and it is the merge of pull request #1881 (DRE-10898), at 2026-12-21 20:47 PT. Every `scripts/server_merge_check.py` run and every `grep` below was made on this checkout, with `git rev-parse HEAD` answering `60f673802a9e35a0ed37a53fbd75be8870b766ba`.
- Observed between 2026-12-21 21:30 PT and 2026-12-21 21:40 PT.
- proof local run: none — the card has no `Local screen:` row, so no local run was needed.

## Identities

- **GitHub, observed — `GH_READ_TOKEN`:** `proof identity: github read — app agent-bureau-bot-3, owner dreadnought-foundry, permissions contents:read actions:read pull-requests:read metadata:read (variables:read not granted to this installation)`. Every GitHub read and every `server_merge_check.py` run in this record was made with `GH_TOKEN=$GH_READ_TOKEN`.
  - The one refused write: `GH_TOKEN=$GH_READ_TOKEN gh api --method POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-50982220215 -f sha=60f673802a9e35a0ed37a53fbd75be8870b766ba` answered `HTTP/2.0 403 Forbidden` — `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}`. No ref was made.
- **GitHub, written — `GH_TOKEN`:** the worker token, used only to push this record's branch `agent/DRE-10899-proof-record`.
- **The staging identity (not held by this run):** `agent-bureau-bot` (`identity` in `proof-stage.json`) staged the card's `proof-stage` block on `dreadnought-foundry/agent-bureau-demo`. The proof identity is `agent-bureau-bot-3` (`read_identity`). Side by side: staging `agent-bureau-bot` · proof `agent-bureau-bot-3`.
- **Linear — `LINEAR_API_KEY`:** used for the heartbeats `⏳ 1/5 read` through `⏳ 5/5 record pushed` and the `agent-actor` marker, and for one roster read made by the name guard (`name_redact.py guard`) before the push. linear requests: 7 of 40.
- **aws: none** — `proof identity: aws — none, PROOF_ROLE_ARN not provided`. No criterion needs it.
- **Console proof-reader:** not used. The card has no `Sandbox press:` row.
- **Scratch ids made by this run:** none. The three sandbox branches were made by the staging identity, and the workflow's cleanup deletes them.

`$RUNNER_TEMP/proof-stage.json`, copied whole:

```json
{
 "staged": true,
 "why": "",
 "identity": "agent-bureau-bot",
 "read_identity": "agent-bureau-bot-3",
 "repo": "dreadnought-foundry/agent-bureau-demo",
 "of": "agent-bureau",
 "ops": [
  {
   "phase": "stage",
   "op": "branch-create",
   "command": "gh api --method POST repos/dreadnought-foundry/agent-bureau-demo/git/refs -f ref=refs/heads/proof-stage-server-merge-base -f sha=36c4611d2a9665f874cd9982f372c144db089fdd",
   "outcome": "ran"
  },
  {
   "phase": "stage",
   "op": "branch-create",
   "command": "gh api --method POST repos/dreadnought-foundry/agent-bureau-demo/git/refs -f ref=refs/heads/proof-stage-server-merge-head -f sha=36c4611d2a9665f874cd9982f372c144db089fdd",
   "outcome": "ran"
  },
  {
   "phase": "stage",
   "op": "branch-create",
   "command": "gh api --method POST repos/dreadnought-foundry/agent-bureau-demo/git/refs -f ref=refs/heads/proof-stage-server-merge-oneside -f sha=36c4611d2a9665f874cd9982f372c144db089fdd",
   "outcome": "ran"
  },
  {
   "phase": "stage",
   "op": "file-put",
   "command": "gh api --method PUT repos/dreadnought-foundry/agent-bureau-demo/contents/.github/bureau/conflict-paths.json -f 'message=SANDBOX FIXTURE (proof staging): the drawing declaration' -f content=eyJkZXNpZ25fc291cmNlcyI6IFsicHJvb2Ytc3RhZ2Uvc2VydmVyLW1lcmdlL2FwcC5wZW4iXSwgImdlbmVyYXRlZCI6IFtdfQo= -f branch=proof-stage-server-merge-base",
   "outcome": "ran"
  },
  {
   "phase": "stage",
   "op": "file-put",
   "command": "gh api --method PUT repos/dreadnought-foundry/agent-bureau-demo/contents/proof-stage/server-merge/app.pen -f 'message=SANDBOX FIXTURE (proof staging): the base side'\"'\"'s drawing' -f content=U0FOREJPWCBGSVhUVVJFIChwcm9vZiBzdGFnaW5nKTogdGhlIGJhc2Ugc2lkZSdzIGRyYXdpbmcuCg== -f branch=proof-stage-server-merge-base",
   "outcome": "ran"
  },
  {
   "phase": "stage",
   "op": "file-put",
   "command": "gh api --method PUT repos/dreadnought-foundry/agent-bureau-demo/contents/proof-stage/server-merge/app.pen -f 'message=SANDBOX FIXTURE (proof staging): the head side'\"'\"'s drawing' -f content=U0FOREJPWCBGSVhUVVJFIChwcm9vZiBzdGFnaW5nKTogdGhlIGhlYWQgc2lkZSdzIGRyYXdpbmcuCg== -f branch=proof-stage-server-merge-head",
   "outcome": "ran"
  },
  {
   "phase": "stage",
   "op": "file-put",
   "command": "gh api --method PUT repos/dreadnought-foundry/agent-bureau-demo/contents/proof-stage/server-merge/notes.md -f 'message=SANDBOX FIXTURE (proof staging): an undeclared change' -f content=U0FOREJPWCBGSVhUVVJFIChwcm9vZiBzdGFnaW5nKTogYSBjaGFuZ2UgdG8gbm8gZGVjbGFyZWQgcGF0aC4K -f branch=proof-stage-server-merge-oneside",
   "outcome": "ran"
  }
 ]
}
```

## Criteria

| Criterion | Result |
| -- | -- |
| For each merge commit of the pull requests of DRE-10895, DRE-10896, DRE-10897 and DRE-10898, `gh api repos/dreadnought-foundry/bureau-pipeline/compare/<merge sha>...stable`, read as the proof-reader identity, answers `status` `ahead` or `identical`. The record quotes the four shas, the four statuses and the commit `stable` points at. | Met. `stable` points at `60f673802a9e35a0ed37a53fbd75be8870b766ba` (`gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable` → `commit 60f673802a9e35a0ed37a53fbd75be8870b766ba`). Pull requests, read with `gh api repos/dreadnought-foundry/bureau-pipeline/pulls/<n>`, and `gh api repos/dreadnought-foundry/bureau-pipeline/compare/<merge sha>...stable` (`status`, `ahead_by`, `behind_by`): DRE-10895 — #1871, `c064ddfdae282326968e0a128f3251b09c2368c6` → `ahead` 40 0 · DRE-10896 — #1876, `b7ba191ff6d97dd05ffe47fbced4fe5223e81b1b` → `ahead` 29 0 · DRE-10897 — #1880, `89d617cddbd3dfd93b90d5bd75483c7eb86f986b` → `ahead` 19 0 · DRE-10898 — #1881, `60f673802a9e35a0ed37a53fbd75be8870b766ba` → `identical` 0 0. |
| Staged on the sandbox: the record copies `$RUNNER_TEMP/proof-stage.json` whole, and it reads `staged` `true` with each of its seven stage ops `ran`. Read as the proof-reader identity, the three branches `proof-stage-server-merge-base`, `proof-stage-server-merge-head` and `proof-stage-server-merge-oneside` on `dreadnought-foundry/agent-bureau-demo` exist, and the record quotes each branch's head sha and the decoded `.github/bureau/conflict-paths.json` at `proof-stage-server-merge-base`. | Met. `proof-stage.json` is copied whole under Identities: `"staged": true`, and all seven ops (three `branch-create`, four `file-put`) read `"outcome": "ran"`. `gh api repos/dreadnought-foundry/agent-bureau-demo/branches/<branch>`: `proof-stage-server-merge-base` → `7daf6cfd3fa2b3a07e6359b96d49883125182940` · `proof-stage-server-merge-head` → `1907615b574214d2c810d3fef797c0e8c8612cbd` · `proof-stage-server-merge-oneside` → `265b8cf0148fd8e9fa3fec622611d305527a50dd` (sandbox `main` is `36c4611d2a9665f874cd9982f372c144db089fdd`, the `sha` all three were made from). `gh api "repos/dreadnought-foundry/agent-bureau-demo/contents/.github/bureau/conflict-paths.json?ref=proof-stage-server-merge-base" --jq .content \| base64 -d` → `{"design_sources": ["proof-stage/server-merge/app.pen"], "generated": []}` (blob `43690f777bfde4ba2e529e85b22c94f7eb7ed847`). |
| Both sides changed a declared drawing: on a checkout of the released commit, with `GH_TOKEN` set to the proof-reader identity's token, `python3 scripts/server_merge_check.py decide --repo dreadnought-foundry/agent-bureau-demo --base proof-stage-server-merge-base --head <the head sha of proof-stage-server-merge-head> --pr 1` exits 0 and prints `answer=declined`, `path=proof-stage/server-merge/app.pen`, `kind=design` and a `line=` that opens `server-merge: PR #1 — proof-stage/server-merge/app.pen, a declared design source, changed on both sides since the merge base;`. The record quotes the command, its exit code and its whole stdout, and quotes the `proof-stage/server-merge/app.pen` entry, with its `status` and `sha`, from both `gh api repos/dreadnought-foundry/agent-bureau-demo/compare/proof-stage-server-merge-base...<that sha>` and `gh api repos/dreadnought-foundry/agent-bureau-demo/compare/<that sha>...proof-stage-server-merge-base`. The two `sha`s differ. | Met. At `60f6738`, `GH_TOKEN=$GH_READ_TOKEN python3 scripts/server_merge_check.py decide --repo dreadnought-foundry/agent-bureau-demo --base proof-stage-server-merge-base --head 1907615b574214d2c810d3fef797c0e8c8612cbd --pr 1` → exit 0, stdout (whole, stderr empty): `answer=declined` · `cause=changed-on-both-sides` · `path=proof-stage/server-merge/app.pen` · `kind=design` · `reason=proof-stage/server-merge/app.pen changed on both sides since the merge base` · `line=server-merge: PR #1 — proof-stage/server-merge/app.pen, a declared design source, changed on both sides since the merge base; GitHub's server-side merge was not made, and the pull request is left to the conflict round (DRE-10648)`. `compare/proof-stage-server-merge-base...1907615b574214d2c810d3fef797c0e8c8612cbd` → `{"filename":"proof-stage/server-merge/app.pen","sha":"5dd468c6b6ce97e0aaf92ceca072509b97be61fa","status":"added"}`; `compare/1907615b574214d2c810d3fef797c0e8c8612cbd...proof-stage-server-merge-base` → `{"filename":"proof-stage/server-merge/app.pen","sha":"0d52b4acdd65f560bf67bebfb2aa5d50a3987f70","status":"added"}`. Both compares are `diverged` with merge base `36c4611d2a9665f874cd9982f372c144db089fdd`. The two `sha`s differ (`5dd468c…` against `0d52b4a…`). |
| Only one side changed it: the same command with `--head <the head sha of proof-stage-server-merge-oneside>` exits 0 and prints `answer=clear` and no `line=`. The record quotes the command, its exit code and its whole stdout. | Met. At `60f6738`, `GH_TOKEN=$GH_READ_TOKEN python3 scripts/server_merge_check.py decide --repo dreadnought-foundry/agent-bureau-demo --base proof-stage-server-merge-base --head 265b8cf0148fd8e9fa3fec622611d305527a50dd --pr 1` → exit 0, stdout (whole, stderr empty): `answer=clear` · `cause=` · `path=` · `kind=` · `reason=no declared path changed on both sides`. No `line=` was printed. |
| No declaration on the base: the same command with `--base main --head <the head sha of proof-stage-server-merge-head>` exits 0 and prints `answer=clear` and no `line=`, and `gh api "repos/dreadnought-foundry/agent-bureau-demo/contents/.github/bureau/conflict-paths.json?ref=main"`, read as the proof-reader identity, answers HTTP 404. The record quotes both commands, the reader's whole stdout and GitHub's 404 answer. | Met. At `60f6738`, `GH_TOKEN=$GH_READ_TOKEN python3 scripts/server_merge_check.py decide --repo dreadnought-foundry/agent-bureau-demo --base main --head 1907615b574214d2c810d3fef797c0e8c8612cbd --pr 1` → exit 0, stdout (whole, stderr empty): `answer=clear` · `cause=` · `path=` · `kind=` · `reason=main declares no .github/bureau/conflict-paths.json, so no drawing is declared`. No `line=` was printed. `GH_TOKEN=$GH_READ_TOKEN gh api "repos/dreadnought-foundry/agent-bureau-demo/contents/.github/bureau/conflict-paths.json?ref=main" -i` → `HTTP/2.0 404 Not Found`, `{"message":"Not Found","documentation_url":"https://docs.github.com/rest/repos/contents#get-repository-content","status":"404"}`. |
| Wired at every server-side merge: at the released commit, `grep -c server_merge_check` counts at least 1 in each of `scripts/evaluate_and_merge.sh`, `scripts/reconcile.py`, `scripts/hygiene_prs_held.py` and `scripts/resolve_fix_pr.sh`, and `docs/conflict-paths-declaration.md` contains no heading `It governs the fix agent's conflict round only`. The record quotes the four counts and each file's first matching line. | Met. At `60f6738`: `scripts/evaluate_and_merge.sh` 4, first line 136 `# scripts/server_merge_check.py through server_merge_guard (DRE-10897).` · `scripts/reconcile.py` 14, first line 304 `import server_merge_check  # noqa: E402` · `scripts/hygiene_prs_held.py` 11, first line 28 ``   skip, the drawing reader (`server_merge_check`, DRE-10898), its reads`` · `scripts/resolve_fix_pr.sh` 3, first line 78 ``#      `server_merge_check.py decide` (DRE-10896): `declined`, either cause,``. `grep -n "It governs the fix agent's conflict round only" docs/conflict-paths-declaration.md` exits 1 with no match, and the file's last heading is `## Every server-side merge reads it first` (line 265). |
| An undeclared repo merges as before: in `dreadnought-foundry/bureau-pipeline`, whose `main` answers HTTP 404 for `.github/bureau/conflict-paths.json` when read as the proof-reader identity, one pull request on an `agent/` branch that the merge gate merged after the newest merge of the four pull requests above is read with `gh api repos/dreadnought-foundry/bureau-pipeline/pulls/<n>`: `merged` is `true`, `merged_at` is later than that newest merge, and `merged_by.login` is the qa-bot's. On a checkout of the released commit, `python3 scripts/server_merge_check.py decide --repo dreadnought-foundry/bureau-pipeline --base main --head <that pull request's head sha>` exits 0 and prints `answer=clear`. The record quotes the pull request's number, `merged_at` and `merged_by.login`, the newest build merge's time, the 404 answer, and the reader's whole stdout. | Met. `GH_TOKEN=$GH_READ_TOKEN gh api "repos/dreadnought-foundry/bureau-pipeline/contents/.github/bureau/conflict-paths.json?ref=main" -i` → `HTTP/2.0 404 Not Found`, `{"message":"Not Found","documentation_url":"https://docs.github.com/rest/repos/contents#get-repository-content","status":"404"}`. The newest build merge is #1881 (DRE-10898), `merged_at` `2026-12-21T20:47:49-08:00` (2026-12-21 20:47 PT). `gh api repos/dreadnought-foundry/bureau-pipeline/pulls/1882` → head `agent/DRE-11847-keep-replaced-rung`, `merged` `true`, `merged_at` `2026-12-22T05:36:44Z` (2026-12-21 21:36 PT, after #1881), `merged_by.login` `agent-bureau-qa-bot[bot]` (the same login that merged #1871, #1876, #1880 and #1881), base `main`, head sha `421c775c3c86c01a49cd508f75d0310f2bf71db9`. At `60f6738`, `GH_TOKEN=$GH_READ_TOKEN python3 scripts/server_merge_check.py decide --repo dreadnought-foundry/bureau-pipeline --base main --head 421c775c3c86c01a49cd508f75d0310f2bf71db9` → exit 0, stdout (whole, stderr empty): `answer=clear` · `cause=` · `path=` · `kind=` · `reason=main declares no .github/bureau/conflict-paths.json, so no drawing is declared`. |
