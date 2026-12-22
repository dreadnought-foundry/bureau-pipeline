# Why the daily model adoption never offered Claude Opus 5.6 on its own (DRE-11847)

Epic DRE-11829 asks why the pipeline's own daily model adoption
(`.github/workflows/model-adoption.yml`) filed no card for Claude Opus 5.6 before the
CEO asked for it on 2026-12-21 at about 5:00 PM PT. This record answers that. Every
fact below was read in DRE-11847's own run, on 2026-12-21 between 8:40 PM and 9:10 PM
PT (2026-12-22 04:40–05:10 UTC), and each is quoted from where it was read. The
sources are the Actions run logs (`gh run view <run> --log --job <job>`), the Linear
cards, and commands run in this checkout. Times are Pacific Standard Time (UTC−8),
with UTC in brackets where a log gives it.

## 1. The last scheduled run before the CEO's ask did not see the model

The last scheduled `Model adoption` run before the CEO's ask was
[50750605285](https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/50750605285).
It was created on **2026-12-20 at 11:22 PM PT** (2026-12-21 07:22:11 UTC), event
`schedule`, on commit `f201e1e8`. Its `classify` job (156606431420) logged this from
the catalog step at 11:22 PM PT (07:22:26 UTC):

```
wrote /home/runner/work/_temp/catalog.json (14 models)
```

It logged this decision table at 11:22 PM PT (07:22:28 UTC). The table names no
Opus 5.6 id:

```
| Candidate | Rule | Reason |
|---|---|---|
| `claude-opus-4-7` | ignore | claude-opus-4-7 is not newer than claude-opus-5-5, the newest opus rung we run (2026-04-14T00:00:00Z against 2026-09-21T16:24:00Z) |
| `claude-opus-4-6` | ignore | claude-opus-4-6 is not newer than claude-opus-5-5, the newest opus rung we run (2026-02-04T00:00:00Z against 2026-09-21T16:24:00Z) |
| `claude-opus-4-5-20251101` | ignore | claude-opus-4-5-20251101 is not newer than claude-opus-5-5, the newest opus rung we run (2025-11-24T00:00:00Z against 2026-09-21T16:24:00Z) |
| `claude-haiku-4-5-20251001` | ignore | claude-haiku-4-5-20251001 is a haiku model, a line no ladder runs, and it is older than every rung on every ladder (2025-10-15T00:00:00Z against the oldest, claude-sonnet-4-6 at 2026-02-17T00:00:00Z) |
```

**The id was not in the catalog that run read.** The table lists every id in the
catalog that no group of the home names, and `claude-opus-5-6` would have been one.
The next run read 16 models where this one read 14, and its two new rows are
`claude-opus-5-6` and `claude-sonnet-5-6` (section 2). That run gives both a
`created_at` of `2026-12-21T00:00:00Z`, which is 4:00 PM PT on 2026-12-20, before
this run started. So the date the catalog carries predates this run, but the Models
API did not yet list either model when this run read it at 11:22 PM PT. The home this
run read was `model-home: read — written 2026-12-03T07:33:32Z by daily-adoption`.
Every row is `ignore`, so the run had no `ask` and filed no question card.

## 2. Every later run, and what it did with the Opus 5.6 id

One run of the workflow came after the CEO's ask, and it is the only later run as
of this reading. `gh run list --workflow model-adoption.yml --limit 3`, read at 9:05 PM
PT, lists it first, with 50750605285 second:

[50951598245](https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/50951598245)
was created on **2026-12-21 at 6:11 PM PT** (2026-12-22 02:11:39 UTC), event
`workflow_dispatch`, which means a person started it by hand. It ran on commit
`251f01c7` with `DRY_RUN: false`. Its `classify` job (157292080083) logged, at
6:11 PM PT (02:11:57 UTC):

```
wrote /home/runner/work/_temp/catalog.json (16 models)
```

Its table, at 6:11 PM PT (02:11:59 UTC), gives the Opus 5.6 id the rule `ask` with
this reason:

```
| `claude-opus-5-6` | ask | no declared price — claude-opus-5-6 is newer than claude-opus-5-5 (2026-12-21T00:00:00Z against 2026-09-21T16:24:00Z) but config/model-prices.yaml declares no price for it, and a price is never guessed |
| `claude-sonnet-5-6` | ask | no declared price — claude-sonnet-5-6 is newer than claude-sonnet-5-5 (2026-12-21T00:00:00Z against 2026-09-28T00:00:00Z) but config/model-prices.yaml declares no price for it, and a price is never guessed |
```

Every other row was `ignore`, the same four as in section 1, so the run had no
`adopt` candidate: no trial ran, no pin step ran, and nothing was written to the
home. Its `Ask the CEO — one question card per candidate` step filed both `ask`
question cards, at 6:12 PM PT (02:12:01 and 02:12:02 UTC):

```
created DRE-11893 https://linear.app/dreadnoughtfoundry/issue/DRE-11893/spending-decision-claude-opus-5-6-no-declared-price labels=repo:bureau-pipeline,needs-human,no-code,agent:devops lane=Planning
open-question-card: DRE-11893
created DRE-11894 https://linear.app/dreadnoughtfoundry/issue/DRE-11894/spending-decision-claude-sonnet-5-6-no-declared-price labels=repo:bureau-pipeline,needs-human,no-code,agent:devops lane=Planning
open-question-card: DRE-11894
```

