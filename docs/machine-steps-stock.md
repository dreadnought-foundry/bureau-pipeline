Stock from docs/hand-work-list-2026-12.md, read at 2026-12-07 10:40 PT: 4 machine-step cards.

# The machine-step stock, card by card (DRE-9731)

Epic DRE-9716 makes a machine step a typed row in a pull request, applied after merge by fixed code with a receipt (`scripts/machine_steps.py`). This record is that epic's stock: every card `docs/hand-work-list-2026-12.md` (DRE-9723) classes `machine-step`, whatever its `hand-step:` label says. Any card the list classes otherwise has no row here. Each stock card's title, description and whole thread were read again from Linear on 2026-12-08, the build time, and each was given one of five stock classes:

- `rows` — every step is a `variable`, `bot-pr`, `linear-admin` or `workflow` op of `config/operator-do.json`, on a `dreadnought-foundry/` repository, quoted in the card's own text. Its rows files carry `"continues": null`. The `Close` cell is what `operator_do_ops.close_rule` answers over the card's title and description: `record-outcome`, `card-done` or `own-pr-merge`, or `none — <reason>` when the card names no close. Then its receipt, read on the card, is what shows the step done.
- `part-rows` — some steps are ops and at least one is not. Every rows file of the card carries `continues`, and the `Close` cell reads `continues — <the steps that stay>`, the same words as `remains`. No receipt closes such a card.
- `no-op` — no op covers it. The step and the op it would need are given below the table. No card is filed for it.
- `closed` — the card was Done or Canceled at build time. No rows file.
- `not-a-machine-step` — read in full, the step is a kept act, a deploy, production data, a script or the CEO's own sign-in after all. Its deciding sentence ends `; disagrees with the list`.

The `Deciding sentence` is quoted word for word from the card. The `Next step` cell is `—` on every row: this card files no follow-up card, and the column stays because the epic's PROOF reads it. This repository is public, so a private value in a `Deciding sentence` or `Close` cell, or in this record's quotes, would be replaced by its marker (`<redacted-email>`, `<redacted-aws-account>`, `<redacted-secret>`, `<redacted-phone>`, `<redacted-contact>`). None was needed. The raw Linear reads were kept under the build runner's `$RUNNER_TEMP` only and are not committed. `tests/test_machine_steps_stock.py` holds this file to the list and to its shape.

By stock class: `rows` 0, `part-rows` 0, `no-op` 3, `closed` 1, `not-a-machine-step` 0.

| Card | Label | Stock class | Deciding sentence | Rows file | Close | Next step |
| -- | -- | -- | -- | -- | -- | -- |
| DRE-9695 | hand-step:machine | closed | **Operator step:** cancel this card in Linear and leave one comment saying it was closed on the CEO's signed console answer of 2026-12-07 07:18 PT ("either close it or remove the proof"). | — | — | — |
| DRE-9414 | none | no-op | A demo card for the Initiatives proofs (DRE-8280). | — | — | — |
| DRE-9383 | none | no-op | A demo card for the Initiatives proofs (DRE-8280). | — | — | — |
| DRE-5774 | none | no-op | Nothing else is posted to this card, and it is never built. | — | — | — |

## Every card left, with its reason

- **DRE-9695** is `closed`. It was in Canceled at the build-time read. The operator session canceled it on 2026-12-07 at 11:55 AM PT, with the comment its operator step asked for, naming the CEO's signed console answer of 2026-12-07 07:18 PT. Its one step is done. Canceling a card that is not a sandbox fixture is not an op either: `sandbox-card-cancel` takes only a title that opens `SANDBOX FIXTURE (`.
- **DRE-9414** and **DRE-9383** are `no-op`. Each is one of the seeded `Demo · ` cards on `agent-bureau-demo` that the Initiatives proofs read, and neither names a step. Its whole description is its deciding sentence and its title, and its thread holds one watchdog notice. **The step:** none is named on the card. What ends a seeded demo card is the seed's own `--cleanup` mode (DRE-8280: "`--cleanup` archives everything it made"), run once the Initiatives proofs no longer read it. **The op it would need:** a `linear-admin` op that archives or cancels a `Demo · ` card on `agent-bureau-demo`. `config/operator-do.json` has none: its two sandbox ops file and cancel only a title that opens `SANDBOX FIXTURE (`. Each stays in Hand-work as the seed left it.
- **DRE-5774** is `no-op`. It is the hygiene agent's standing summary card. It carries two criteria. The first, "`HYGIENE_CARD` on bureau-pipeline names this card.", is a `variable` op, but it is done already: the bureau-pipeline variable `HYGIENE_CARD` read `DRE-5774` at the build-time read, set on 2026-10-04, and the hourly hygiene run posts its summary there. The second, "The card holds only hygiene summaries.", is the step that stays, and every op would break it, because a rows file's receipt is a comment on its card. **The step:** to hold only hygiene summaries, which the hourly hygiene run (`hygiene.yml`) already does by posting nothing else. **The op it would need:** none. The machine that does it is the hygiene run, and no row is written for the card, so no receipt lands on it. The card is never closed: it stays in Hand-work as the standing card its description makes it.

None of the four is `rows` or `part-rows`, so this pull request writes no stock rows file, and no receipt will close a stock card. The four rows files under `.github/bureau/machine-steps/` are the sandbox fixture below.

