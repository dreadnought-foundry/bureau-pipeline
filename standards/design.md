# Design standard — brand and UI fidelity

The rules for anything that produces a look: a brand from a business concept, a
UI screen, or a marketing asset. The craft bar is constant; the look is fresh
per concept.

## Brand from a concept (one source of truth)
- A brand is **derived, never one-off.** Intake a business concept into a
  **Brand Brief** (what it does · audience · positioning · 3–5 personality
  adjectives · references · name · constraints). If the concept omits a field,
  propose and confirm — never silently guess.
- Generate the **foundations once** as machine-readable **design tokens** (color,
  type scale, space, radius, elevation, motion). Every artifact — website,
  decks, social, app — inherits from the tokens. **If two assets disagree, the
  tokens win.**
- **One creative gate:** after the foundations are generated, the human picks one
  direction. Everything downstream is mechanical derivation from the locked
  tokens — coherent by construction.
- Deliver both: the `tokens` file (consumed by every artifact) AND the
  human-readable brand book documenting them.

## The quality bar (every brand inherits these)
1. **Coherent** — derive from the tokens; nothing one-off.
2. **Clean & intentional** — confident whitespace, no clutter.
3. **Accessible** — WCAG-AA contrast, legible type, responsive,
   keyboard-navigable. Non-negotiable.
4. **Restraint** — disciplined color (60/30/10) and motion (serves meaning,
   never decoration).
5. **Icons over words.** Linear is the north star: a compact progress ring
   ("5/13" closing a circle) beats "5 / 13 done · 8 left". When a label can be an
   icon + a number, make it one. Visual density over word density.

## The account block
Every app we build ends its side menu in the same account block. The CEO,
2026-12-16: this should be the standard approach for all of our applications,
with the release date-time under the version number, seen only on hover. Since
2026-12-31 it opens with the build in a small box.

- **The block.** One account block at the foot of the side menu, the same in
  every app. It is ONE shared part of the one shared design library (the CEO's
  ask of 2026-12-16), taken from DeltaSolv's own block (DRE-11172) and never
  drawn again by an app: an app takes the part, it does not build its own.
  Where the library lives is the designer's plan for it, and this standard
  names no home for it. Until an app takes the part, it keeps what its side
  menu shows today.
- **Its six pieces, by these names:**
  1. **avatar** — the person's initials: the first letter of the first word
     and the first letter of the last word of the person's full name,
     uppercased (`AM` for `Alex Morgan`); the first letter alone when the name
     is one word (`A` when only `Alex` is known); a person glyph when the app
     knows no name;
  2. **name** — the first name: the preferred name the person set, else the
     first word of their full name; never an id;
  3. **version line** — small and gray, the version alone: `{version}`, for
     example `1.4`, with no `v` in front. With no version known it reads
     `build {build}`, and with no build known either, `{hex}`. A copy on a
     developer's own machine says `local copy` in place of the version, and
     shows no build. What the three parts mean is in
     `standards/release-stage.md`, "Version and build numbers". An app that
     shows an older line, such as `v83 (build 6ba22d6b)`, keeps it until its own
     card changes it;
  4. **release time** — the last line of a small box that opens from the version
     line. The box holds two lines:
     - `Build {build} · {hex}`, for example `Build 12 · 0a1b2c3d`. `{hex}` is
       the first eight characters of the commit the app already serves on
       `GET /health` beside `built_at`, and `{build}` is the `build` it serves
       there. A part that is not known is left out and the known one stays. With
       no build known it reads `{hex}`, without the word Build; with no hex
       known, `Build {build}`;
     - `Released {Mon} {D}, {YYYY}, {h}:{mm} {AM|PM} {zone}`, for example
       `Released Dec 16, 2026, 11:35 AM PT`, in the viewer's own time zone, the
       zone named by its short generic name (what `Intl.DateTimeFormat` gives
       with `timeZoneName: 'shortGeneric'`: `PT`, `ET`).

     The box is seen only while the version line is pointed at, keyboard-focused
     or tapped, and keyboard focus can reach the version line. On a touch screen
     a tap opens it, and it stays open until a tap elsewhere. With nothing known
     to show, no box opens;
  5. **What's new button** — opens the app's What's new panel, with a dot
     while something is unread;
  6. **Settings button** — opens the app's settings.
