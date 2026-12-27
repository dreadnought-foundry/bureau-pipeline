# Bug levels — P0 to P5, one label on the card (DRE-9962)

A bug's level is one label on its Linear card: `bug-level:P0` through
`bug-level:P5`. **The `bug-level:` label is the one source of a bug's level.**
It sits beside Linear's own priority field and never in it. Linear's priority
has five values with "none" among them, so it cannot hold six levels, and on
this board Urgent has meant "important" (DRE-4150). A Bug card's Linear
priority is left untouched.

The scale is agent-bureau's
[`adr-bug-priority-scale.md`](https://github.com/dreadnought-foundry/agent-bureau/blob/main/architecture/decisions/adr-bug-priority-scale.md)
(one of the five ADRs DRE-9315 recorded). Its six definitions — P0 Emergency, P1 Critical, P2 Major, P3
Minor, P4 Cosmetic, P5 Wish — are copied word for word into
`config/bug-levels.json`, with the commit they were read at, and
`bug_level.definitions()` returns them. This page restates none of them: read
the file or the ADR.

The config also says what each level does:

- `critic_confirms` — P0, P1 and P2: the levels the triage pass (DRE-9965)
  takes to the critic before it posts a receipt, read through
  `bug_level.critic_confirms`. This is the writer's rule, not a check on the
  read: `confirmed_level` does not look at how a receipt came to be, so any
  pipeline receipt naming the label's level confirms it.
- `front_of_queue` — P0, P1 and P2: a confirmed Bug card at one of these goes
  ahead of planned work.
- `groomer_batches` — P3, P4 and P5: a confirmed Bug card at one of these goes
  to the groomer, which batches related bugs together.

## Only a confirmed level routes

Anyone can put a `bug-level:` label on a card — `linear_ops` refuses no such
label and creates one on demand — so the label alone routes nothing. A level is
**confirmed** when the newest bug-level receipt in the card's comment window,
posted on the pipeline's own Linear key (the `PIPELINE` voice of
`spoken_thread.voices`), names the same level as the card's one label.

**The sweep and the groomer act only on the confirmed level, read through
`scripts/bug_level.py`:** `confirmed_level`, `front_of_queue` and
`batched_by_groomer`. They never act on `level_of`, which is the label as it
stands, confirmed or not. A filer's own label, or one typed by hand, routes
nothing. The pass that decides a level, the sweep and the groomer read and
write only through this module.

Every doubt reads as "no level":

- a card with no `bug-level:` label, or two or more, has no level;
- a card read with no comment window is unconfirmed;
- a receipt older than the newest `linear_ops.COMMENT_WINDOW` comments is out
  of the window, so the card is unconfirmed until the triage pass carries the
  receipt forward;
- a receipt from a person's Linear account, an integration, or a key Linear
  would not name is not a receipt.

**The console's data reads the same `bug-level:` label** from its synced copy
of Linear's labels. It does not import `bug_level`.

## What the sweep does with a level (DRE-9969)

The sweep (`scripts/reconcile.py`) routes a Bug card by its confirmed level
along two paths. **A Bug card's own Linear priority is not read by either,
so Urgent on a Bug card moves nothing.**

- **The promotion order** (`promote_ready`). Queued cards sort by tier, then
  card number: a confirmed P0, then P1, then P2; then Urgent cards that are
  not bugs; then everything else. So a bug with no confirmed level, or one at
  a confirmed P3 to P5, sorts in the last tier **even at Urgent**, behind
  every non-bug Urgent card. A front bug takes one `MAX_WIP` slot. A P2 waits
  at a full cap, and the sweep names it on
  `promotion: bug level P<n> card(s) held at the cap, gates not yet asked:`.
  A P0 or P1 does not wait — see "What the sweep does with P0 and P1" below.
- **The Urgent fast path out of Intake** (`advance_urgent_intake`). A Bug card
  at a confirmed P0, P1 or P2 is moved to Planning under the same rules,
  receipt opener (`urgent-fast-path:`), attempts and fleet-wide cap as an
  Urgent card, ahead of the Urgent cards — a P0 or P1 past that cap, below.
  A Bug card at a confirmed P3 to P5 is **not** moved, even at Urgent, and is
  left for the groomer. A Bug card with **no confirmed level is not moved
  either, even at Urgent**: it waits for the triage pass, which
  `.github/workflows/bug-triage.yml` (DRE-9967) runs every 15 minutes.
  **Intake is not a safe place to park a card you are building by hand if it
  is labeled `Bug` or raised to Urgent: the fast path moves it to Planning on
  its own unless it carries `hand-built` or an open pull request already names
  it** (DRE-11319). The pull request may be in any repository of
  `config/repo-map.json` — its head branch `agent/DRE-<n>-…`, or a closing
  line (`Closes`/`Fixes`/`Resolves DRE-<n>`) in its description. Every owner
  is searched on its own read-only token (`GH_OPEN_PR_TOKEN_<OWNER>`), and
  while any owner cannot be read no card moves that pass: a `DEGRADED:` line
  names the owner, the run stays green, and each card the pass would have
  moved gets one note saying the sweep could not check. Only the cards a pass
  could move are read, so the searches stay inside GitHub's 30-a-minute search
  limit however many cards wait. A card left for a person takes no slot under
  the cap, spends no attempt, and gets one note, once, saying why.