## No switch step

None of the four stock cards names a `*_LIVE` switch. DRE-8173, which turns on `NAME_GUARD_LIVE` after an organization-level App permission grant, is classed `kept` (`github-org-membership`) on the list. So it is not in the stock, it has no row here, and nothing is filed for it. No rows file in this pull request sets a variable whose name ends `_LIVE`: a switch is armed by the sweep after its counted clean shadow runs (DRE-9720), never by a row.

## The sandbox fixture

Four rows files whose `card` is DRE-9731, one per kind, each with `"continues": null`. Every name they use is quoted in DRE-9731's own text, committed word for word as `tests/fixtures/machine-steps-fixture-card.md`.

- `.github/bureau/machine-steps/DRE-9731-fixture-variable.json` — on `dreadnought-foundry/agent-bureau-demo`, `variable-set` of `MACHINE_STEPS_FIXTURE` to `staged`, then `variable-list`, then `variable-delete` of `MACHINE_STEPS_FIXTURE`.
- `.github/bureau/machine-steps/DRE-9731-fixture-bot-pr.json` — on `dreadnought-foundry/agent-bureau-demo`, `branch-create` of `agent/DRE-9731-machine-steps-fixture` from `b6e39d8072b97e67564ac82afafd08d1650f7aa1`, the commit `main` pointed at when the file was written, then `file-put` of `machine-steps-fixture.md`, `pr-open` as a draft, and `branch-delete` of the same branch, which closes the draft.
- `.github/bureau/machine-steps/DRE-9731-fixture-linear-admin.json` — `sandbox-card-file` of `SANDBOX FIXTURE (machine-step rows) staged by a machine`, then `sandbox-card-cancel` of the same title.
- `.github/bureau/machine-steps/DRE-9731-fixture-workflow.json` — `workflow-dispatch` of `.github/workflows/self-reconcile.yml` on `dreadnought-foundry/bureau-pipeline`.

A dry run of `machine_steps.py apply` over the four, with `gh`, Linear and the grant read stubbed, would run 10 commands, 9 of them writes. DRE-9731's own text names `card-done`, so `close_rule` answers `card-done` for it, and the last fixture file to run clean closes DRE-9731 once the Machine Steps workflow runs live.

## DRE-9296 — the rows that read the Operator Agent

DRE-9296 (epic DRE-9275) is another epic's PROOF. Two of its rows read the Operator Agent, which has not run since 2026-11-30. This epic does not edit that card. It was in Done at the build-time read of 2026-12-08. A proof run that ends one of these rows as `misdescribed` closes with one fix card in `Intake` carrying the unmet rows (DRE-7952), and this section gives that fix card its words. Each replacement reads the Machine Steps receipt in place of the Operator Agent's.

**Criterion 2, quoted word for word:**

> The pipeline did a step and the holds ended: on a card that was in `Hand-work` classed `machine, kind variable`, `bot-pr` or `linear-admin` — on 2026-11-12, four such cards were open that the agent's own rules let it do (DRE-8637, DRE-8656, DRE-8946, DRE-8846), and this card is not dispatched until DRE-8748 and DRE-8927 have turned the agent and its steps on — the record quotes the Operator Agent's `🛠️ operator-agent: do` receipt naming the command it ran, then its `🛠️ operator-agent: do-close — closed` receipt carrying a wait-ended line that names that card's open holds, both posted after the release; it reads the card in Done; and it quotes the `operator-agent:` `closed` line from that close job's log, with the run's id.

**Replacement for criterion 2:**

> The pipeline did a step and the holds ended: on a stock card that `docs/machine-steps-stock.md` classes `rows`, the record quotes the `🧾 machine-step:` receipt posted after the release, naming each command it ran and ending `close: <rule>`; it quotes the `machine-step: <card> ran:` line for that command from that Machine Steps run's log, with the run's id; and it reads the card in Done.

**Criterion 5, quoted word for word:**

> A blocker went to its owner: the record quotes a `🧹 hygiene: hyg-blocker-owner` notice posted after the release that either carries a person owner's Linear profile URL (the mention form DRE-9293 writes) and a line saying it was routed to that person, where the record also reads that the URL is the blocking card's assignee's profile URL, or its creator's when unassigned; or, on a `Hand-work` card with no person owner, says it was routed to the Operator Agent and names its step's bucket and reason, and the record quotes that card's `operator-agent:` decision line from the first Operator Agent run after the notice, with the run's id.

**Replacement for criterion 5:**

> A blocker went to its owner: the record quotes a `🧹 hygiene: hyg-blocker-owner` notice posted after the release that either carries a person owner's Linear profile URL (the mention form DRE-9293 writes) and a line saying it was routed to that person, where the record also reads that the URL is the blocking card's assignee's profile URL, or its creator's when unassigned; or, on a `Hand-work` card with no person owner that `docs/machine-steps-stock.md` classes `rows`, the record quotes that card's `🧾 machine-step:` receipt posted after the notice, and the `machine-step: <card> ran:` line from that Machine Steps run's log, with the run's id.

The stock read here holds no `rows` card. So until a later pull request writes one, both replacements would read `Not observed.` on the live board.
