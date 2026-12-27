# Infra deploy standard — what a product repo owes the shared infrastructure deploy

A held release deploys its own infrastructure change from GitHub Actions, never
from a person's Mac (DRE-10150, epic DRE-10145). bureau-pipeline's reusable
`.github/workflows/infra-deploy.yml` deploys one surface at one commit under
the repo's own infrastructure deploy role, assumed through OIDC. The release
train (DRE-10151) and the approval sweep (DRE-10155) start it; nobody runs it
by hand. `scripts/infra_deploy.py` is its driver, and its docstring is the full
contract. This page is what the product repo owes it. Written for whoever
writes a surface's infra script and its stub; it is not injected into an agent
role.

## 1. Declare the surface's infra script in release.json

A surface in `.github/bureau/release.json` declares
`"infra": {"script": "<path>"}`. A surface with no `infra` declaration is
refused before any role is assumed.

## 2. The infra script's two modes

`RELEASE_SHA` is in the script's environment in both, and so are
`LINEAR_RELEASE_KEY`, the role's credentials, and `PIP_CACHE_DIR` and
`npm_config_cache` (section 6).

The infra script runs on a clean checkout and installs, in each mode, the
dependencies of every directory it synthesizes or builds; the deploy sets up
the surface's Node and installs nothing (section 6). It signs in to a private
registry first when a lock file names one of its packages (section 3).

- **`bash <path> --surface <name> --plan <dir>`** creates the change sets and
  executes nothing. It saves what each changed stack holds now into
  `<dir>.previous/` for the rollback (below). It writes one `aws cloudformation describe-change-set`
  JSON per change set into `<dir>`. A stack with nested stacks is planned with
  `--include-nested-stacks`, and the plan mode writes every nested stack's
  change set too, read by the `ChangeSetId` its parent's change names, at any
  depth — because a delete inside a nested stack is visible only there. A
  nested change set the script does not write stops the deploy: the stop rule
  (`config/infra-stop-rule.json`, DRE-10147) refuses to read a nested stack it
  was not shown. When CloudFormation has nothing to change, the plan mode
  writes no file and exits 0 — a change set CloudFormation could not create
  for want of changes is deleted, never written. The deploy then applies
  nothing, cuts no tag, asks nothing, posts no comment and ends green on
  `infra-deploy: [<surface>] nothing to apply — the plan holds no change set
  at <short sha>`. A file the stop rule cannot read is different: it is a red
  run, `failed at read`, and asks nothing.
- **`bash <path> --surface <name> --apply <dir>`** runs its own migrations
  first, stopping on failure, then executes exactly the root change sets it
  planned into `<dir>`, by name (CloudFormation executes their nested change
  sets with them). The surface's migrations may run as a task whose
  definition lives in a stack the plan changes, so this commit's migrations
  can run only once that stack's change set has executed. Then apply mode
  executes that one change set first, runs the migrations, and executes the
  rest. A failure in it is `change-set <stack>`. Before it cuts the tag, apply
  mode ships everything else the surface's own release script ships at a
  commit that changes no infrastructure, such as a web bundle, Lambda code or
  a service image, by calling that same code, so the tag means the whole
  release at `RELEASE_SHA` is live. Then it runs smoke checks, restores what
  it changed on any failure (below), and cuts an annotated tag in the
  surface's `tag_series` at `RELEASE_SHA`. It picks the tag's version with the
  same code the surface's own release script picks it with, and pushes the
  tag to `origin` before it exits 0, because the deploy verifies it there:
  the release train's own check, then `git ls-remote` on `origin`, which must
  name the same object as the checkout's tag, or the deploy refuses
  `tag-not-pushed`. An `origin` that cannot be read is asked `ORIGIN_READS`
  times (`scripts/infra_deploy.py`) before the deploy refuses
  `tag-origin-unread`. That comment says whether the tag reached `origin` is
  not known, never that it is not there. Every refusal at the tag — `no-tag`,
  `tag-not-annotated`, `tag-elsewhere`, `tag-not-pushed` and
  `tag-origin-unread` — comes after the apply succeeded, so its comment names
  the operator now, on every try: the change is live, and a later try finds
  nothing to apply, so no run records the release by itself. On the CEO's
  question card it never offers him one more try at that commit, because that
  try would find nothing to apply and post nothing.

On any failure, in either mode, the script prints one line and exits non-zero:

    infra-apply-failed: <step> — <why>

`<step>` is `migrations`, `change-set <stack>`, `release`, `smoke`, `tag` or
`rollback`. `release` is the step that ships the rest of the release.
`rollback` means the rollback did not restore everything (below), and the
failure comment tells the operator production may be partly changed. A plan
mode that refuses prints the same line, and the failure comment quotes it.

