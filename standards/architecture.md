# Architecture standard — the canonical system shape

The shape every agent builds within, and the load-bearing decisions that are
already settled. Build to these; don't relitigate them per card.

## The system (cards in, software out)
```
Linear card → relay Lambda → repository_dispatch on the product repo
  → thin stub workflow → reusable workflow in bureau-pipeline:
      agent-task   card → engineer/frontend/devops agent → PR (author = bureau-bot)
      qa-review    PR → adversarial critic → plain-English verdict
      verify       UI/multi-system PR → independent scenario test → PASS/FAIL
      merge-gate   CI green + verdict APPROVE → qa-bot merges (prelaunch: CI green
                   → merges unless the review found a serious fault, often
                   reviewed after — standards/release-stage.md)
      linear-sync  merge event → card Done (GitHub's truth, not an agent claim)
      plan         epic → collision-free sub-issues + plan comment
      medic        failed run → classify → retry once (never into a park or a
                   turn cap) → diagnosis agent → Linear
      reconcile    ~15-min sweep: dependency gate + WIP cap + unstick
      agent-fix    critic REQUEST_CHANGES / merge conflict → fixing agent
```
- **One source of truth:** the reusable workflows, briefs and standards live in
  `dreadnought-foundry/bureau-pipeline`; product repos carry only ~20-line stubs.
  **A merge here is not yet live in the fleet.** Each stub pins a channel ref
  (with a matching `pipeline_ref` so the workflow YAML and the scripts it runs
  come from the same ref): `bureau-pipeline` itself rides `@main`, as the
  canary, and every other repo rides the `expected_ref` agent-bureau's
  `config/pipeline-channel.json` gives it. The fleet rides `stable`, a moving
  tag this repo advances by itself to every harness-proven commit on `main`
  (`docs/self-hosting.md`), so a change lands for the fleet when the channel
  advances — not when the PR merges.
- **The relay is dumb** — it verifies the HMAC signature, drops replays/stale
  events, routes the repo (explicit `**Repo:**`/`repo:` → inferred → default),
  and dispatches. All intelligence and enforcement live in the GitHub workflows.

## The board (the lane contract)
```
Intake → Planning → Green Light → Queued → Hand-work → In Progress → In Review → Done
                                           off to the side: Triage
                                           terminal:  Canceled · Duplicate
```
- **`Intake`** — every writer that creates work writes here first.
- **`Planning`** — the card owes a decomposition; a build run that finds an epic
  inside a one-off hands it back here.
- **`Green Light`** — the CEO's "needs you" queue: a plan awaiting approval, and
  an agent escalation awaiting a decision, in one lane. An epic activates when
  the CEO moves ONLY the epic to `In Progress`.
- **`Queued`** — process-controlled: a card here carries a routing verdict, and
  the sweep promotes every card whose verdict it carries — FLEET to `In Progress`,
  the move the relay dispatches the run on, WORKBENCH and OPERATOR to `Hand-work` for a person, stamping
  each verdict's own marks: `operator-step` + `no-code` for OPERATOR, none for
  WORKBENCH (DRE-3385, DRE-5321, DRE-6227). `hand-built` is the CEO's mark,
  applied only when he asks, and nothing automatic writes it. PARKED stays,
  and a card carrying no verdict at all is refused.
  So is a card sent back since its verdict — one that has been in Intake,
  Green Light, Triage or a closed lane since — because a verdict approves one
  trip through Planning (`stale-verdict`, DRE-4962). One sent back from
  Green Light — its newest return to the queue came from there — is not left
  standing: a send-back means no, so the sweep moves it to `Intake` under a
  `sent-back-parked` notice, where it waits for a person (DRE-9986) — once
  any earlier hold on it, a blocker or its epic's, has cleared. It is of type
  `unstarted` because Linear draws a `backlog`-type column first whatever its
  position. It replaced the board's old `backlog`-type queue (DRE-4125): live
  on the board since DRE-6740, the planning exit's lane since DRE-6742, and the
  old lane retiring since DRE-6753 — the sweep drains any card in it into
  `Queued`, a card there is read as `Queued` through the contract's alias
  meanwhile, and the column stays on the board, empty, because Linear keeps a
  team's only backlog-type status.
- **`Hand-work`** — the person-work lane (DRE-5240): a card a person builds,
  never dispatched, never reported stalled, carried to `In Review` when its pull
  request opens. WORKBENCH and OPERATOR land here (DRE-5321).
