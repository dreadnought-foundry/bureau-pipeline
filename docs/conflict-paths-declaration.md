# A repo's drawings, generated files and rebuild command — `.github/bureau/conflict-paths.json`

On 2026-12-13 the fix agent's conflict rounds on DeltaSolv PR #193 and PR #194
settled design files by taking one whole side. They dropped a `TabItem`'s icon
order, two Events tab marks and the branch's own exported screen pictures, and
hand-merged a generated file. The designer found and repaired every loss by
hand. The round's only instruction was "resolve conflicts preserving BOTH
sides' intent", and nothing checked what it did.

A product repo can now say three things in one optional file:

- which of its paths are **design sources** — the drawings,
- which are **generated** — a built page, synced style copies, exported
  pictures, generated name lists,
- and the **command that rebuilds** the generated ones.

`scripts/conflict_paths.py` is the file's only parser (DRE-10607) — the one
other reader, `scripts/server_merge_check.py` (below), fetches it over the
API and parses it with `conflict_paths.parse_declaration` — and its
`prepare` performs the conflict round's merge by it. Every conflict round of
the fix loop runs `prepare` before the agent starts (DRE-10608: `agent-fix.yml`'s
step `Merge the base by the repo's declaration`, id `conflict_paths`, whose
merge commit is made as `claude[bot]`). That step publishes its answer as the
output `answer`, leaves the report at `.bureau-pipeline/conflict-plan.md` on
`committed` and `partial`, and keeps a `stop` report at
`$RUNNER_TEMP/conflict-stop-report.md`, named by the output `report`. On
`stop` the round ends there (DRE-10639): no agent starts, nothing is pushed,
and the step `Report the conflict stop` posts the report once (below). On
`committed` and `partial` the agent is told, in both the conflict-mode
instruction (DRE-10638) and the `Fix` prompt's step 2b (DRE-10640), to follow
the plan, not to run `git merge` again, and to run `conflict_paths.py rebuild`
before committing when files remain; a fix round on a conflicted pull request
in a declared repo pushes its fixes without merging, and leaves the merge to
the next, conflict, round. Every fix run's pre-push hook, and `Push rescue`
before it delivers anything, runs `guard` (below) on the commits beyond the
round's starting head, the declared merge's own `committed` commit included
(DRE-10641, `docs/held-pr-recovery.md`), and DRE-10609 writes DeltaSolv's
declaration.

## The file is read from the base branch

The declaration is read from the **base branch's tree**
(`git show <base>:.github/bureau/conflict-paths.json`), never from the pull
request's branch. A branch cannot declare its own drawings away, or swap in its
own rebuild command. A change to the file takes effect for conflict rounds once
it is on the base branch.

A base branch with no file changes nothing: `prepare` answers `undeclared`
without touching the checkout, and the round runs exactly as it did before.

## The contract

One JSON object with exactly these keys; any other key is invalid.

| Key | Holds |
|---|---|
| `design_sources` | A list of path patterns (may be empty). Required. |
| `generated` | A list of path patterns (may be empty). Required. |
| `rebuild` | A string: the shell command, run at the repo root, that rewrites every generated file. Required when `generated` is non-empty. |
| `drawings` | Optional. `{"list": "<top-level key holding the list of drawings>", "id": "<key naming a drawing's id>", "name": "<key naming its display name>"}` — all three keys, each a string. |

**Patterns.** A pattern ending in `/` matches every path under that folder. Any
other pattern is matched against the whole repo-relative path with
`fnmatch.fnmatchcase` (so `*` also crosses `/`). A path both lists match is a
design source.

**Drawings.** A drawing is one entry of the list at `list`, keyed by `id` and
named by `name` (by `id` when it has no name). The drawings **both sides
changed** are the entries that differ from the merge base's copy on both sides,
or that both sides added with different content, or that one side removed and
the other changed.