These are the only question cards any run filed for a 5.6 model. Read from Linear at
9:05 PM PT, both were still open, in `Hand-work`:

- **DRE-11893**, `Spending decision: claude-opus-5-6 — no declared price`. DRE-11848's
  build closes it once that card's pull request carries the Opus 5.6 price. Its
  closing comment names epic DRE-11829 as the CEO's answer, and says the switch comes
  through the daily adoption and that the model should not be saved by hand on the
  models page first. DRE-11847 leaves the card open: a card closed before the price is
  on `main` is filed again by the next morning's run.
- **DRE-11894**, `Spending decision: claude-sonnet-5-6 — no declared price`. The plan
  comment of 2026-12-21 at 6:15 PM PT (02:15 UTC) on DRE-11829 asked question 3 as
  "Sonnet 5.6: leave it to its own price question, which is already waiting for you
  (my pick, one switch at a time), or add it here", and said "Approving the plan as it
  stands takes all three picks". The CEO approved it on 2026-12-21 at 8:38 PM PT
  (04:38 UTC; "Approved by Sid Conklin … via the console"), so the answer to question 3
  is the pick, answer A. Under answer A, DRE-11848's build leaves DRE-11894 alone. It
  stays the CEO's own question, and with no price on record the models page does not
  offer the model.

## 3. Whether the adoption could have adopted it

**It could not have.** The adoption's rule (`scripts/model_adoption.py`, the CEO's
rules of 2026-09-14) adopts a newer model of a family it already runs only when a
declared price shows it costs the same or less. `config/model-prices.yaml` on this
branch's base, commit `60f67380`, has no entry for either 5.6 model.
`grep -n "claude-opus-5-6\|claude-sonnet-5-6\|claude-opus-5-5:" config/model-prices.yaml`,
run at 9:05 PM PT, finds only:

```
71:  claude-opus-5-5:
```

So the rule is `ask` (`no declared price`), as run 50951598245's table says, and an
`ask` is a question for the CEO, never a switch.

The automatic pin raise was a second wall, behind the first. Even with a price, the
pinned Claude Code does not know the model, and the reader that finds a later release
could not read one. Both commands were run in this checkout on 2026-12-21. At 9:04 PM
PT (05:04:29 UTC):

```
$ python3 scripts/claude_code_pin.py supports claude-opus-5-6
supports claude-opus-5-6: no — Claude Code 2.1.321 does not list claude-opus-5-6, so it runs it on its unknown-model defaults
```

From 9:04 to 9:05 PM PT (05:04:36–05:05:46 UTC):

```
$ python3 scripts/claude_code_pin.py latest-supporting claude-opus-5-6
latest-supporting claude-opus-5-6: unknown — no model registry could be read out of Claude Code 2.1.345
```

A `supports` of `no` sends the candidate to the pin raise. That raise stops at
`unknown` and opens nothing, so the adoption would have stayed on Claude Opus 5.5. The
sibling pin-reader card, DRE-11846, teaches `claude_code_pin.py` the newer releases'
layout, so `latest-supporting` can answer `found`.

## 4. The thinking-off search

The epic reports that both 5.6 models refuse a request that turns thinking off. The
planner's search on 2026-12-21 found no such request. This run searched again on
2026-12-21 at 9:06 PM PT (2026-12-22 05:06:47 UTC). It searched this branch at commit
`d5b9b882`, which is `main` at `60f67380` plus this card's change, and the change adds
no thinking parameter. These are the three searches:

```
$ grep -rnE "MAX_THINKING_TOKENS|\"?thinking\"?\s*[:=]\s*\{?\s*\"?type\"?\s*[:=]\s*\"?disabled|thinking.{0,40}disabled|disabled.{0,40}thinking" scripts/ .github/ config/
.github/workflows/model-trial.yml:11:# `max_tokens` truncated answers, and it returned 400 when thinking was disabled
$ grep -rnE "MAX_THINKING_TOKENS" scripts/ .github/ config/ | wc -l
0
$ grep -rnE "[\"']thinking[\"']\s*:|thinking=|budget_tokens|--thinking|disable.?thinking" scripts/ .github/ config/
(no output; exit 1)
```

The one match is a comment in `model-trial.yml` about Opus 5's history, not a request.
`grep -rniE "thinking" scripts/ .github/ config/ | wc -l` counts 22 text lines, and
each one is a comment, a docstring or a token-budget constant. **Nothing in `scripts/`, `.github/`
or `config/` sets `thinking` to `disabled`, passes `MAX_THINKING_TOKENS=0`, or sends a
`thinking` parameter at all.** That matches the planner's result.

## Conclusion

Of these readings, only the automatic pin raise stopping at `unknown` was a defect in
the adoption, and DRE-11846 fixes it — the rest was the rule working as written, because
the last scheduled run's catalog did not yet list Opus 5.6 and the first run that did
found no declared price, so it asked the CEO instead of switching.