- **`Queued` → `In Progress` → `In Review` → `Done`** — the build path. ONE review
  lane: `In Review` means "a pull request is open and being checked". The two
  lanes that preceded it were retired by DRE-2726 and deleted from the board and
  the contract by DRE-2818; no document may still name them. Until the flip
  (DRE-7120, 2026-10-18) the sweep promoted a FLEET card into `Todo` and the
  build started there. Nothing promotes into that lane now: the sweep drained
  it (DRE-7129), the state was deleted from the board on 2026-10-19, and its
  entry left the contract (DRE-7660).
- **`Triage`** — the BROKEN-CARD lane, and only that: an unroutable `repo:`
  label, an archived repo, a card the readiness guard returned three times. A
  card waiting on a judgement is not broken — that is `Green Light`.

The lane contract is DATA, not prose: `config/lane-contract.json` carries each
lane's entrance, exit, permitted writers and evidence; the guard, the sweep and
the integration harness all read it, and `docs/lane-contract.md` is rendered
from it. Read a lane there. Anything written about a lane anywhere else — this
standard included — is a summary that can drift, and the file is what the
pipeline actually enforces.

## The human contract
The CEO is non-technical for code and does only three things: **writes
cards/epics, approves plans (moves an epic to In Progress), reads plain-English
critic verdicts.** Nobody human reads a diff or clicks merge in the normal flow.

## Two-robot safety (enforced by identity)
`agent-bureau-bot` **authors** PRs; `agent-bureau-qa-bot` **merges**. Author ≠
merger is enforced by *different GitHub identities*, not a policy a bot could
ignore. Merge happens only on **CI green AND critic verdict APPROVE** — in a
`live` repo; a `prelaunch` repo merges on CI green unless the review found a
serious fault, and is often reviewed after (`standards/release-stage.md`) — and the card goes Done
off GitHub's merge event.

## Operator does DevOps (the load-bearing boundary)
Agents have **no cloud credentials.** The DevOps agent *authors* CDK / CI /
migrations / monitors and runs only credential-less checks (`cdk synth`/`diff`,
tests); the **operator runs every `cdk deploy`, migration, and rollout**.
Enforced by a hard classifier/permission block, not just a brief.