**Verified drawing by drawing** means: `drawings` is declared; the merge
base's, the branch's, the base branch's and the merged copy all parse as JSON
objects with a list at `list`; no drawing was changed on both sides; every
drawing in the merged copy equals the copy of the side that changed it (the
merge base's where neither did), and the merged copy holds exactly those
drawings; and every other top-level key equals the copy of the side that
changed it, with none changed on both sides. Anything else is not verified.
The order of the drawings in the list is not part of it: a merged copy holding
exactly the right drawings in a different order verifies, so a design source
whose meaning lives in that order is not protected by this check.

### A worked example

```json
{
  "design_sources": ["design/"],
  "generated": ["web/public/screens/", "web/src/tokens.css", "web/src/icon-names.ts"],
  "rebuild": "npm ci --ignore-scripts && npm run export-design",
  "drawings": {"list": "children", "id": "id", "name": "name"}
}
```

Every file under `design/` is a design source, read as a list of drawings under
`children`, each keyed by `id` and named by `name`. The exported screen
pictures, the synced token stylesheet and the generated icon-name list are
generated, and `npm ci --ignore-scripts && npm run export-design` rewrites all
of them. The install step inside the command counts toward the rebuild limit.

## Two words

The **merge base** is `git merge-base HEAD <base>`. A path is **changed on both
sides** when its blob on the branch and on the base each differ from the merge
base's and from each other; a path one side added or deleted counts as changed
on that side. A declared path is **in play** when git leaves it unmerged or it
is changed on both sides — so a file git merges line by line without a
conflict is in play too, and a conflict round never commits it without a look.

## What a conflict round does with it

`python3 .bureau-pipeline/scripts/conflict_paths.py prepare --base <ref> --round <n> --env-out <file> --report-out <file>`
runs in the pull request's checkout, on its branch, and writes exactly one line
to `--env-out`: `CONFLICT_PATHS=undeclared`, `current`, `stop`, `committed` or
`partial`. A run that exits 2 instead — a git command failed, or it refused
to start — writes nothing to `--env-out` and no report, so a caller treats a
missing file as a crash, never as an answer still to come.

1. **A merge already in progress** — `prepare` refuses it before anything
   else touches the checkout: exit 2, nothing touched, and stderr says
   `conflict-paths: a merge is already in progress`. It starts its own merge,
   and never adopts, commits or aborts one it did not start — including its
   own `partial` merge run again.
2. **No file on the base** — `undeclared`, nothing touched.
3. **A file that breaks the contract** — `stop`, cause `declaration`. A repo
   that tried to declare its drawings is never merged blind.
4. **Nothing to merge** — the base is already part of the branch: `current`,
   nothing touched, no report.
5. It runs `git merge --no-commit --no-ff <base>`.
6. **Design sources in play.** An unmerged design source stops the round
   (cause `drawings`). One git merged cleanly is kept only when it is verified
   drawing by drawing; otherwise it stops too. Without `drawings` declared, or
   with a copy that does not parse, it cannot be verified, so both sides
   changing it always stops. A stop aborts the merge.
7. **Other files still unmerged.** When any unmerged path is neither a design
   source nor generated, `prepare` runs **no rebuild**: a generated file is
   built from sources, and one of those may still hold conflict markers. It
   leaves the merge in progress and answers `partial`. Its report is the
   agent's note: the files still its to resolve, and the generated files left
   for the rebuild. **The rebuild is then the agent's step**: after resolving
   its files it runs `python3 .bureau-pipeline/scripts/conflict_paths.py rebuild --base <ref>`
   before it commits, through its Bash tool with `timeout: 600000` (the default
   is 120 seconds). If that fails, the agent corrects its own resolution and
   runs it again; if it still fails it pushes nothing and leaves a blocker
   quoting the output. It must not run `git merge` again, edit a declared file
   by hand, or take a whole side of one. `rebuild` runs nothing while another
   path is still unmerged, or while a file the agent resolved still holds a
   line opening `<<<<<<< ` or `>>>>>>> `.
8. **Generated files in play**, only when nothing else is unmerged: every one
   is deleted from the working tree — no side's copy is left as a placeholder —
   and the declared `rebuild` runs from the repo root. A command that fails,
   runs past the limit, or does not write a deleted file back (one either side
   deleted may stay deleted) stops the round (cause `rebuild`) and aborts the
   merge. On success every path the `generated` patterns match is staged. With
   no generated path in play the command does not run, and git's merge of the
   generated files stands.
9. It records the round in `.git/bureau-conflict-rebuild.json` — the two
   parents, and for every declared path in play the blob staged for it,
   `absent`, or `pending` for a generated path left to the agent's rebuild —
   and, with nothing left unmerged, commits
   `merge: resolve conflicts with <base name> (round <n>)`, where `<base name>`
   is `--base` with one leading `origin/` removed. `prepare` sets no git
   identity; the caller does.

`guard --base <commit>` is the pre-push backstop, and it covers the round's
merge commits only. `<commit>` is the base's full commit id, which
`agent-fix.yml` records before the agent starts; merges that commit already
holds are not judged again. When the fetch of the base fails, it is the commit
the checkout already held for it. When it is missing or cannot be read, every
merge in the push is judged, by the declarations its parents, the branch's old
head and the checkout's copy of the base carry.

A path is judged when the declaration on `<commit>` names it, or when the one
on `$CURRENT_BASE_REF` does: the checkout's copy of the base branch, which may
have gained paths since the run began, or have been rewritten. That second
declaration only adds paths. It never narrows the first, and that ref never
excuses a merge. When it is missing or does not parse, the recorded declaration
is used alone and the log says so. A caller that sets no `$CURRENT_BASE_REF` and
gives a ref name for `<commit>` has the declaration read from that name.

A checkout that holds a replace ref (`refs/replace/`) or a graft
(`.git/info/grafts`) is refused with one line that names it, because its merges
cannot be judged. So is one where git cannot list them. The pipeline's own
checkouts have neither. Remove it and run again.

For each merge commit new to the remote it recomputes the
declared paths in play from the commit's two parents, and refuses the push when one holds a blob other than the record's for the same
parents, is still `pending`, or has no record. A refusal is one line on stderr:
`conflict-paths: guard refused <commit8> — <path>: <why>`, where `<why>` is
`not the copy the declared merge recorded`, `left for the rebuild and never
rebuilt` or `no record of the declared merge`. So taking the base's or the
branch's copy of a declared file whole is refused. A repo with neither
declaration passes; a git read that fails prints
`conflict-paths: guard could not read` and lets the push through. An ordinary
(single-parent) commit pushed after the merge is not inspected: a declared file
taken whole in one is not refused by `guard`.

## The rebuild limit: 540 seconds

Every rebuild runs under one limit, **540 seconds**, the module constant
`REBUILD_LIMIT_SECONDS`, applied alike by `prepare`, `rebuild` and
`check --rebuild`. A command still running at the limit is stopped with its
whole process group and counts as failed. Install steps inside the command
count toward it.

It sits below **600 seconds** on purpose. The agent runs `rebuild` through its
Bash tool, which stops any one command at 600 seconds and cannot move it to the
background (the `Fix` step sets `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS`, and
`agent-fix.yml` keeps that per-command ceiling at 600 seconds). A rebuild the
script stops at 540 seconds is reported to the agent with its output, inside
the agent's 600 seconds, rather than killed by the Bash tool with no report.

## Checking a declaration

```
python3 .bureau-pipeline/scripts/conflict_paths.py check [--rebuild] [--repo-root DIR]
```

`check` validates the declaration in the working tree. It exits 1 naming the
first thing wrong, and 0 for a valid file or for no file.

`check --rebuild` also proves the rebuild command writes every generated file
within the limit a conflict round gives it. It refuses a working tree that is
not clean, deletes every tracked file the `generated` patterns match, and runs
`rebuild` under the same 540-second limit. It prints
`conflict-paths: rebuild took <n>s of the 540s limit`, and exits 1 with
`conflict-paths: rebuild ran past the 540s limit` when it was stopped, or naming
each file that is missing afterwards or whose bytes differ from the committed
copy. On every failure it prints
`conflict-paths: the working tree is left as the rebuild left it` — the
generated files it deleted are not restored; `git checkout -- .` brings them
back. A repo writing its declaration runs it before the file reaches the base
branch, so a command that passes it cannot time out every conflict round
afterwards.

## The three stops

A stop's report is the pull request comment. Its first line opens
`✋ conflict-stop @<head8> on <base8> — <cause>:`, where `<head8>` is the
branch's head and `<base8>` the base branch's tip as the round's checkout
fetched it (never GitHub's `baseRefOid`). No report contains a string the fix
loop counts as a spent attempt.

| Cause | Means | Written for | Released by |
|---|---|---|---|
| `drawings` | The base branch and this branch both changed the same design file, so nothing was merged and nothing was pushed. The report lists each file and, under it, the drawings both sides changed (or says they could not be read). What to do: merge the base by hand keeping both sets of changes, and push — the review starts again on the new commit. | a designer | a new commit on the branch only |
| `rebuild` | The declared rebuild command failed, ran past the 540-second limit, or did not rewrite a named generated file. It is posted only from a round with no other conflict left, so it never blames the build for a source still in conflict. Nothing was merged or pushed, and it is not a design conflict. | whoever keeps the repo's build | a new commit on the branch or the base branch |
| `declaration` | `.github/bureau/conflict-paths.json` on the base branch breaks the contract; the report names the first thing wrong. No conflict round in the repo merges until it is fixed there. | whoever keeps the repo | a new commit on the base branch (or the branch) |

`standing --comments-file <file> (--worker-login <login> | --any-bot) --head <sha> --base-sha <sha>`
answers whether a stop already stands. It has two callers: the round that
posts a stop asks it so each stop is posted once, and the fix job's step 6c
(`scripts/resolve_fix_pr.sh`, DRE-10638) asks it so a dispatch on a pull
request whose stop still stands ends before checkout. It reads the comment
record `gh api --paginate --slurp` writes, through
`fix_context.flatten_pages`. With `--worker-login` it reads only comments by
exactly that login. With `--any-bot` it reads every comment whose `user.type`
is `Bot` and never a person's — the reading step 6c uses, because a stop is
posted on the job's pool-selected `GH_TOKEN` like the draft note and the
stacked note, so its author is whichever of the pool's four App identities ran
the round (the DRE-7506 reading of a hold). A
`drawings` stop stands for its head whatever the base does (`yes drawings`). A
`rebuild` or `declaration` stop stands only for its head **and** its base,
because its fix can land on the base branch (`yes rebuild`, `yes declaration`).
Otherwise it prints `no`.

### How a stopped round reports (DRE-10639)

When the declared merge answers `stop`, every later step of `agent-fix.yml`
that does work stands down (`steps.conflict_paths.outputs.answer != 'stop'`
in its `if:`): no attempt is announced, no agent starts, nothing is pushed,
and an operator-decision restart posts no receipt and moves no card. The one
step that runs is `Report the conflict stop`. It reads the thread on the pool
reader token and asks `standing` about the checkout's head and
`origin/<base_ref>`. When it prints `no`, the step posts the report unchanged
as the pull request comment on the worker App's token (the login `standing`
is given, so the next run finds it), one plain comment on the card naming
the pull request and the cause, and a `NO WORK DONE` line in the run's
summary. The card is not moved and gets no label. A pull request with no card
gets no Linear call; its comment ends with the `fix-no-card:` line after a
blank line. No `🔀 Conflict resolution` marker and no `pushed no new commit`
comment is written, so neither the five-round conflict budget nor the
convergence halt moves.

## Every server-side merge reads it first

A pipeline path that merges a pull request's base into it on GitHub's servers
has no checkout, so no drawing check and no rebuild. GitHub merges only a
branch it can merge cleanly, so a drawing both sides changed on different
lines would be merged there line by line, and the pre-push `guard` would never
see it. So every such path reads this declaration before it merges (epic
DRE-10648):

- the merge gate, `scripts/evaluate_and_merge.sh` (DRE-10897): its fork
  refresh, its current-main refresh, its out-of-date update (the
  `PUT …/pulls/<n>/update-branch` calls) and its own `gh pr merge`;
- the sweep's stale-merge-ref refresh (`scripts/reconcile.py`
  `_refresh_one_merge_ref`, DRE-10898);
