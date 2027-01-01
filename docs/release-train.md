# The release train's data

<!-- GENERATED FILE — do not edit. Source: scripts/release_train.py.
     Regenerate with `python3 scripts/release_train.py render`. -->

Every repo the train serves declares its surfaces in `.github/bureau/release.json`. This page is rendered from the same table the schema check reads, so it cannot drift from what is enforced — run `python3 scripts/release_train.py schema` to check a file, and every refusal names the surface and the field.

## A surface

```json
{
  "surfaces": {
    "<name>": {
      "tag_series": [
        "<glob>",
        "<legacy glob>"
      ],
      "paths": [
        "<dir>/"
      ],
      "script": "infra/release-<name>.sh",
      "rollback": "make rollback-<name> VERSION=<tag>",
      "rollback_script": "infra/rollback-<name>.sh",
      "spacing_minutes": 30,
      "auto": false,
      "identity": "<role name>",
      "record": "tag"
    }
  }
}
```

No `window` there on purpose: a surface that omits it releases on the fleet's hours (`always` — round the clock, the section below), which is what a surface should normally do. Add `"window": "HH:MM-HH:MM PT"` only to be deliberately different, and the train says on that surface's line that it is overriding the fleet default.

| Field | Shape | What it means |
| --- | --- | --- |
| `tag_series` | list of tag globs | The newest tag across ALL the globs is the deployment record. It is what deploy-lag reads and what the console's Shipped-today panel measures commit ancestry against, so a legacy glob belongs here rather than in anyone's memory. |
| `paths` | list of paths | What counts as changed. `[]` means every commit counts. A surface whose paths are untouched since its newest tag reads current, and the train exits a no-op saying so. Documentation is ignored by default — see `ignore`. |
| `script` | path in the caller, or null | The surface's own release script, called as `bash <script> --surface <name>` with `RELEASE_SHA` in the environment and the identity already assumed. Null only while `auto` is false. |
| `rollback_script` *(optional)* | path in the caller, or null | The surface's own rollback script (DRE-10627), run by the train only on a hand dispatch naming the surface and `rollback_to`: called as `bash <rollback_script>` with `VERSION` set to `rollback_to` in the environment, in a checkout of the default branch, with the identity assumed and the job's `GH_TOKEN`. It cuts no tag. The train never hands it an override, and a non-zero exit fails the surface job with the script's own words. **Optional** — omit it, or declare null, and the train never rolls the surface back: a rollback asked of it is refused naming this field. Checked as `script` is: a path this repository does not carry is refused. |
| `rollback` | command, or null | The one command that puts the surface back, written out so nobody has to derive it at 2am. Null only while `auto` is false. |
| `spacing_minutes` | whole minutes | How long after the newest tag in the series the next release may be cut. Two triggers inside the spacing produce one release. |
| `window` *(optional)* | `HH:MM-HH:MM PT`, or `always` | The hours a release may be cut, read on the America/Los_Angeles clock. A trigger outside the window is a no-op that names it; a hand dispatch runs anyway. **Optional** — omit it and the surface inherits the fleet default `always` — round the clock (DRE-5266) — so the fleet's hours are one edit in one place. Declare a different one and it overrides the default, which the train says on the surface's own line. |
| `auto` | true or false | Whether the train releases this surface unattended. False means it releases only on a hand dispatch naming it — which is how a supervised first release is run. |
| `identity` | role name | Who the script runs as: the caller's own OIDC role, fed from the one required secret `RELEASE_ROLE_ARN`. On a `channel` surface it names whatever advances the ref, since nothing is assumed. |
| `record` | `tag` or `channel` | `tag` is the default and the deployment record is the annotated tag the script cuts. `channel` is a moving tag another train advances: the release train never runs it, and deploy-lag measures it by compare. |
| `ignore` *(optional)* | list of path globs | What never counts as changed, even under `paths` (DRE-5375). **Optional** — omit it and the surface ignores documentation: `*.md` anywhere and anything under a `docs/` directory (`**/*.md`, `**/docs/**`), so a note can never start, or block, a release. Declare a list and it replaces that set; `[]` turns the exclusion off. The globs are git's: `**/` matches any depth, including none. |
| `node_dir` *(optional)* | directory in the caller, or null | The directory, relative to the caller's root, whose `.nvmrc` names the Node major the surface's script needs (DRE-8463). The release job reads it in `Read the surface's node` and puts that Node on the runner in `Set up the surface's node`, through the shared node action with nothing installed — the script installs what it needs — after the pipeline checkout and before the identity is assumed. A failed Node step never stops the train — the script names its own refusal when Node is wrong. The version is never written anywhere but that `.nvmrc`. **Optional** — omit it and the surface gets no Node step. Or declare it `null` to say on purpose that the script runs no Node (DRE-11490), and the surface gets no Node step, the same as when the field is omitted. Never absolute, never `..`, and the schema check refuses one with no `.nvmrc` under it. |
| `infra` *(optional)* | object `{"script": "<path>"}` | The surface's infrastructure deploy (DRE-10151, epic DRE-10145): `script` names the caller's infra script, which the shared `infra-deploy.yml` runs to plan and apply the surface's stacks. Declared, a `deferred: infrastructure-changed:` line is no longer a person's job: the train starts the caller's `infra-deploy.yml` stub itself at the same commit, and the deferral card tells no one to deploy by hand. **Optional** — omit it and an infrastructure deferral is filed for a person as before. Any other shape, a missing `script` or a script this repository does not carry is refused, naming `infra`. |
| `arch` *(optional)* | `x64` or `arm64` | The chip the surface's release and infrastructure deploy need (DRE-11236). `x64` sends the train's `Release <surface>` job and `infra-deploy.yml`'s `deploy` job to an Intel machine: Blacksmith's when the organization's `BUREAU_RUNNER_SWITCH` names `blacksmith`, RunsOn's at every other value, and never our own machines, which are ARM. Where the service it asks for is not installed, no machine answers: the job waits until GitHub gives up on it, no tag is cut, and the next lap tries again. The plan's matrix entry for the surface carries `"arch": "x64"`, and the plan says on its own line where the job is sent. **Optional** — omit it, or declare `arm64`, and the surface asks nothing of the chip: its jobs run where they ran before. Any other value is refused, naming the surface and the value, before a release or deploy job starts. |
| `kind` *(optional)* | `mobile`, `web`, `package` or `template` | What the surface publishes, for the release post in the product's Slack channel (DRE-11823): `mobile` is a phone app, `web` a web release, `package` a library other products install and `template` a template they start from (DRE-12618). Once the tag is cut and verified, the train's after-release hook hands the `Post the release to Slack` step the release — product, surface, kind, tag, publish time and the What's-new items it collected — and the step posts it with the caller's secret for that kind: `SLACK_RELEASES_MOBILE_WEBHOOK`, `SLACK_RELEASES_WEB_WEBHOOK`, `SLACK_RELEASES_PACKAGE_WEBHOOK`, `SLACK_RELEASES_TEMPLATE_WEBHOOK`. A `mobile` surface's script may leave `<runner temp>/release-artifacts/<surface>/published.json`, `{"publish": "update" | "build", "runtime_version": "<text>"}`, to say whether it was a phone update or a phone build; without it the post says phone release. Any surface's script may leave its own summary beside it, `summary.md` ("The Slack post", below). A post that fails never fails the release. **Optional** — omit it and the surface is never posted. Any other value is refused, naming the surface and the value. |

