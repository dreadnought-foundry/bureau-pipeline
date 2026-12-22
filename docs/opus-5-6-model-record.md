# Claude Opus 5.6: its id, its price and its effort levels (DRE-11848)

Epic DRE-11829 moves every Opus agent from Claude Opus 5.5 to Claude Opus 5.6. This
card records the model's id and price, each read from Anthropic's own pages in this
card's run, and sets the effort levels it runs at. It does not put the model in the
defaults in the code. The daily model adoption makes the switch: its next run after
this merges reads the price, trials the model, and writes it into the live model home
with Claude Opus 5.5 kept directly below it (DRE-11847).

Every fact below was read in this card's run, on 2026-12-22 between 07:05 and 07:30 UTC
(11:05 to 11:30 PM PT on 2026-12-21).

## 1. The model id

Read from Anthropic's models page,
<https://platform.claude.com/docs/en/about-claude/models/overview>, on 2026-12-22 at
about 07:08 UTC. Its "Latest models" table gives these rows, columns Claude Fable 5.2,
Claude Opus 5.6, Claude Sonnet 5.6 and Claude Haiku 5.5:

```
| [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) | $8 / input MTok, $40 / output MTok | $4 / input MTok, $20 / output MTok | $2 / input MTok, $10 / output MTok | From $0.10 / input MTok, From $0.50 / output MTok |
| Claude API ID | `claude-fable-5-2` | `claude-opus-5-6` | `claude-sonnet-5-6` | `claude-haiku-5-5` |
| [Default effort](https://platform.claude.com/docs/en/build-with-claude/effort) | `high` | `medium` | `medium` | `medium` |
| Claude API alias | `claude-fable-5-2` | `claude-opus-5-6` | `claude-sonnet-5-6` | `claude-haiku-5-5` |
```

The id is exactly `claude-opus-5-6`, the string the sibling cards and the adoption are
written against. Its display name on the same page is "Claude Opus 5.6".

**The catalog snapshot.** `models.json` gains one entry, written by hand:

```json
{
  "id": "claude-opus-5-6",
  "display_name": "Claude Opus 5.6",
  "created_at": "2026-12-21T00:00:00Z",
  "in_catalog": true
}
```

This run could not read the Models API: `ANTHROPIC_API_KEY` is empty in it, so
`python3 scripts/model_catalog.py snapshot models.json` was not run. The id and the
display name are quoted from the models page above. The `created_at` is the date the
Models API gave the model in the daily adoption's run
[50951598245](https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/50951598245),
job `classify` (157292080083). Read with `gh run view 50951598245 --log --job 157292080083`
in this run, it logged at 2026-12-22 02:11:59 UTC:

```
| `claude-opus-5-6` | ask | no declared price — claude-opus-5-6 is newer than claude-opus-5-5 (2026-12-21T00:00:00Z against 2026-09-21T16:24:00Z) but config/model-prices.yaml declares no price for it, and a price is never guessed |
```

The daily run reads the live Models API, not this file, so the snapshot's next refresh
replaces the hand-written entry with the API's own.

## 2. The price

Read from Anthropic's pricing page, <https://platform.claude.com/docs/en/about-claude/pricing>,
on 2026-12-22 at about 07:08 UTC. Its "Model pricing" table:

```
| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| Claude Opus 5.6 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |
| Claude Opus 5.5 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |
```

So `config/model-prices.yaml` declares `claude-opus-5-6` at `input: 4.00` and
`output: 20.00`, `source` the pricing page, `declared: 2026-12-22`. That is the same as
Opus 5.5 on both sides, not above it, so the adoption's rule answers `adopt`, not `ask`.

## 3. The answers built

The plan put three questions to the CEO on epic DRE-11829. The epic's description has
no `## Decisions from the CEO` block, and no comment headed as his, via the console,
was handed to this run. The plan comment asked "do you take my three picks?" and said
"Approving the plan as it stands takes all three picks." The epic's comments then
read "Approved by Sid Conklin (88c1b3e0-7031-70df-dae2-99dc7efea1ec) via the console".
So the answer to each question is the pick, answer A:

| Question | Answer built | What it sets |
| -- | -- | -- |
| 1. Builders' level | A | `effort_groups.workhorse: medium` |
| 2. Planning and review | A | unchanged: `effort_held` holds the planner, the critic and both plan critics at `high`, and `effort_agents.verifier` stays `high` |
| 3. Sonnet 5.6 | A | not in this card |