Every doubt in the list above therefore also keeps a bug out of both front
routes until its level is confirmed (or carried forward). When the sweep
cannot read who it runs as (`linear_ops.viewer_id()`), no receipt can be told
the pipeline's: every bug reads as unconfirmed for that pass, the failure goes
on the sweep's read-failure ledger, and the fast path's line for the bug says
its level could not be read this pass. A rate limit ends the pass instead.

## The receipt

`bug_level.set_level` is the one writer of a level. It leaves the card carrying
exactly the label it was given, takes every other `bug-level:` label off, and
posts one receipt:

```
🐞 bug-level: P<n> · <how> · run <run url>
```

`<how>` is exactly one of six (`bug_level.HOWS`). `HOWS` holds `lowered by
the critic` as a stem: `set_level` refuses it bare, and a lowering is always
written with the level it came from.

| `<how>` | When |
|---|---|
| `set by triage` | the triage pass set the level |
| `confirmed by the critic` | the critic confirmed a P0, P1 or P2 |
| `lowered by the critic from P<m>: <reason>` | the critic lowered a rating, and said why |
| `re-rated by the CEO` | the CEO's signed re-rating, below |
| `restored` | a level put back — the triage pass (DRE-9965) says when |
| `carried forward` | the level of a receipt that has fallen out of the comment window, re-posted with the label unchanged |

A caller writes a lowering as `set_level(card, "P3", "lowered by the critic
from P1", reason="…")`. A `how` outside the six, or a lowering with no reason,
is refused before any request. Outside an Actions run there is no run to name,
and the ` · run <url>` part is left off.

`bug_level.clear_level` takes every `bug-level:` label off a card and posts no
receipt.

## The CEO's re-rating

The CEO re-rates a bug by answering on the card from the console. The console
signs his words, and the comment's own first line is its heading — `Answer from
… PT:` or `Comment from … PT:` — so the level is read from **the first line of
his words under that heading**, which opens:

```
bug-level: P<n>
```

`bug_level.ceo_rerating` returns his newest level and when he said it. Only the
console-signed voice (`CEO_VIA_CONSOLE`) counts. The same words from a person's
Linear account, the pipeline or an integration are not his re-rating: a
re-rating overrides the critic, and a person's account is not verified as him
(DRE-3785). A console answer whose signature could not be checked, opening
`bug-level:` under its heading, means "cannot tell" (`bug_level.CannotTell`)
and never counts.

## The triage pass (DRE-9965)

`python3 scripts/bug_triage.py run [--dry-run]` decides each open bug's level.
It reads every `Bug` card in `bug_triage.LANES` — the lanes
`config/lane-contract.json` declares `live`, less Done, Canceled and
Duplicate — through the read door at fleet scope, and decides each card in
this order:

1. **The CEO's re-rating**, when it is newer than the card's newest receipt,
   is set `re-rated by the CEO`. No model is called. An unchecked one leaves
   the card alone and is logged `cannot tell`.
2. **No pipeline receipt:** any `bug-level:` label on the card is taken off
   first, then the triage call rates it. P3 to P5 is set `set by triage`. P0
   to P2 goes to the critic, which confirms it or lowers it; a raise, an
   unreadable answer or a model that cannot be reached sets nothing, and the
   card is tried again on the next pass.
3. **A receipt exists:** labels that differ from the newest receipt are put
   back `restored`, and a receipt that has fallen out of the comment window is
   posted again `carried forward`. No model is called.

When the comment window is full, the card's whole thread is read and decided
from. The prompts are `briefs/bug-triage.md`'s `## Triage` and `## Critic`
sections, with the six definitions appended from the config. With `--dry-run`
the models are asked and nothing is written. Every level line it prints opens
`bug-triage:`, one per write and one per card left alone:
`bug-triage: <card> · <outcome> · <level>`. Since DRE-10071 the same pass also
gives each bug a type and closes with the `bug-count:` lines
([bug-triage.md](bug-triage.md)). It exits non-zero only when the
board could not be read. The pass files no card, and nothing that files a bug
imports it.

## P0 and P1 skip the limits, and the Bugs and defects initiative (DRE-10067)

Two readers are added here. The automatic epic start and the epic cap act on
them since DRE-10068, and the sweep since DRE-10069 (below).

**P0 and P1 skip the limits.** `config/bug-levels.json` names them, as data,
in `skip_limits`. `bug_level.SKIP_LIMITS` is that list, `bug_level.skips(level)`
says whether a level is in it (None is not), and
`bug_level.skips_limits(card, viewer)` says whether a Bug card's *confirmed*
level is. It reads the level through `confirmed_level`, so every doubt in the
list above reads as no level here too: a `bug-level:P0` label with no matching
receipt, or a card read with no comment window, never skips.