## The fleet's hours, in one place

**DRE-4450, DRE-5266.** The fleet releases round the clock, and that is written ONCE, as `release_train.FLEET_WINDOW` (`always`). A surface that omits `window` inherits it — the schema check accepts the omission — and a surface that declares a different one keeps it, with every line the train prints about that window saying it overrides the fleet default. A surface that declares `always` anyway is on the fleet default, and its lines say so. Before DRE-4450 the hours were written twice in every repo with a train, and on 2026-09-21 Portico's train slept until 07:03 PT because one of the two copies had been moved and the other had not.

## Documentation never owes a release

**DRE-5375, the CEO's rule of 2026-09-30.** A documentation-only change never, by itself, makes a surface owe a release, starts a production lap, or blocks one. The lag check hands git the surface's `paths` followed by each glob of its `ignore` as a `:(exclude,glob)` pathspec — by default `**/*.md` and `**/docs/**`, which is `*.md` anywhere and anything under a `docs/` directory — so a surface whose `paths` include a whole directory such as `infra/` does not run a lap for a README. A surface whose only changes since its newest tag are ignored reads `current`, and its line names them: `<surface> reads current: only documentation changed under <paths> since its newest tag (N file(s): a, b, …)`, at most 5 names. The walk needs no rule of its own: each candidate is judged by everything from the tag to it, so a documentation commit directly on the tag ends the walk with nothing released, and one on top of unreleased code still reads behind and may be chosen, because it contains the code that is owed. Declare `ignore` to replace the set, or `"ignore": []` to count every file again.

