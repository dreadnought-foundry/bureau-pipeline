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
`LINEAR_RELEASE_KEY` and the role's credentials.

- **`bash <path> --surface <name> --plan <dir>`** creates the change sets and
  executes nothing. It writes one `aws cloudformation describe-change-set`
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
  sets with them), then runs smoke checks, rolls back on any failure, and cuts
  an annotated tag in the surface's `tag_series` at `RELEASE_SHA`. The deploy
  verifies that tag with the release train's own check.

On any failure, in either mode, the script prints one line and exits non-zero:

    infra-apply-failed: <step> — <why>

`<step>` is `migrations`, `change-set <stack>`, `smoke`, `tag` or `rollback`.
`rollback` means the rollback itself failed, and the failure comment tells the
operator production may be partly changed.

## 3. A private package registry signs in itself

The workflow has no input and no step for Keel or any other package registry.
The deploy job holds `id-token: write`, so an infra script that needs a
private registry signs in itself with the job's own OIDC token. DeltaSolv's
`release.sh` is the example: it assumes `KEEL_READ_ROLE_ARN` with
`aws sts assume-role-with-web-identity` and never prints the token (DRE-9287).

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

## 6. What the deploy does, so the script need not

- It runs the train's gates first: the commit is on the default branch's
  first-parent line, newer than the surface's newest tag, and green at its SHA.
- It shares the train's `release:<repo>:<surface>` concurrency lane, so a
  deploy and a release never run on one surface at once.
- A change that deletes or replaces a resource applies nothing and asks the
  CEO on a Green Light card of its own (DRE-10165); it applies only on his
  `deploy`, and that yes is spent by the release it was asked for.
- A failed plan or apply posts one `❌ infra-deploy-failed:` comment on the
  open deferral card saying what failed, whether production is as it was, and
  who acts next. No comment tells anyone to deploy by hand: while this path
  owns the surface, a hand deploy would change the same stacks.