**Every project has a standing Bugs and defects initiative.** The CEO accepted
the bug priority decision on 2026-11-14 (the ADR above, recorded on DRE-9945):
every project has a standing Bugs and defects initiative whose mandate does not
expire. That accepted decision is the mandate. It is recorded once, in
`config/bug-initiative.json` — one epic in motion, twelve cards an epic, no
kept acts, `ends` `standing` — and read by `scripts/bug_initiative.py`. No
Linear initiative is made and no signed mandate record is asked of him,
because one per project would re-ask a decision he has already made. A file
missing a key, with a dated `ends`, with `cards_per_epic` outside 1 to 12,
with `epics` not a positive whole number, or naming a kept act outside
`operator_rules.KEPT_ACTS` raises; nothing defaults.

- The projects are the keys of `config/repo-map.json`, in file order
  (`bug_initiative.projects()`), and a project's initiative is named
  `<project> · Bugs and defects` (`bug_initiative.name`).
- A card's project is its one `repo:` label whose slug, lowercased, is a key of
  the repo map (`bug_initiative.project_of`). No such label, or two naming
  different projects, is no project.
- `bug_initiative.initiative_of(card)` is the initiative a Bug card with a
  project sits under, in `epic_initiative.Initiative`'s shape, and None for any
  other card. `bug_initiative.mandate_of(project)` is that initiative's
  standing `mandate.Mandate`, and `bug_initiative.mandates()` holds one per
  project.

`python3 scripts/bug_initiative.py show` prints one `bug-initiative:` line per
project. The module sends Linear nothing and writes nothing.

## What the sweep does with P0 and P1 (DRE-10069)

A single Bug card for which `bug_level.skips_limits` holds — a confirmed P0 or
P1 — starts at once, on both of the sweep's routes, unless it names a kept act.

- **Promotion** (`promote_ready`). The WIP cap does not hold it. With the
  budget spent, or below zero because a cap was lowered under work in flight,
  it still meets every other gate — its
  blockers, the epic gate, the sign-in hold, the stale-verdict check and the
  live re-check — and when they pass it is promoted and dispatched as any
  FLEET card is. It takes its slot in the active total afterwards, so the
  cards behind it wait for room. A P0 or P1 bound for a person is carried to
  Hand-work as before; it never needed room. A repo whose `MAX_WIP` is 0 or
  less is idle: the pass skips promotion before `promote_ready` runs, so not
  even a confirmed P0 is promoted there.
- **The Intake fast path** (`advance_urgent_intake`). It is moved to Planning
  on this sweep whatever is left of `URGENT_SWEEP_CAP`: it takes a slot while
  one is left, and goes past the count once none is. Its receipt is the same
  `urgent-fast-path:` one, so it counts toward the cross-repo window. Every
  other rule still holds: an epic is never fast-pathed, a card sent back stays
  put, the CEO's exclusions on the groomer's standing card hold, a card moved
  in the window is not moved again, a card that carries `hand-built` or that
  an open pull request in any repository of `config/repo-map.json` already
  names stays in Intake for the person building it (DRE-11319), and the live
  lane read comes first.
- **A kept act takes the skip away.** A confirmed P0 or P1 whose title or
  description names a kept act (`auto_start.kept_act`, the automatic start's
  condition 4) gets neither skip. It is ordered and held exactly as a P2 is,
  and left to the CEO. The same holds for a card matching the CEO's
  destructive-go rule, and for one whose `**Kept act:**` line names something
  that is not a kept act, and for one that declares any other step for the CEO
  (`auto_start.card_step`, DRE-13771); the line says which it was. For what
  the sweep does with it, see `owner-step` in `docs/holds.md`. The card
  is asked with no mandate's allowance, as the sweep reads no mandate for a
  single card.

A `bug-level:P0` label with no matching receipt is no confirmed level, so it
skips nothing. Every line opens `bug-skip:` (`reconcile.BUG_SKIP_TAG`):

```
bug-skip: <card> <P0|P1> — promoted with the WIP cap full (<active>/<cap>)
bug-skip: <card> <P0|P1> — moved Intake → Planning past the per-sweep count (<used> of <cap>)
bug-skip: <card> <P0|P1> — no skip: names the kept act <act>; left to the CEO
bug-skip: <card> <P0|P1> — no skip: matches the CEO's destructive-go rule; left to the CEO
bug-skip: <card> <P0|P1> — no skip: names something that is not a kept act; left to the CEO
bug-skip: <card> <P0|P1> — no skip: declares a step for the CEO (<kind>); left to the CEO
bug-skip: <repo> — <k> confirmed P0/P1 card(s) in Queued, <s> promoted past the cap
```

The first prints per card the promotion moved past a full cap, `<active>` the
active total before it went. The second prints per card the fast path moved
past its count, `<used>` the window's receipts before its own. The four
`no skip:` lines print where a cap would otherwise have been skipped — the
promotion's WIP cap holding the card, or the fast path's count leaving it to
wait. The last prints once on every pass that reaches promotion — an idle
pass skips promotion and prints none — zeros included: `<k>` counts this
repo's confirmed P0 and P1 cards among the pass's promotion candidates (the
whole Queued lane on a full pass, the merged card's dependents on the
merge-triggered scoped pass), held ones included, and `<s>` those promoted
past the cap.