Both `config/models.yaml` and `CODE_DEFAULTS` gain `effort: claude-opus-5-6: medium`. Opus
5.6's own default is `medium`, and a model `effort` does not name gets no `--effort`
argument at all, so this entry is what lets the group, agent and held levels reach it.
Its own level is `medium`, the Builders', because it is the level the daily trial runs
the candidate at (`model-trial.yml` looks it up by id), and a trial at a level the
Builders will not run is not a trial of them. It is the last step of
`effort_resolution`, so it moves no role's level in the table below.

Which setting wins, per role, on `claude-opus-5-6` (`model_fallback.effort_resolution`:
held, then agent, then group, then model):

| Role | Level | Decided by |
| -- | -- | -- |
| engineer, frontend, devops, database-architect, fixer, repairer | medium | group (`effort_groups.workhorse`) |
| planner, critic, plan-critic-pre, plan-critic-post | high | held (`effort_held`) |
| verifier, medic | high | agent (`effort_agents`) |
| proof | high | group (`effort_groups.proof`) |

A group's level is not per model, so a build that falls to Opus 5.5 or Sonnet 5.5 also
runs at `medium`. The effort sweep (`config/effort-sweep.json`, 2026-12-22 to
2027-01-11) keeps the cohort's own level on its `held` arm (`effort_sweep.decide`), so
both arms of the `workhorse` cohort run at `medium` until 2027-01-11. The verifier, the
medic and proof keep a `held` arm at `high`. Their levels are the sweep's DRE-9766's to
set, and this card's tests read them off `config/models.yaml` rather than pin them.

`model_fallback.policy_errors` rule 9 used to refuse an `effort` entry for a model on no
ladder. It now also accepts a model `config/model-prices.yaml` prices: the home may run
it before the defaults in the code name it. An id with neither a ladder nor a price is
still refused, which is the typo check the rule exists for.

## 4. Why the defaults in the code still lead with `claude-opus-5-5`

On purpose. No ladder of `CODE_DEFAULTS` names `claude-opus-5-6`, for two reasons:

