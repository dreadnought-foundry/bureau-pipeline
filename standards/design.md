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
with the release date-time under the version number, seen only on hover.

- **The block.** One account block at the foot of the side menu, the same in
  every app. It is ONE shared part of the one shared design library (the CEO's
  ask of 2026-12-16), taken from DeltaSolv's own block (DRE-11172) and never
  drawn again by an app: an app takes the part, it does not build its own.
  Where the library lives is the designer's plan for it, and this standard
  names no home for it. Until an app takes the part, it keeps what its side
  menu shows today.
- **Its six pieces, by these names:**
  1. **avatar** — the person's initials (`AM` for a person named `Alex`); a
     person glyph when the app knows no name;
  2. **name** — the first name: the preferred name the person set, else the
     first word of their full name; never an id;
  3. **version line** — small and gray, exactly `v{version} (build {build})`,
     for example `v83 (build 6ba22d6b)`; `{build}` is the short commit the
     app already shows; with no build known it reads `v{version}` alone;
  4. **release time** —
     `Released {Mon} {D}, {YYYY}, {h}:{mm} {AM|PM} {zone}`, for example
     `Released Dec 16, 2026, 11:35 AM PT`, in the viewer's own time zone, the
     zone named by its short generic name (what `Intl.DateTimeFormat` gives
     with `timeZoneName: 'shortGeneric'`: `PT`, `ET`). It is seen only while
     the version line is hovered or keyboard-focused, and keyboard focus can
     reach the version line. On a touch screen (`(hover: none)`) it is a row
     of its own under the version line instead, always shown;
  5. **What's new button** — opens the app's What's new panel, with a dot
     while something is unread;
  6. **Settings button** — opens the app's settings.
- **The word is "Released" in every app.**
- **The field.** `built_at` on the app's unauthenticated `GET /health` JSON,
  an ISO 8601 time with its offset, for example
  `"built_at": "2026-12-16T19:35:12Z"`, beside whatever release and commit
  fields the app already serves. It is stamped once, by the step that cuts the
  release, never at request time.
- **Missing means no time.** With `built_at` absent, empty, or not an ISO 8601
  time with an offset, the version line still shows and no release time shows
  anywhere — never a made-up or local-clock time. Each app holds this with a
  test.
- **What "Released" means when the build and the release are apart.**
  `built_at` is the moment the release now running was cut. Where an app
  builds a fresh image inside every release and never reuses one, the build
  and the release are minutes apart and the two words agree. Where a release
  can reuse an image built earlier, the build time could mislead by hours or
  days, so that app stamps `built_at` when the release is cut, as a setting on
  the running service, not when the image was built. Two cases are named, and
  there is no exception to the rule:
  - **the agent-bureau console** — its release reuses the image CI already
    built when the console's source did not change (DRE-2969 found one built
    eight hours earlier);
  - **the web-service release lane every new app gets** (agent-bureau's
    `scaffold/lanes/web-service.sh`) — it builds one image per commit and
    reuses it when the same commit is released again, as on a rerun after a
    failed release, which can come a day later. So the lane writes `BUILT_AT`
    onto the running service when it cuts the release, never into the image.
- **A rollback that cuts no release clears the time.** When a rollback puts an
  earlier release back without cutting a new one, the version line names the
  earlier release and the time is cleared, never left at the newer release's
  time. The version shows with no time until the next release stamps a fresh
  one.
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