When plan mode refuses for a reason that retrying at a later commit cannot
clear — every later commit carries the same pending change and fails the same
way — it prints one more line beside its failure line, and only then:

    infra-needs: code-change — <the change to make>
    infra-needs: operator — <what the operator does>

The word is `code-change` or `operator`. With either, the failure comment's
"Who acts next" names the operator and quotes the script's words on every
try. A line with any other word is ignored, and the comment reads as it does
without one. `infra-needs: code-change — <the change to make>` asks the
operator to file the change as a card, and
`infra-needs: operator — <what the operator does>` names a step the operator
takes.

### What the rollback restores

- *Saved first.* Plan mode saves the live template and live parameter values
  of every stack it creates a change set on, read with `aws cloudformation
  get-template --template-stage Original` and `describe-stacks`, into
  `<dir>.previous/`. That directory sits beside the plan directory and never
  inside it, because the stop rule reads every `*.json` under `<dir>`. Before
  apply mode ships any part of the rest of the release, it saves what is live
  for that part into the same directory: a service's image or task
  definition, a web bundle's objects, a Lambda function's code.
- *Restored in reverse.* On a failure after anything was changed, apply mode
  restores in the reverse of the order it changed things. Each part of the
  rest of the release that shipped is put back from what was saved. Then each
  stack whose change set executed is restored by a change set back to its
  saved template and parameters. On a failed change set, that is each stack
  executed before it, because CloudFormation rolls back the failed stack
  itself.
- *Never a delete.* Each rollback change set is read with the stop rule,
  `python3 .bureau-pipeline/scripts/infra_stop_rule.py classify
  <dir>.rollback/<stack>`, from the pipeline checkout the deploy job makes,
  and is executed only when the rule says proceed. Undoing an add is a
  `Remove`, so a rollback change set the rule would stop is not executed, and
  that stack stays at its new template. An added resource, a data-holding one
  above all, is never deleted by a rollback.
- *Migrations go forward only.* No migration is undone. A migration that ran
  stays applied, as a hand deploy's does.
- *The line.* When everything the run changed was restored, the failure line
  names the step that failed. When anything but a migration stays changed,
  such as a stack left at its new template or a restore that failed, the line
  is `infra-apply-failed: rollback — <step> failed; left applied: <what>`. The
  deploy then posts the "partly changed" line and tells the operator to read
  the run.

## 3. A private package registry signs in itself

The workflow has no input and no step for Keel or any other package registry.
The deploy job holds `id-token: write`, so an infra script that needs a
private registry signs in itself with the job's own OIDC token. DeltaSolv's
`release.sh` is the example: it assumes `KEEL_READ_ROLE_ARN` with
`aws sts assume-role-with-web-identity` and never prints the token (DRE-9287).

A product's CI signs in by its own variable, `KEEL_READ_ROLE_ARN` (DRE-8157).
The build agent and the fix agent sign in by a different one (DRE-11784). To
opt a repository's agent runs in, set its repository variable
`KEEL_AGENT_READ` to `on`; the repository's existing
`KEEL_CODEARTIFACT_DOMAIN_OWNER` and `KEEL_AWS_REGION` say where the registry
is. `agent-task.yml` and `agent-fix.yml` then run
`scripts/keel_agent_read.py` before `Product environment setup (optional)`.
It assumes `keel-read-agent-sandbox` from the run's OIDC token, leaves no AWS
session in the job, and writes `KEEL_INDEX_URL` to `$GITHUB_ENV`, in the
form product CI writes it. The role admits only repositories foundry's
`infra/keel-registry/agent-readers.json` lists, so a second repository is one
entry there plus the variable. A refused sign-in is one line in the run, and
the run goes on without the variable.

bureau-pipeline's own mirror check signs in too (DRE-12703). Before `stable`
moves, `promote-channel.yml` runs `scripts/mirror_keel_install.py`, which
assumes `keel-read-dreadnought-foundry-ci` from the run's OIDC token and
installs the `keel-*` packages agent-bureau pins. It reads the registry's
account and region from agent-bureau's `scripts/keel_registry_settings.py`,
because bureau-pipeline is public, and it writes the token nowhere: no later
step has it (`docs/self-hosting.md`).

## 4. The environment and the role

- An `infra-deploy` GitHub Environment, whose deployment rule admits only the
  default branch, created before the role exists (DRE-10154). The deploy job
  declares `environment: infra-deploy`, so the OIDC token it is issued carries
  `environment:infra-deploy` in its subject, where a branch job's carries
  `ref:refs/heads/<branch>`.