- **The adoption offers only a model the pipeline has never been configured with.**
  `model_adoption._known_ids` reads `model_fallback.KNOWN_MODELS`, which is every rung of
  the defaults in the code, and `classify_catalog` drops any id in it ("Not a candidate
  at all — an id we already run"). A ladder naming `claude-opus-5-6` here would make the
  adoption read it as adopted already. It would never trial it and never write the live
  home. `tests/test_model_fallback.py` (`Opus56IsLeftToTheAdoptionTest`) holds both
  halves.
- **A run that cannot read the live home selects on the defaults in the code**
  (`docs/model-choice-levers.md`), so a ladder naming the model there runs it before any
  trial. Read on `main` in this run: the pin is Claude Code 2.1.354, raised by hand by
  DRE-12046, and `tests/test_model_cli_support.py` holds `"claude-opus-5-6": "2.1.354"`
  in `AHEAD_OF_ADOPTION`. But the `stable` tag the fleet rides is at `32b0f80c`, which
  does not carry that raise (`git merge-base --is-ancestor 925dfeb7 stable` says no), so
  a fleet run still installs 2.1.321, which runs `claude-opus-5-6` on its unknown-model
  defaults, below full strength. The adoption waits for `stable` to carry the pin before
  it switches (DRE-11847), and the defaults in the code wait for the adoption.

DRE-11856 moves the defaults in the code to Opus 5.6, with Opus 5.5 directly below it,
after this epic's proof. Until then, a run that cannot read the live home runs Claude
Opus 5.5 at full strength.

## 5. Where `claude-opus-5-5` stays, and why

`git grep -l claude-opus-5-5`, run on this branch after the change, finds 75 paths. Each
is kept, for the reason of its category, using the plan's kept list (DRE-11856):

1. **The defaults in the code and the facts beside them, kept until DRE-11856 merges.**
   `scripts/model_fallback.py` (every ladder's Opus rung, both `reviewers_use` rules,
   its `effort` row, history docstrings), `config/models.yaml` (its `effort` row, both
   `reviewers_use` rules, history comments), `config/README.md` (history paragraphs and
   the effort example), `.github/workflows/plan.yml` (the ladder comment),
   `scripts/groom_judgement.py` (the rung history in the ceiling comment),
   `tests/test_model_cli_support.py` (Opus 5.5's own floor row, its history docstring,
   the made-up ladders of its own unit tests), `tests/test_groom_judgement.py` (Opus
   5.5's output cap row — it stays on the planner's ladder).
2. **Opus 5.5's own catalog and price entries — it is still a known, priced model:**
   `models.json`, `config/model-prices.yaml`.
3. **Dated records of what happened:** `docs/green-light-arrivals-proof-2026-10.md`,
   `docs/harness.md`, `docs/model-adoption-proof-2026-09.md`,
   `docs/model-choice-levers.md`, `docs/model-choice-proof-2026-10.md`,
   `docs/model-home-proof-2026-10.md`, `docs/proof-dre-6623-project-model-exceptions.md`,
   `docs/proof-shadow-sonnet-proof.md`, `docs/record-builder-bar-proof.md`,
   `docs/turn-cap-proof-2026-09.md`, `docs/untrusted-tags-run-line-proof-2026-12.md`.
   **New since the plan's search of 2026-12-22:** `docs/opus-5-6-adoption-reading.md`
   (DRE-11847's record of why the adoption never offered Opus 5.6, merged 2026-12-22)
   and this record, `docs/opus-5-6-model-record.md`.
4. **Code that reads past runs made on Opus 5.5:** `scripts/shadow_replay.py`
   (`UNKNOWN_BUILDER_MODEL`, the model the DRE-7304 unknown-builder reviews ran on),
   `.github/workflows/shadow-replay.yml` (that input's description),
   `tests/test_shadow_replay_unknown_builder.py`; `scripts/early_stop_census.py`
   (`OPUS_MODEL_PREFIX`, the census of builds run on Opus 5.5),
   `tests/test_early_stop_census.py`.
5. **Captured data:** every path under `tests/fixtures/` —
   `claude_code_pin/model-table-2.1.282.txt`, `claude_code_pin/model-table-2.1.284.txt`,
   `dre-6678-sent-back-2026-10-10/dre-6678.json`, `early_stop_census/runs.json`,
   `green-light-2026-10-10/dre-6042.json`, `green-light-2026-10-10/dre-6364.json`,
   `green-light-2026-10-10/dre-8752.json`, `groom-scorecard-week.json`,
   `groom-verdict-rows-3381b8d562a8.json`,
   `hygiene-done-records/model-adoption-proof-2026-09.md`,
   `hygiene-done-records/turn-cap-proof-2026-09.md`, `model-config-frozen/home.json`,
   `model-config-frozen/model-prices.yaml`, `model-config-frozen/models.yaml`,
   `new-test-recheck/bureau-pipeline-1030.json`,
   `planning_census/agent-plan-run-47602810196.log`, `proof_overdue/DRE-5357.json`,
   `proof_overdue/DRE-6673.json`, `refused-critic-control.json`.
6. **Tests that use Opus 5.5 as an example of a real, known model id and assert no
   ladder position:** `tests/build_started.py`, `tests/test_added_group.py`,
   `tests/test_agent_task_card_snapshot.py`, `tests/test_build_gate_sign_in.py`,
   `tests/test_card_snapshot.py`, `tests/test_check_agent_result_failed_delivery.py`,
   `tests/test_claude_code_pin.py`, `tests/test_dead_run_liveness.py`,
   `tests/test_dead_run_split_first.py`, `tests/test_dead_run_wait.py`,
   `tests/test_design_answer_handback_wiring.py`, `tests/test_early_stop_continue.py`,
   `tests/test_effort_sweep_census.py`, `tests/test_hygiene_done.py`,
   `tests/test_hygiene_holds.py`, `tests/test_model_adoption.py`,
   `tests/test_model_home.py`, `tests/test_model_trial.py`,
   `tests/test_no_test_pins_a_console_choice.py`,
   `tests/test_plan_critic_one_off_refused.py`, `tests/test_planning_census.py`,
   `tests/test_promoted_not_started.py`, `tests/test_proof_dispatch.py`,
   `tests/test_proof_dispatch_branch_record.py`, `tests/test_proof_overdue_act.py`,
   `tests/test_proof_run_state.py`, `tests/test_reconcile_orphan_draft.py`,
   `tests/test_sign_in_wait.py`, `tests/test_untrusted_tags_census.py`.

`tests/test_model_home.py` used `claude-opus-5-6` as its example of a model no release
prices. This card prices it, so that example is now a made-up `claude-opus-5-7`.