## A Linear release, by declaring one key

A surface whose releases should appear in Linear names its release pipeline in the top-level `linear_pipelines` key — never a field of the surface, so the key can land before a caller's train reads this schema. Once the surface's script has cut its tag and the train has verified it, the train writes the release to that pipeline itself: `releaseSync` with the tag as the version and the cards the surface's own changes named since its previous tag, `releaseComplete`, then one release note. It uses the caller's `LINEAR_API_KEY` and never an access key. Nothing it does can fail the release: a missing key or a refusal is one warning line. A `channel` surface cuts no tag and the train never writes its release, but it may name a pipeline (DRE-4872): `promote-channel.yml` writes `stable-<short sha>` each time it moves the channel, over the range from the old `stable` sha to the new one, with the Integration Harness run that proved the sha in the note. Any other tagless surface cannot name one.

```json
{
  "surfaces": {
    "<name>": {
      "...": "..."
    }
  },
  "linear_pipelines": {
    "<name>": "<Linear release pipeline id>"
  }
}
```

**What's new, before the Linear release** (DRE-5516). Every verified tag first publishes its `whats-new.json` (`scripts/whats_new_release.py`, `standards/whats-new.md`), then writes the Linear release. Its note gains a `## What's new` section above the card bullets, with one `* <Kind> — <title> <body>` bullet per published item. A release with nothing to say leaves the note exactly as before, and a surface with no `linear_pipelines` key gets the file but no note. When the file could not be published, the run says so in one `::warning title=What's new not published::` annotation and one `## What's new not published` block on its summary page. The usual cause is a caller stub that lacks `pull-requests: read`. The Linear release is still written, with no section. Like the Linear write, nothing the collector does can fail the release: if it raises, that is the one `WARNING the after-release step failed` line.

## The Slack post

**DRE-11823, DRE-12132.** A surface that declares `kind` has each release posted in its product's Slack channel. The post's second line is a plain summary, built only from the hand-off and the phone release's report: how many changes people will see and the first one, or that the release lists none, or that no summary is available. It never says that nothing changed, because an empty list looks the same for a first release, for skipped changes and for work behind the scenes, and the run log says which it was. Only a phone build adds `On its way to TestFlight`. A phone build with one item reads:

```
deltasolv mobile — phone build
Summary: 1 change people will see, starting with: Pause your day from Home.
On its way to TestFlight
Tag: deltasolv-mobile-v1.4.0
Published: Dec 22, 2026, 4:38 PM PT
What changed:
• Pause your day from Home.
```

**A summary the script writes** (DRE-12618). A surface's script may leave `<runner temp>/release-artifacts/<surface>/summary.md`: plain text, a few lines. The post then shows that text in place of the built summary, and the tag's GitHub release page shows the same text, whether or not the release has What's-new items. The page is created when the tag has none, and notes already on it are kept below the summary. In the post, Slack's control characters are escaped, and a summary longer than 1,500 characters is cut there with a link to the page. With no file, or one that is empty or not readable text, both are as they would be without it.

**The version and the build** (DRE-15392). A surface's script may leave `<runner temp>/release-artifacts/<surface>/numbers.json`: `{"version": "1.5", "build": 12}`. The tag's GitHub release page then opens with the product, the surface, the version, the build and the first eight characters of the released commit, and so does the post's first line: `example app 1.5 (build 12 · 1a2b3c4d)`. The script takes the version from the one place its app shows it from. The train only reads the file: it never raises or picks a version, and the tag's number never stands in for a part the file does not give (`standards/release-stage.md`, "Version and build numbers"). The tag, the page's title and the Linear release keep their own name. A part that cannot be read is one line in the log and left out. With no file, or one that gives neither, both are as they would be without it, and no such file ever stops a release. Only an ordinary file is read: this one up to 4,000 characters, and `summary.md` up to 125,000.

## A sandbox, beside production

**DRE-9831.** A project with a sandbox names it in one top-level key, `sandbox`, beside `linear_pipelines`: the sandbox's roster slug, a key of bureau-pipeline's fleet roster — the map its relay routes on. Absent means the project has no sandbox, and the train behaves exactly as it does without one. The schema check refuses, naming `sandbox`, a value that is not a non-empty string, a slug the roster does not carry, a slug in another organization than the caller's (a sandbox lives in its project's own organization, DRE-9795), and a slug that is the caller itself. agent-bureau's is `"sandbox": "agent-bureau-demo"`.

```json
{
  "surfaces": {
    "<name>": {
      "...": "..."
    }
  },
  "sandbox": "<roster slug>"
}
```

Once per `plan` run the train reads the sandbox's default-branch head and the workflow runs GitHub records on it — three reads at most, the repository, the branch's head commit and `actions/runs?head_sha=`, each through `gh api` with `SANDBOX_GH_TOKEN` as its `GH_TOKEN`, never the caller's token. Only runs whose `event` is `push` count, and a run of the critic's workflow or the train's own stub is skipped. It then prints ONE line, after every surface line:

```
release-train: sandbox <caller> <sandbox> — <state> at <short sha or none>: <detail>; beside production, never a hold
```

| State | When | The detail |
| --- | --- | --- |
| `red` | any counted run completed with a conclusion that is not green (`neutral`, `skipped`, `success`) | each such workflow and its conclusion |
| `pending` | none red, and a counted run is not completed yet | each such workflow and its status |
| `green` | every counted run completed green | how many |
| `absent` | no counted run on the head | that none has reported |
| `unknown` | `SANDBOX_GH_TOKEN` is empty, or a read failed | `no sandbox read token — the caller stub passes no BUREAU_APP_ID, or it did not mint`, or the `gh` error — and the run raises one `::warning title=Sandbox not read::` annotation. Never printed as green |

It is a check BESIDE production, never a stage before it. The line changes no surface's decision, no matrix entry, no re-arm and no exit code, and it is never recorded as a deployment. It is printed under the brake and on a dispatch naming one surface too. A run whose triggering CI run did not conclude `success` no-ops in the plan job's own shell before the script runs, so it prints no sandbox line.

The workflow learns which repository to mint the read token for from `release_train.py --repo <owner/name> sandbox-repo`: it writes `repo=<owner/name>` and `name=<name>` to `$GITHUB_OUTPUT` — both empty when the file declares no sandbox or declares one the schema refuses — prints one `release-train: sandbox-repo` line, and exits 0.

## What the train decides, in order

One rule set, asked twice: once to build the matrix, and once inside each surface's own concurrency lane. `no-op` and `held` conclude the job green — they are the train working; only `refuse` is red.

**Ready is a commit, not the head** (DRE-3266, the CEO's amendment of 2026-09-06). The train releases the newest green commit on the default branch that is newer than the surface's deployed tag: the candidates are the first-parent line from the head back to the commit the newest tag points at, read newest first and at most 30 of them. A green candidate is released — that commit, not the head; a still-checking one is stepped past; a red one is stepped past and named, because a red commit is never released. The run's log names the chosen commit and every commit stepped past with its reason. The head that was stepped past rides the train its own CI completion fires. Two reads per candidate (the check runs and the workflow-runs record that says which of them gate) when that record ties every check suite, and at most 25 more (`DIRECT_RUN_READ_LIMIT`) when it does not, one per workflow run the record left out — so a walk that exhausts the bound costs at most 810 reads, and 60 when every suite is listed.

| Order | Decision | Act | Says |
| --- | --- | --- | --- |
| 1 | `held` | `held` | `RELEASE_HOLD` is set: every surface exits held, once each, before any surface job exists |
| 2 | `channel-current / channel-advancing / channel-blocked / channel-unknown` | `no-op` | the surface records a channel another train advances — the release train never runs it, and since DRE-3568 the row says where it is: `current` at the head; `advancing` when behind with the gate (`harness.yml` on the default branch) running or green past the channel with that commit's own unit suite green or still running; `blocked` when behind and the gate's latest run failed, was cancelled or has judged nothing since the channel, or is green beside a `Pipeline Tests` push run (`tests.yml`) on that commit that is red, missing or ended with no verdict — the row names that run where there is one, and `unit-suite` as its one scenario (DRE-6993) — this one names the run, its failing scenarios and how long the channel has been behind, and raises a `::warning::` and a `## Blocked` step summary; `unknown` when a read failed, which warns too and is never a green. Each prints one `pipeline-channel: state=… behind=… since=… tag=… head=… gate=… scenarios=…` receipt line the console parses |
| 3 | `no-script` | `no-op` | the surface declares no script |
| 4 | `auto-false` | `no-op` | unattended runs skip an `auto: false` surface; a hand dispatch runs it |
| 5 | `current` | `no-op` | nothing under the surface's `paths` has changed since its newest tag, or only what its `ignore` names — documentation by default, and the line names up to 5 of those files (DRE-5375) |
| 6 | `spacing` | `no-op` | the newest tag in the series is younger than `spacing_minutes`; the line names the first whole minute a release may be cut, and the run re-arms itself for it (DRE-3559) |
| 7 | `window` | `no-op` | the America/Los_Angeles clock is outside the window; a hand dispatch runs anyway, and an unattended run re-arms itself for the window's next open when that is inside the wait bound |
| 8 | `ci-pending` | `no-op` | no candidate is green yet — the newest still checking is named, the train leaves without it, and the run its CI completion fires takes it (never a wait: the train is never stopped) |
| 9 | `ci-red / ci-absent` | `refuse` | every candidate is red, or no gating check has reported on it — each named in the refusal, with what was read and what was ignored; a red commit is never released |
| 10 | `walk-bound` | `refuse` | 30 candidates read newest-first and none green, with more behind them — the surface is too far behind to walk; release it by hand, or raise the bound |
| 11 | `repeat-failure` | `refuse` | asked in the surface's own `Release <surface>` job, after the rules above and green-at-SHA said it would release and before its script runs (DRE-11343): the surface's two newest counted decision records are both failed releases (`script-failed`, `no-tag`, `tag-not-annotated`, `tag-elsewhere`), so the script is not called. Only `released` and those four count, phase `release`; every other record, this one included, is skipped. The line names the two failed runs and the hand dispatch naming the surface that tries once — the train's own wake-up, a `schedule` and a `workflow_run` all get the stop. The records are read newest first, at most 3 pages of 100; a read that fails or finds fewer than two releases stops nothing and says so in one line |
| 12 | `deferred` | `no-op` | the script exited 0 printing `deferred: …` — the deployment is owed to a person, and that is not a failure; a line that ends `— re-arm in <N> minutes` re-arms the train for that minute (DRE-6005), and any other warns and files its card (DRE-5235) |
| 13 | `released` | `release` | the script ran and the train verified the annotated tag it cut at the released commit |
| 14 | `rollback` | `release` | a hand dispatch naming `surface` and `rollback_to`, with the brake off, a target that is a tag of the surface's series older than its newest, and a declared `rollback_script` (DRE-10627): the plan selects the surface for its `Release <surface>` job at the head and records nothing, as for a release it selects. Neither the spacing, the window, `auto` nor green-at-SHA holds it — a rollback cuts no tag and releases nothing new — and under the brake it is `held`, as a release is |
| 15 | `rolled-back` | `no-op` | the surface job ran `rollback_script` with `VERSION=<rollback_to>` and it exited 0 — no tag is cut, so the surface reads `current` until a new merge touches its paths, and that merge ships it forward again |
| 16 | `rollback-failed` | `refuse` | `rollback_script` exited non-zero — its own refusal, which the train never overrides; the reason quotes the first line it printed that opens `STOP:`, or says its own words are in this run's log |
| 17 | `rollback-target` | `refuse` | `rollback_to` is not a tag of the surface's series older than its newest — the train cannot tell which tag is running, so the newest is never a target |
| 18 | `no-rollback-script` | `refuse` | the surface declares no `rollback_script`, so the train has nothing to roll it back with |