- **The word is "Released" in every app.**
- **The field.** The release time is read from `built_at` on the app's
  `GET /health`, the moment the release now running was cut; its contract is
  the architecture standard's (`standards/architecture.md`, "The release time
  on `/health`"): who stamps it, when, and what a rollback does to it. It is
  held there, once, because the agents that serve the field and the critic
  that judges it carry that standard and not this one.
- **Missing means no time.** With `built_at` absent, empty, or not an ISO 8601
  time with an offset, the version line still shows and no release time shows
  anywhere — never a made-up or local-clock time. The box's first line stays.
  Each app holds this with a test.
- **A phone app has no corner.** Its version stands in Settings and opens a
  screen of its own: `standards/release-stage.md`, "Version and build numbers".
  It reads the build and the commit from the release it runs.
- **Never a dead control.** An app that has no What's new panel or no settings
  page yet shows no button for it until it does, and is named in the list
  below — never a button that does nothing.
- **Extras an app keeps.** An app may keep its own controls beside the six
  pieces (the console keeps its branch pill, its behind-main count and its
  collapse control), as long as the six pieces read as above.

Who has it, and who waits — so a gap is named rather than hidden:

- **DeltaSolv** — serves `built_at` (DRE-11170); its block (DRE-11172) is the
  one the shared part is taken from.
- **The agent-bureau console, Portico and Atlas** — serve `built_at` (epic
  DRE-11213); each takes the shared part through epic DRE-11232, once the
  library exists.
- **A new app** — serves `built_at` on day one from foundry's company
  template, whose release lane writes `BUILT_AT` onto the running service when
  it cuts a release (agent-bureau's `scaffold/lanes/web-service.sh`); the
  template takes the shared part through epic DRE-11232.
- **Drydock** — has no app yet (DRE-10773: it releases nothing and has no
  app; its repository holds the prototype). Its app takes the shared part from
  its first screen.
- **VeriCorr** — not on the pipeline since 2026-08-23 (DRE-2672). It waits on
  VeriCorr rejoining the roster through the one-file onboarding route; its
  account block is then its first card.

## The `**Design:**` card convention (LIVE)
- Every UI card carries a `**Design:**` line naming the EXACT exported screen
  PNG to build to (e.g. `console/design/images/screens/desktop/board.png`).
  Non-UI cards omit it — its absence is normal, never a defect.
- An approved design the console attached to the epic is a valid ref too:
  `<design folder>/approved/<initiative-slug>/<file>` — `.png`, `.jpg`,
  `.jpeg`, `.svg` or `.html` — under `console/design` or a root `design`. The
  epic's first UI card commits it from its Linear attachment, and every other
  card naming it is blocked by that card (`briefs/planner.md`, DRE-8304).
- **Engineer:** Read that PNG (it's a normal-sized export) BEFORE building, and
  match it — layout, structure, components, spacing, copy. Divergence requires
  explicit justification in the PR description.
- **Never open the multi-MB `.pen` source** or other large binaries — `ls -la`
  first; anything over ~256 KB floods context and kills the run. Read the
  exported PNG / text extract instead.
- **Critic/Verifier:** the critic compares a rendered screenshot to that PNG and
  blocks on a material mismatch (failing OPEN — repos with no design images
  skip). "Unit tests green" does not mean "looks like the design."

## Stack note
A public/marketing site may use Astro (evaluate before Next.js); an
authenticated cockpit is always the Vite SPA. The website's section/component
library is built from the tokens. See `standards/architecture.md`.