- hygiene's branch refresh (`scripts/hygiene_prs_held.py` `branch_refresh`,
  DRE-10898).

When a declared design source or generated file changed on both sides since
the merge base, none of them makes the merge. Each logs one `server-merge:`
line naming the path and leaves the pull request to the conflict round, which
merges by this declaration in a checkout:

- **The merge gate** dispatches the fix loop. Where the repo requires the
  current main, it gives the merge slot back. A `dependabot/*` pull request
  gets one note per head instead, saying a person clears it with
  `@dependabot recreate` or by closing it.
- **The sweep** dispatches the fix loop through its conflict pass's own
  dispatch, with the same draft, human-park and per-pull-request busy rules.
  A declined pull request takes none of the pass's three refreshes, because
  it posts no refresh receipt and would otherwise be declined again on every
  pass and hold a slot each time.
- **Hygiene** makes no update and posts nothing, because it may not dispatch
  the fix loop — the sweep's conflict pass starts the round for that pull
  request within one sweep. That pass asks the reader about every open agent
  pull request that is `BEHIND` with a red check, and dispatches the fix loop
  for one it declines.

The merge slot's holder (DRE-10713) is skipped before the reader is asked, in
the sweep and in hygiene alike.

A compare at GitHub's 300-file limit may hide a declared path changed on both
sides past the files it lists. Such a pull request is declined too, unless the
other side lists no files, or lists fewer than 300 and names no declared path.
The conflict round decides it with a checkout.

A read that fails answers `unknown`. The path then makes no merge and
dispatches nothing that time, and the next run reads again. A base with no
declaration (an HTTP 404) changes nothing: each path merges exactly as it did
before.

The reader is `scripts/server_merge_check.py` (DRE-10895):
for one pull request and without a checkout, it reads this file from the
base's tree and the two compare listings, and answers `clear`, `declined`
(a declared path changed on both sides, or a compare at GitHub's 300-file
cap that could hide one) or `unknown` (a read that failed). The fix loop's
dispatch, `scripts/resolve_fix_pr.sh`, asks it when it picks a mode
(DRE-10896): a pull request that is not `DIRTY` but is `declined` goes to
the conflict round exactly as a `DIRTY` one does, although GitHub does not
report it `DIRTY`. So the round the gate or the sweep sends there merges by
this declaration. `clear` and `unknown` leave the mode as GitHub's merge
state picks it, and a `DIRTY` pull request is not asked.