- An infrastructure deploy role that trusts the environment subject and no
  other (DRE-10149). Its ARN is the stub's `role_arn`, a plain input: an ARN is
  not a secret.
- Any other role the infra script assumes with the job's token, such as a Keel
  reader, must trust the environment subject too — it sees that subject, not
  the release job's. DeltaSolv's Keel reader is the first (DRE-10158).
- The repo owes one more thing: no other workflow in the repo runs a job in the
  `infra-deploy` environment.

## 5. The stub

`.github/workflows/infra-deploy.yml`, word for word, except the role ARN,
which is the repo's own infrastructure deploy role. It has no other job and no
other step. Its four secret lines are the release-train stub's
(`standards/release-train.md`), under the same names and in the same order,
less `RELEASE_ROLE_ARN`. It declares no environment: the reusable workflow's
job names its own, resolved in the caller's repository. Set `LINEAR_API_KEY`;
the other three secrets are optional, as the train's are.

```yaml
name: Infra deploy
run-name: Infra deploy ${{ inputs.surface }} at ${{ inputs.sha }}
on:
  workflow_dispatch:
    inputs:
      sha:
        type: string
        required: true
      surface:
        type: string
        required: true
permissions:
  id-token: write
  contents: write
  checks: read
  actions: read
  deployments: write
  pull-requests: read
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/infra-deploy.yml@stable
    secrets:
      LINEAR_RELEASE_KEY: ${{ secrets.LINEAR_RELEASE_KEY }}
      LINEAR_API_KEY: ${{ secrets.LINEAR_API_KEY }}
      BUREAU_APP_ID: ${{ secrets.BUREAU_APP_ID }}
      BUREAU_APP_PRIVATE_KEY: ${{ secrets.BUREAU_APP_PRIVATE_KEY }}
    with:
      pipeline_ref: stable
      sha: ${{ inputs.sha }}
      surface: ${{ inputs.surface }}
      role_arn: <the repo's infrastructure deploy role ARN>
```

The run name is load-bearing: the train finds the runs at a commit by it, and
counts their tries with `infra_deploy.run_state`.

A repository whose other stubs ride a ref other than `stable` writes that ref
in both `uses:` and `pipeline_ref`. The ref a repository rides is its
`expected_ref` in agent-bureau's `config/pipeline-channel.json`, never a ref
this page names.

## 6. What the deploy does, so the script need not

- It runs the train's gates first: the commit is on the default branch's
  first-parent line, newer than the surface's newest tag, and green at its SHA.
- It sets up the surface's Node from its `node_dir` in release.json, as the
  train's release job does, and installs nothing: `Read the surface's node`
  and `Set up the surface's node`, after the gates and before the role. A
  surface with no `node_dir`, or one that declares it null, gets no Node
  step, and a failed Node step never stops the deploy.
- It gives pip and npm a folder of their own each, under the runner's temporary
  folder, as the train's release job does, so the infra script sets neither
  `PIP_CACHE_DIR` nor `npm_config_cache` itself (DRE-13610).
- It shares the train's `release:<repo>:<surface>` concurrency lane, so a
  deploy and a release never run on one surface at once.
- A change that deletes or replaces a resource applies nothing and asks the
  CEO on a Green Light card of its own (DRE-10165); it applies only on his
  `deploy`, and that yes is spent by the release it was asked for. A replaced
  ECS task definition is routine and asks nothing; removing one still asks
  (`docs/infra-stop-rule.md`, DRE-10948). So is a replaced
  `AWS::CDK::Metadata`, CDK's record of which construct types a stack uses:
  it holds no data and nothing reads it at run time, so the CEO's decision of
  2026-12-17 (DRE-11244) lets it go ahead; removing it still asks, and so
  does anything else deleted or replaced beside it.
- A failed plan or apply posts one `❌ infra-deploy-failed:` comment on the
  open deferral card saying what failed, whether production is as it was, and
  who acts next. While this path owns the surface, a hand deploy would change
  the same stacks. No comment tells anyone to deploy by hand, except when the
  infra script's own `infra-needs: operator` line names a hand step: plan mode
  then applied nothing, and the comment passes on the script's words. The
  section names agent-bureau's three such lines today, all printed by the
  console's plan mode (DRE-10489): a release that changes the console's network
  or database (`NetworkStack` or `BureauConsoleData`), which goes out alone in a
  window chosen for it (DRE-7474); a release that changes more stacks than one
  deploy can apply and restore within the hour; and a release the train's
  CloudFormation read says changes a stack while CloudFormation makes no change
  set for it.