The brake is the repository variable `RELEASE_HOLD`, read the way `INTAKE_HOLD` is read — see `standards/release-train.md` for where to set it and what the surface script owes.

## The decision, as a message GitHub delivers

**DRE-4771.** Every run records ONE message per surface it decides about: a GitHub deployment plus its status, whose payload is the decision as data. The `plan` job writes it for every surface it does NOT release — held, every no-op, every refusal, all final for the run — and the `Release <surface>` job writes it for the one it does, whatever that job's own decision turns out to be; the record's `phase` says which of the two wrote it. **The shape is not restated here:** `docs/release-decision.md` is its document, rendered from `scripts/release_decision.py`, and it carries the payload field by field, the state each act maps to and the command a person's hand clears each code with.

It is a REPORT, and the train is not made less reliable by it. The receipt line above is byte for byte what it was — the outcome is its own line, `release-train: [<surface>] decision recorded: …`, never appended to the line the console parses. The write never raises and never retries, so a refused one is a `decision not recorded: …` clause and the run is as green as it was. The caller's stub grants `deployments: write` for it (`standards/release-train.md`); a stub that doesn't has no train at all, because the plan job asks for it and GitHub refuses the whole run at startup. The tag stays the only record a release or its recovery depends on.

**Three runs are deliberately not recorded**, because none decides anything per surface. The first is a run whose triggering CI run did not conclude `success`: the train no-ops in the plan job's own shell with an empty matrix, before any surface is read, and the Record already holds that CI run's own failure. The second is the `channel` command `promote-channel.yml` runs — it prints where the channel stands and promotes it, and it is not a train run. The third is a dispatch naming `rollback_to` with no `surface` (DRE-10627): it names no surface to decide about, so the plan prints the refusal naming both inputs and exits 1 before any surface is read.

