# The automatic start's approval row, reworded (DRE-10183)

DRE-10078's proof closed with one row it could not observe as worded: who
moved epic DRE-9943 from Green Light to In Progress. Everything else in that
row was seen as worded. The row asked for the move to be made by a person, and
a move made on the CEO's console approval is never made that way. This note
rewords the row and reads it against the record that is already merged.

This is not a proof record. It is not on an `agent/DRE-<n>-proof-record`
branch, so the proof merge gate does not read it. The record itself,
`docs/auto-start-live-proof-2026-12.md` (merged in #1746), is not edited, and
DRE-10078 stays closed.

## The row as DRE-10078 worded it

> On bureau-pipeline's `main` at the release, read as the proof-reader identity, `config/auto-start.json` reads `live` true, `arms` `never` with its `arms_why` sentence, `decided_by` `the CEO` and a `decided` PT time; DRE-9943's Linear history shows its move from Green Light to In Progress at that same minute, made by a person and not by the pipeline's Linear user; and that move is earlier than the merge of every build card's pull request in this epic. The file's lines, the history entry with its author, and each merge time are quoted in PT.

The record read it `Not observed. cause: misdescribed`.

## Why it is misdescribed

The console holds only the fleet's Linear key, so whatever it writes to Linear
is authored by the pipeline's own Linear user, `Agent-Bureau`
(`scripts/spoken_thread.py`, lines 9-12). The CEO approves an epic by moving
it from Green Light to In Progress, and that lane move is what the pipeline
itself reads as the approval: `epic_cap._approval_entry` takes an epic's
approval to be its oldest entry into In Progress after its newest entry into
Planning, and `plan.yml`'s epic route reads the In Progress entry as
"approved — build". So a move made on the CEO's console approval is always
authored by `Agent-Bureau`. That is exactly what the record saw.

Nothing in that approval is signed, and nothing checks it as the CEO's. The
console's comment beside the move, `Approved by … via the console`, is written
on the same fleet key and carries no receipt, and any holder of that key could
write its text. `scripts/spoken_thread.py` verifies console ANSWER receipts
only (`console_receipt.ANSWER_SPEC`): the CEO's answers to a question
(DRE-3785), which is all that `standards/untrusted-content.md` (line 23) and
`briefs/engineer.md` (line 245) describe. Read through
`spoken_thread.voices`, the approval comment is labelled `the pipeline`.

What a row can ask for, then, is the record the pipeline itself keeps of an
approval, not a person's Linear account: the move, the console's comment
beside it, and the activate route's note opening `▶️ Epic activated`
(`epic_cap.ACTIVATED_NOTE`). That note is also the pipeline's own and
unsigned. It matters because it follows a real approval, while the sweep's
automatic start leaves its own `▶️ epic-started:` receipt instead.
`scripts/auto_start_replay.py` keeps the two apart for exactly that reason:
it discounts an In Progress entry that has `▶️ epic-started:` beside it, and
never one that has only `▶️ Epic activated`.

Recording the approval or the move under a person's Linear account is ruled
out, because it would make the console act as the CEO's own Linear account,
against that design. The product is right and is not changed: this note is
the whole of the fix, and no code, workflow, config or console change goes
with it.

## The reworded row

> On bureau-pipeline's `main` at the release, read as the proof-reader identity, `config/auto-start.json` reads `live` true, `arms` `never` with its `arms_why` sentence, `decided_by` `the CEO` and a `decided` PT time; DRE-9943's Linear history shows its move from Green Light to In Progress at that same minute, made by the pipeline's own Linear user, which in that same minute posted on DRE-9943 the console's approval comment opening `Approved by [the CEO]` and ending `via the console`, and after the move posted the activate route's note opening `▶️ Epic activated`; and that move is earlier than the merge of every build card's pull request in this epic. The file's lines, the history entry with its author, the approval comment and the activate route's note with their times, and each merge time are quoted in PT.

## The reading

No new proof run was dispatched. The reading is taken from DRE-10078's
approved, merged record, `docs/auto-start-live-proof-2026-12.md` on `main`. It
is not a new observation, and no Linear or GitHub read was made for it.

- `config/auto-start.json` at `f58b2389`, read as `GH_READ_TOKEN`:
  - `"live": true`
  - `"arms": "never"`
  - `"arms_why": "This switch does not arm itself. No count of clean shadow runs turns it on: the sweep's arm (DRE-9720, switch_reason.py arm) reads only config/switches.json, and this file is not a row there. The CEO switches it on after reading the replay of his past approvals posted on DRE-9938, beside the sweep's shadow lines."`
  - `"decided": "2026-12-09 19:10 PT"`
  - `"decided_by": "the CEO"`
- DRE-9943's history: `2026-12-09 19:10:07 PT Green Light -> In Progress`,
  actor `{'name': 'Agent-Bureau', 'isMe': True}` — the pipeline's own Linear
  user, at the `decided` minute.
- The approval comment: at `2026-12-09 19:10:06 PT`, one second before the
  move (the record words it "the same second"), that same user posted
  `Approved by [the CEO] ([sign-in id withheld]) via the console`. It opens
  `Approved by [the CEO]` and ends `via the console`.
- The activate route's note: at 19:11:54 PT, after the move, that same user
  posted `▶️ Epic activated (5 children)`. It opens `▶️ Epic activated`.
- The build merges, all later than the move:
  - `#1726 2026-12-09 20:14:34 PT`
  - `#1728 2026-12-09 22:01:24 PT`
  - `#1729 2026-12-09 23:02:52 PT`
  - `#1740 2026-12-10 17:12:19 PT`

On that reading, the reworded row reads `Met.`.