**The studio-machine exception (DRE-8486).** Build runs are unchanged: every
agent dispatched by the pipeline — build, fix, critic, verifier, proof and the
DevOps agent — still holds no cloud credentials, and the hard
classifier/permission block still applies to them. Nothing in this paragraph
gives a build run a credential. The one exception: a console conversation may
send a command to an operator-owned machine enrolled in the console's machine
roster, where a host program runs it as that machine's own separate, non-admin
OS user — never the operator's own account. That user holds its own cloud role
and its own source-control machine identity, never a person's. Its cloud role
is denied changing access (identity and permission writes, organization and
single-sign-on changes, and assuming or passing any other role), billing and
account settings, writing secrets and parameters and reading a secret's value
or an encrypted parameter's value, and stopping or changing the audit trail.
The deny on reading a secret's value covers a value kept in the cloud's secrets
store or in an encrypted parameter, and nothing else: a secret value kept
anywhere else — in a function's, a task's or a build project's settings, in a
stack's template or outputs, in a plain parameter or in a stored file — stays
readable, and the linked record names where. Until a signed Allow can hand a
deploy its own credential, it is also denied driving a stack or starting code
that runs under another role, and the linked record names which services and
why. These denies bind the role's own calls; what they do not reach — code that
already runs under another role — is stated in the linked record, with how it
is held. Its source-control identity is an organization member, never an
owner, with no administration, secrets, variables, members or environments
permission. Those acts stay with the operator. A command in a held risky class
— a class read from the same classes file the console's Auto check reads
(agent-bureau's `console/backend/desk-risk-classes.json`) whose entry does not
say `"held": false` — runs on the machine only with a signed, single-use,
expiring Allow bound to that exact command; without one the machine itself
refuses it, even when the console sends it. A class whose entry says
`"held": false` is still a risky class, and the machine runs a command in it
with no Allow; which classes those are is read from that file, never listed
here, and part 5 of the linked record says why. Not being held lifts only that
Allow check: it widens none of the permissions the machine's source-control
identity is denied above. The decision is recorded in
[`adr-studio-host.md`](https://github.com/dreadnought-foundry/agent-bureau/blob/main/architecture/decisions/adr-studio-host.md).

## Settled stack decisions
- **Vite + React SPA + shadcn/ui — NOT Next.js — for a gated cockpit.** SSR/SEO
  are irrelevant behind a login wall. Only a public/marketing site may reach for
  Astro (evaluate before Next.js). State via zustand, routing via react-router.
- **Auth proxy: httpOnly cookie in, Bearer out.** The SPA calls same-origin
  `/graphql`; the proxy promotes the cookie to a Bearer server-side. The token
  never enters the bundle. **Serve `/assets/*`, manifest, favicon UNGATED** — gate
  them and the browser gets HTML where it expects JS ("Failed to load module
  script") and nothing boots. curl misses this; tests must fetch a real
  `/assets/*.js` and assert JS content-type.
- **Backend: FastAPI + Strawberry GraphQL + SQLAlchemy 2.0 + Alembic + Postgres
  16, driven via psycopg3** (`postgresql+psycopg`, never a bare scheme). GraphQL
  for the UI, thin REST for agents; UPPERCASE enums; JSONB.
- **Multi-tenancy from day one:** `NOT NULL tenant_id` on every tenant-owned
  table from the first migration; a `TenantScopedStore` with **no WHERE-less
  methods**; identity→tenant via a `tenant_membership(sub, tenant_id, role,
  platform_operator)` table by Cognito `sub`, never a JWT custom claim.
- **AWS shape (CDK, us-west-2):** App Runner + Aurora Serverless v2 (RETAIN) +
  Cognito (invite-only) + Route53/ACM (CloudFront certs us-east-1). All infra is
  code in `infra/`.
- **Addresses follow one pattern (DRE-12193).** Staging puts `-staging` on the
  first part of the live address: `www-staging.<domain>`,
  `app-staging.<domain>`, `api-staging.<domain>`. An app Dreadnought keeps for
  itself gets no domain of its own: it is at `<app>.dreadnoughtfoundry.com`,
  with `signin.` and `api.` in front of that. The rules and the exceptions are
  in agent-bureau's
  [`adr-staging-addresses.md`](https://github.com/dreadnought-foundry/agent-bureau/blob/main/architecture/decisions/adr-staging-addresses.md)
  and
  [`adr-internal-app-addresses.md`](https://github.com/dreadnought-foundry/agent-bureau/blob/main/architecture/decisions/adr-internal-app-addresses.md).

## The release time on `/health` (DRE-11220)
Every app's account block shows when the release it is running was cut
(`standards/design.md`, "The account block", is the display half). This is the
field it reads, and it is the same in every app.

- **The field.** `built_at` on the app's unauthenticated `GET /health` JSON,
  an ISO 8601 time with its offset, for example
  `"built_at": "2026-12-16T19:35:12Z"`, beside whatever release and commit
  fields the app already serves. It is stamped once, by the step that cuts the
  release, never at request time. A server that does not know the time omits
  the field — never a request-time or made-up value.
- **The build number beside it (DRE-15387).** `build`, a whole number, for
  example `"build": 12`: the number the release script gave this release
  (`standards/release-stage.md`, "Version and build numbers"). The step that cuts
  the release stamps it together with `built_at`, and in a rollback it follows
  `built_at`: restored with the earlier release, or cleared. A server that
  doesn't know it omits the field. Anything but a whole number counts as not
  known. Each app adds the field with its own card; until then a line in the new
  form stands without a build. In the points below, "build" is the making of an
  image, not this number.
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
- **A rollback.** Where a rollback restores a release that carries its own
  `built_at` — a per-release image, or a revision whose `BUILT_AT` setting is
  restored with it — that earlier release's time stands, because it is the
  moment that release was cut. Where a rollback replaces the running release
  without cutting a new one and without restoring that release's own setting,
  the rollback step clears `BUILT_AT` on the running service, so the time is
  never left at the newer release's time. The version shows with no time until
  the next release stamps a fresh one.

## Naming rule that bites (DRE-1494)
Two disjoint vocabularies, never mixed:
- **Plan / Entitlement** = a per-tenant paid tier (DB `entitlement`, GraphQL
  `tenantPlan`). Use these for all tenant work.
- **Subscription / account / `costUsage`** = the **Claude/LLM billing** pool only
  (operator-gated). The bare words "subscription"/"account" are FORBIDDEN for
  tenant entitlements — a customer must never see the operator's Claude billing.

## Multi-project / scaling
The pipeline serves many product repos from one relay + one bureau-pipeline.
Onboarding a repo = copy the stubs, write `.github/bureau/overrides.md`, set the
secrets, install both Apps, register the slug with the relay (and mirror it
byte-for-byte into `validate_card.py` `VALID_SLUGS`). No silent killers: every
hard limit (Actions budget, LLM token pool, CI-red-on-main, migration drift)
gets a WARN at ~80% and a loud CRITICAL, in the console Alerts panel.

Fuller detail lives in `architecture/agent-bureau-architecture.md` and
`architecture/new-project-playbook.md` in the agent-bureau repo.