## A deferral is loud, and owes one card

**DRE-5235.** A `deferred:` line with no re-arm clause is still a `no-op` — its decision, receipt and record are what they were, and the job concludes as it did — but it is no longer silent. The surface job prints a `Release deferred` warning, writes a `## Deferred` block on the run's summary page naming the surface, the commit, the reason and the run, and prints the same facts as one `release-deferred:` line in its log. It then files one card per repo and surface, created in `Green Light`: `<repo>: <surface> release deferred — <first 80 characters of the reason>`, labeled `repo:<repo>`, `no-code`, `needs-human` and `agent:ops`. A later lap comments on that card only when the reason changed, numbers, times and commit ids aside, and the surface's next verified tag closes it `Done` under a `Released as <tag>` comment, whatever lane it sits in by then.

**DRE-7900.** A tag cut by hand closes it too. The tool a deferred line names — `make deploy-console`, say — cuts the surface's tag outside the train, so the next lap reads the surface `current` and runs no `Release <surface>` job. The plan job then reads the open card itself, and a `current` lap whose newest tag released the deferred commit — the tag contains the newest `Commit:` the card records, on its description or on a later comment — closes it `Done` under the same `Released as <tag>` comment. A tag that does not contain that commit leaves the card open, with one `release-deferred: card <id> left open` line. A lap that finds no open card writes nothing, and a close that fails — no Linear key, an API error — is one `::warning::` and one `release-deferred: card not closed — <why>` line, the plan's decision, receipt, record and exit code unchanged.

