# The name guard's push row, reworded (DRE-9819)

DRE-8174's proof closed with one row it could not observe as worded: the guard
on the record's own push. The guard did everything the epic (DRE-8163) built.
The row asked for one line the guard was never meant to print. This note
rewords the row and reads it against the record that is already merged.

This is not a proof record. It is not on an `agent/DRE-<n>-proof-record`
branch, so the proof merge gate does not read it. The record itself,
`docs/name-guard-proof.md` (merged in #1645), is not edited.

## The row as DRE-8174 worded it

> The guard on this record's own push: when the run pushes `agent/DRE-<this card>-proof-record`, git prints the pre-push hook's lines, and the record quotes them exactly as printed — one opening `name-roster: ok —` with the people and form counts, one opening `name-guard: self-test ok —` naming the role it redacted to, and one opening `name-guard: ok —` with the number of lines read — none of which carries a name. A push that printed a `refused` line is recorded with that line and the row is `Not met.`.

The record read it `Not observed. cause: misdescribed`.

## Why it is misdescribed

Three facts in the repository settle it.

1. **The hook runs one command, and that command prints only `name-guard:`
   lines.** The `Install the name guard` step in
   `.github/workflows/proof-task.yml` writes a pre-push hook that runs
   `name_redact.py guard --pre-push …` and nothing else. In
   `scripts/name_redact.py`, `_guard` reads the roster itself, through
   `name_roster.read`, and every line it prints opens with `name-guard:`.
2. **`name-roster: ok — …` is printed by one command only,
   `name_roster.py check`** (`main` in `scripts/name_roster.py`). No hook and
   no workflow runs it. `config/proof-reach.json` already declared that tag as
   printed by "every `check` run".
3. **The `self-test ok` line already shows the roster read.**
   `_run_self_test` in `scripts/name_redact.py` runs only after `_guard` has
   read the roster in full. When the roster cannot be read, `_guard` prints
   `name-guard: … — roster unreadable: <reason>` and returns before the self
   test, so `self-test ok` is never printed.

So the reworded row needs no `name-roster:` line, and no run has to execute
`name_roster.py check`. The roster is read by the hook, under the worker token
that `Install the name guard` writes into it as `GH_TOKEN`. That token's App
reads the organization's members. The proof's read identity could not stand in
for it: it lacks `members: read`, and the record shows `check` under that
identity printing `name-roster: unreadable — github members`.

## The reworded row

> The guard on the record's own push: when a proof run pushes `agent/DRE-<card>-proof-record`, git prints the pre-push hook's lines, and the record quotes them exactly as printed — one opening `name-guard: self-test ok —` naming the role it redacted to, then one opening `name-guard: ok —` with the number of lines read — and neither carries a name. A push that printed a `refused` or `roster unreadable` line is recorded with that line and the row is `Not met.`.

## The reading

No new proof run was dispatched. The reading is taken from DRE-8174's approved,
merged record, `docs/name-guard-proof.md` on `main`. It is not a new
observation.

- The run: Proof Task run 47997177250, attempt 2.
- The push: `git push -u origin agent/DRE-8174-proof-record` with the worker
  token, commit `78457ea2`, 2026-12-07 22:09 PT, exit 0, `* [new branch]`.
- The pre-push hook's lines, exactly as the record quotes them:
  - `name-guard: self-test ok — 1 form refused, redacted to [the CEO]`
  - `name-guard: ok — 36 lines read, nothing to refuse`
- Neither line carries a name. No `refused` or `roster unreadable` line was
  printed.

On that reading, the reworded row reads `Met.`.
