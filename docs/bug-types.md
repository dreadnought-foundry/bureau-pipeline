# Bug types — one label from the CEO's list, counted per project (DRE-10070)

Every bug gets a type from a short list the CEO approved, and the pipeline
counts open bugs per project by type. The list lives once, in
`config/bug-types.json`, and `scripts/bug_type.py` is its one reader and the
one writer of a bug's type.

## The list

| slug | name | what it covers |
| -- | -- | -- |
| `broken-build` | Broken build | main went red, or a check that guards a merge or release failed |
| `wrong-on-screen` | Wrong on screen | the console shows a wrong status, number or word |
| `copy-drift` | Copy drift | a file copied from another repo fell out of step with its source |
| `wrong-pipeline-decision` | Wrong pipeline decision | the pipeline held, routed, reported or alarmed wrongly |
| `missing-setup` | Missing setup | a repo or project was set up without something the others carry |
| `other` | Other | fits none of the above |

This table is a copy for reading. The file is the source, and
`bug_type.TYPES` and `bug_type.definitions()` read it in its order.

## Where it came from

The plan of DRE-9958 built the list from the 15 bugs finished in the 30 days
to 2026-12-10 — 8 broken build, 2 wrong on screen, 2 copy drift, 2 wrong
pipeline decision, 1 missing setup — and put it to the CEO as the plan's one
question. No signed console answer from him is on DRE-9958. He approved the
plan without naming another list, so the plan's list stands. The file's
`decided` is that approval: DRE-9958's move from Green Light to In Progress,
2026-12-09 19:10 PT, read off its Linear history. The same answer is recorded
on the parent epic, DRE-9945, in a comment that opens `🐞 bug-types:`.

`other` is always in the list, so every bug can have a type. A file without
`other`, with a repeated slug, with a missing key, or with `decided` not in the
form `YYYY-MM-DD HH:MM PT` raises when it is read.

## The label

A type is the card label `bug-type:<slug>`.

- `bug_type.type_of(card)` is the slug of the card's ONE `bug-type:` label
  when that slug is in the list. A card with no such label, two of them, or
  one outside the list has no type.
- `bug_type.set_type(identifier, slug)` leaves the card carrying exactly
  `bug-type:<slug>`, every other `bug-type:` label taken off, through
  `linear_ops.add_label` and `remove_label`. It posts no comment. A slug
  outside the list is refused before any request is sent.

## The count

`bug_type.count(cards)` counts, over the cards labeled `Bug`, each project's
bugs by type. The project is the card's standing Bugs and defects initiative's
project (`bug_initiative.project_of`, DRE-10067). A bug with no routable
`repo:` label is under `unrouted`, and a bug with no valid type is `untyped`.

`python3 scripts/bug_type.py count` reads today's open cards off the read
door's board and prints one line per project with an open bug, then a total:

    bug-count: atlas · Bugs and defects — broken-build 2 · copy-drift 1 · untyped 2
    bug-count: portico · Bugs and defects — other 1 · untyped 1
    bug-count: unrouted — wrong-on-screen 1 · untyped 1
    bug-count: 9 open bug(s) across 3 project(s)

Projects go in `config/repo-map.json`'s order with `unrouted` last. Types go in
the file's order with zeros left out, `untyped` last. The total's project count
is the number of lines above it, `unrouted` included. The command exits 3 when
the board cannot be read, and prints no count then.

## A type routes nothing

Only the level routes: the sweep and the groomer act on a bug's confirmed
`bug-level:` (`docs/bug-levels.md`). A type changes no lane, no queue and no
batch. It says what kind of bug a project keeps getting.