A deferral that names its re-arm minute does none of that: it is the train's own to re-arm, owed to nobody. A deferral an open `RELEASE ROLLED BACK:` or `RELEASE BROKEN:` card on the same repo speaks for is warned of and files no card and no comment — that card, filed by the surface's own train, holds every account's release until a person closes it. A card that cannot be filed — a repository the repo map does not name, no Linear key, an API error, the budget — is one more `::warning::` and one `release-deferred: card not filed — <why>` line, and never a red run.

**A surface that declares `infra` deploys an infrastructure change by itself** (DRE-10151). When its script defers with a line opening `deferred: infrastructure-changed:`, the train starts the caller's `infra-deploy.yml` stub itself, at the same commit, under its own `github.token` — the stub's `actions: write`, the grant the re-arm uses. The deferral card it files then carries `repo:<repo>`, `no-code` and `agent:ops`, without `needs-human`, and tells no one to deploy by hand: a hand deploy would change the same stacks the automatic deploy is changing. An open card follows its newest line (DRE-11538): when its reason changes, a routed line makes it an automatic card and a hand line makes it a hand card, with its label, its description and a comment saying which, and the train's one `🚀 infra-deploy-started:` comment on a card filed with the old instruction says that it no longer applies. An open `RELEASE ROLLED BACK:` or `RELEASE BROKEN:` card on the repo, or a Linear read that fails, starts nothing, and the next lap tries again. The train is the one owner of every retry at a commit, and it decides through `infra_deploy.run_state`: a run that is live, or a newest run that concluded `success`, counts as started; a cancelled deploy is started again, because GitHub cancels a pending deploy when a newer train lap queues behind it; and a commit is tried at most twice, a deploy the CEO's yes started included, after which the next merge is tried by itself. Of everything a deploy can meet, a delete or a replacement that is not routine waits for the CEO. Every outcome is one `release-train: [<surface>] infra deploy …` line in the surface job's `Run the surface` step, and a dispatch that fails is one more warning, never a red run. A surface that declares no `infra` is unchanged.

## A rollback, by hand, for one surface

**DRE-10627, epic DRE-10224.** The train rolls a surface back only when a hand dispatch names it: `surface` and `rollback_to`, the tag to go back to. It never rolls back on its own. The plan reads the brake first — under `RELEASE_HOLD`, the repository's or the organization's, a rollback is `held` and nothing runs — then requires `rollback_to` to be a tag of the surface's series older than its newest, and the surface to declare a `rollback_script`. Nothing else holds it: not the spacing, the window or `auto`, and not green-at-SHA, because a rollback cuts no tag and releases nothing new. `rollback_to` with no `surface` is refused naming both inputs, and a dispatch with `rollback_to` empty is the ordinary hand dispatch.

The `Release <surface>` job checks out the default branch's head, assumes the caller's release role, asks the same rule again, and runs `bash <rollback_script>` in the `Run the surface` step with `VERSION=<rollback_to>` and the job's `GH_TOKEN` — what the script writes its own rollback deployment with. The train hands it no override (`ALLOW_SCHEMA_DRIFT` is removed from its environment), cuts no tag and advances nothing. Its output, both streams in the order written, is the job's log; exit 0 records `rolled-back`, and any other exit fails the job and records `rollback-failed`, whose reason quotes the first `STOP:` line the script printed.

**Nothing in the train keeps a rollback in place.** The newest tag is still the rolled-off one and contains the head, so the surface reads `current` and a hand dispatch ships nothing — and `rollback_to` can never name the newest tag — until a new merge touches the surface's paths, when the next green commit ships it forward again. The only hold is the brake, put on after the rollback lands. `standards/release-train.md` says what a rollback does not undo.

## The trigger, and what the stub must declare

**The train is never stopped** (DRE-3263, the CEO's rule of 2026-09-06). If the commit is ready it goes; if it is not, the train leaves without it and the next train picks it up. A gating check still running is therefore a `no-op` that names it — never a wait, never a refusal — and the run that picks the commit up is the one fired by CI completing on the default branch. A `push` fires BEFORE that commit's CI has started, so a push-triggered stub would find CI pending on every run and release only from the schedule. The stub in every caller (`.github/workflows/release-train.yml`) must declare exactly this:

```yaml
on:
  workflow_run:
    workflows: ["CI"]
    types: [completed]
    branches: [main]
  schedule:
    - cron: "0 13 * * *"
    - cron: "0 12 * * *"
  workflow_dispatch:
    inputs:
      surface:
        type: string
        required: false
        default: ""
      not_before:
        type: string
        required: false
        default: ""
      rollback_to:
        type: string
        required: false
        default: ""

permissions:
  id-token: write
  contents: write
  checks: read
  actions: write
  deployments: write
  pull-requests: read
```

The waiting and planning jobs ask for `contents: read`, `checks: read`, `actions: write` and `deployments: write`, and a stub that grants less than those four starts no run. The release job declares no rights of its own, so it holds everything the stub grants, and it uses the rest: `contents: write` pushes the tag, for one. The jobs and secrets that complete the stub are in `standards/release-train.md`.

`workflows: ["CI"]` is the `name:` of the caller's CI workflow, and `branches: [main]` is the branch that CI ran on. On that event the reusable workflow reads the commit from `github.event.workflow_run.head_sha` and proceeds only when `github.event.workflow_run.conclusion` is `success`; a CI run that concluded anything else is a `no-op` that says so, and the commit waits for the repair the medic files. The schedule and the hand dispatch read the head of the branch at that moment, as before.

Which check runs on the commit COUNT is decided in one place — `merge_gate.gating_check_runs`, the same classifier the merge gate's all-green rule rests on. A check run counts when GitHub's own workflow-runs record says the commit itself triggered it (`push`, `pull_request`, `pull_request_target`) and it is not a review workflow or the train's own stub; a fix agent, the medic, the sweep, a hand dispatch and the train's own run all report against the default branch's head without being about it, and are ignored by that origin — never by name. Every no-op and refusal line names what was read and what was ignored, by producing workflow file.

**DRE-11486.** GitHub's `actions/runs?head_sha=` listing does not always tie a check run to its run: it can leave a new run out, or list it under a `check_suite_id` its check runs do not carry. On 2026-12-18 two jobs of a scheduled Reconcile run, `call / arm` and `call / sweep`, were counted that way and held Portico's portals release for 4h 37m. So before the classifier reads the record, `fetch_checks` ties each check run whose suite no listed run carries to the run its `details_url` names: the listed run with that id, else one direct read of `actions/runs/<id>`, at most 25 per SHA (`DIRECT_RUN_READ_LIMIT`). It adds a copy of that run to the record under the check run's own suite id, keeping the run's `path` and `event`, and the classifier decides as it does for every other run. A check run with no suite, a `details_url` that names no run, a suite whose check runs name more than one run, a direct read that fails, a run read back that is not on the commit, and a read past the limit all stay counted, as before. When every suite is listed, nothing more is read. The infrastructure deploy's green-at-SHA gate calls the same `fetch_checks`, so it gets the same answer.

## A no-op that names a minute re-arms itself

**DRE-3559.** A run that no-ops on the spacing names the minute the next release may be cut; one that no-ops on the window names the window's next open. Neither is a trigger, so the run re-arms itself: it dispatches the caller's own stub once, `gh workflow run <stub> -f not_before=<UTC minute>`, under the train's own `github.token` — which is why the stub grants `actions: write` and declares the `not_before` dispatch input. The re-armed run's `wait` job sleeps until that minute, never longer than the largest `spacing_minutes` among the `auto: true` surfaces plus 2 minutes (at most 60), and then the ordinary decision runs — green-at-SHA, the spacing, the window and the brake, nothing bypassed. A minute further away than that bound is not re-armed: a sleeping run holds a runner the whole time, and the line says the next CI completion or the stub's own morning cron wakes the train instead.

The no-op's line gains one clause: `— re-armed for HH:MM PT`, `— re-armed for HH:MM PT (already waiting: <run>)` when a run is already armed for that minute, `— not re-armed: …` past the bound, or `— re-arm skipped: caller stub lacks not_before` / `— re-arm skipped: caller stub lacks actions: write` for a stub that cannot be dispatched that way. None of them fails the run. A stub that grants less than `actions: write` has no train at all, so the last clause is left for a dispatch that GitHub refuses anyway. A hold, the brake, `auto: false`, `current`, `ci-pending`, a refusal and a release re-arm nothing: a person, or the next CI completion, owns those.

**DRE-6005.** A `deferred:` line that ends `— re-arm in <N> minutes` names a minute too — a transient deferral, another writer mid-release, is over in minutes rather than owed to a person — and the surface job re-arms for it the same way: the same bound, the same collapse onto a run already waiting, the same clauses after the `deferred:` sentence, and never a red run.

**DRE-15183.** The surface job asks the spacing once more right before it releases. When another release of the surface went out after the plan, that second look stops this one, and the surface job sets the new time itself: the first whole minute the spacing allows, one time, with the same bound and the same clauses. In every project it relies on a run that is already waiting for that minute or an earlier one, because that run decides every surface when it wakes. Canceling that one waiting run by hand leaves nothing to wake the train until the next finished CI run or the morning cron. The brake, `auto: false` and the stop after two failed releases in a row set no new time; for that stop the line says `— not re-armed: <surface> stopped after two failed releases in a row`.

**Two no-ops inside one spacing window produce one re-arm.** Both name the same minute; before dispatching, the plan reads the stub's in-flight dispatched runs and finds one whose wait job is named `Wait until <that minute>`. The wait job's concurrency group is keyed on the repository and the minute as the backstop: if two plans race past that read, one run sleeps and the other queues behind it without holding a runner, then finds the minute passed and goes straight to a decision the per-surface release lane serialises — the second reads current, and nothing is released twice.

**DRE-12975, in `dreadnought-foundry/foundry` first.** There a run still waiting for that minute *or an earlier one* is enough, so the project keeps one waiting run. It decides every surface afresh when it wakes and re-arms for the exact minute if one still holds. The `(already waiting: <run>)` clause names the minute that run wakes, which may be earlier than the surface's own; the decision record's `re_arm_at` still carries the surface's own minute. A run whose wait has ended doesn't count, nor does one more than 5 minutes past its time, which is stuck. With one wait, canceling it by hand leaves nothing to wake the train until the next finished CI run or the morning cron.

**A re-armed run walks from the head it wakes to (DRE-3791).** A dispatched run's `github.sha` is fixed at dispatch, and the plan's checkout has no `ref:` — so a run that slept would walk from the commit it was dispatched at. The plan is handed the run's `not_before`; a run that carries one fetches the default branch's tip from `origin`, moves its checkout there, and walks from it, so a merge that is green when the train fires is in the release and one still checking is stepped past as ever. The run's line names the head it walked from and the one it was dispatched at. A tip that cannot be re-read is a `::warning::` naming the dispatch-time commit the run walks from instead. Every run that was not re-armed walks from the head it was handed.
