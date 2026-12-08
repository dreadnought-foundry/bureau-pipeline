"""A takeover card for a Dependabot pull request the critic rejected (DRE-9540).

When the critic sends back a Dependabot pull request nothing picks it up: the
fix loop works only `agent/*` and `repair/*` branches, because Dependabot
rewrites its own. On 2026-12-01 eight such pull requests sat open across the
fleet. The answer is an ordinary fleet card that makes the same update on its
own `agent/DRE-<n>-…` branch, and `scripts/dependabot_takeover.py` says what
that card is. What these tests pin, one class per acceptance criterion:

  * THE CANDIDATE — bureau-pipeline #1551, replayed from its real body and its
    real verdict, is one; an older head, an APPROVE, no verdict, a person's
    `dependabot/*` branch and a verdict written by anyone but the QA bot are
    not. The two existing parsers read the verdict line.
  * THE CARD — its first line, Dependabot's version lines, the quoted findings
    with no verdict marker in them and within the limit, the instruction, the
    already-on-the-default-branch sentence word for word, the sentence that
    keeps a closing keyword off the Dependabot pull request's number (and
    neither it nor the body carries one), and the two acceptance criteria;
    its title and labels pass the live card gate.
  * THE RECEIPT — what the pull request is told, and the reader that finds the
    card again counting only the worker bot's comments.
  * THE LOOKUP — `linear_ops.find_by_pr_url` tells the automation card from
    the takeover card by the line that carries the URL, with Linear stubbed.

No test reads GitHub or Linear. The fixtures below are copied from the live
pull requests on 2026-12-02; the #4772 verdict keeps its header, summary and
first finding, and is otherwise cut.

Run: cd bureau-pipeline && python3 -m pytest tests/test_dependabot_takeover.py -v
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
MODULE = SCRIPTS / "dependabot_takeover.py"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import dependabot_card  # noqa: E402
import linear_ops  # noqa: E402
import merge_gate  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402
import validate_card  # noqa: E402
import verdict_cause  # noqa: E402

try:
    import dependabot_takeover  # noqa: E402
except ImportError:  # RED on the unfixed tree: the module does not exist yet
    dependabot_takeover = None


# --------------------------------------------------------------------------- #
# fixtures, copied from the live pull requests                                 #
# --------------------------------------------------------------------------- #

PR_1551_BODY = r'''**Card:** DRE-9522 — filed by the reconcile sweep for this dependabot pull request (DRE-3665); linear-sync and the console read the card id here.

Bumps the actions-minor-patch group with 2 updates in the / directory: [actions/create-github-app-token](https://github.com/actions/create-github-app-token) and [aws-actions/configure-aws-credentials](https://github.com/aws-actions/configure-aws-credentials).

Updates `actions/create-github-app-token` from 3.3.0 to 3.4.0
<details>
<summary>Release notes</summary>
<p><em>Sourced from <a href="https://github.com/actions/create-github-app-token/releases">actions/create-github-app-token's releases</a>.</em></p>
<blockquote>
<h2>v3.4.0</h2>
<h2><a href="https://github.com/actions/create-github-app-token/compare/v3.3.0...v3.4.0">3.4.0</a> (2026-11-18)</h2>
<h3>Features</h3>
<ul>
<li>bump actions/setup-node from 6 to 7 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/410">#410</a>) (<a href="https://github.com/actions/create-github-app-token/commit/09c1ab7079f14af5f0d64c9325739c49a8541f56">09c1ab7</a>)</li>
<li>bump actions/stale from 10 to 11 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/409">#409</a>) (<a href="https://github.com/actions/create-github-app-token/commit/679345a20e2e07130130e6cf0301b9e897f18cd5">679345a</a>)</li>
<li>bump stefanzweifel/git-auto-commit-action from 7.2.0 to 7.2.1 in the github-actions group (<a href="https://redirect.github.com/actions/create-github-app-token/issues/408">#408</a>) (<a href="https://github.com/actions/create-github-app-token/commit/660c44c8ce22207448fbba2730cd2913052c9de3">660c44c</a>)</li>
</ul>
<h3>Bug Fixes</h3>
<ul>
<li><strong>deps:</strong> bump undici (<a href="https://redirect.github.com/actions/create-github-app-token/issues/406">#406</a>) (<a href="https://github.com/actions/create-github-app-token/commit/18e9994c8d13ac7c7e2bbcc3355a1a4f31d30de7">18e9994</a>)</li>
</ul>
<h2>v3.4.0-beta</h2>
<h2><a href="https://github.com/actions/create-github-app-token/compare/v3.3.0...v3.4.0-beta">3.4.0-beta</a> (2026-11-17)</h2>
<h3>Features</h3>
<ul>
<li>support GitHub Actions OIDC authentication (<a href="https://redirect.github.com/actions/create-github-app-token/issues/411">#411</a>) (<a href="https://github.com/actions/create-github-app-token/commit/8240f10d3ae05b4d450da83e8e247111a36eaf2c">8240f10</a>)</li>
</ul>
</blockquote>
</details>
<details>
<summary>Changelog</summary>
<p><em>Sourced from <a href="https://github.com/actions/create-github-app-token/blob/main/CHANGELOG.md">actions/create-github-app-token's changelog</a>.</em></p>
<blockquote>
<h1>Changelog</h1>
<h2><a href="https://github.com/actions/create-github-app-token/compare/v3.3.0...v3.4.0">3.4.0</a> (2026-11-18)</h2>
<h3>Features</h3>
<ul>
<li>bump actions/setup-node from 6 to 7 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/410">#410</a>) (<a href="https://github.com/actions/create-github-app-token/commit/09c1ab7079f14af5f0d64c9325739c49a8541f56">09c1ab7</a>)</li>
<li>bump actions/stale from 10 to 11 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/409">#409</a>) (<a href="https://github.com/actions/create-github-app-token/commit/679345a20e2e07130130e6cf0301b9e897f18cd5">679345a</a>)</li>
<li>bump stefanzweifel/git-auto-commit-action from 7.2.0 to 7.2.1 in the github-actions group (<a href="https://redirect.github.com/actions/create-github-app-token/issues/408">#408</a>) (<a href="https://github.com/actions/create-github-app-token/commit/660c44c8ce22207448fbba2730cd2913052c9de3">660c44c</a>)</li>
</ul>
<h3>Bug Fixes</h3>
<ul>
<li><strong>deps:</strong> bump undici (<a href="https://redirect.github.com/actions/create-github-app-token/issues/406">#406</a>) (<a href="https://github.com/actions/create-github-app-token/commit/18e9994c8d13ac7c7e2bbcc3355a1a4f31d30de7">18e9994</a>)</li>
</ul>
<h2><a href="https://github.com/actions/create-github-app-token/compare/v3.2.0...v3.3.0">3.3.0</a> (2026-10-12)</h2>
<h3>Features</h3>
<ul>
<li>update permission inputs (<a href="https://redirect.github.com/actions/create-github-app-token/issues/399">#399</a>) (<a href="https://github.com/actions/create-github-app-token/commit/a47236f79f79fcbc3532af49fe3a5ded89529b6e">a47236f</a>)</li>
</ul>
<h3>Bug Fixes</h3>
<ul>
<li><strong>deps:</strong> bump nested undici from 6.24.0 to 6.29.0 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/403">#403</a>) (<a href="https://github.com/actions/create-github-app-token/commit/12461a3a794e67c032f1eff5bb95ece9427eb4fb">12461a3</a>)</li>
<li><strong>deps:</strong> bump the production-dependencies group across 1 directory with 3 updates (<a href="https://redirect.github.com/actions/create-github-app-token/issues/395">#395</a>) (<a href="https://github.com/actions/create-github-app-token/commit/a69c19ddfdf8e1ab093900e0064524ce9309c807">a69c19d</a>)</li>
</ul>
<h2><a href="https://github.com/actions/create-github-app-token/compare/v3.1.1...v3.2.0">3.2.0</a> (2026-05-12)</h2>
<h3>Features</h3>
<ul>
<li>add support for enterprise-level GitHub Apps (<a href="https://redirect.github.com/actions/create-github-app-token/issues/263">#263</a>) (<a href="https://github.com/actions/create-github-app-token/commit/952a2a7073df6bfa5f49bc469ec895b6ec1acea4">952a2a7</a>)</li>
<li>support full repository names in <code>repositories</code> input (<a href="https://redirect.github.com/actions/create-github-app-token/issues/372">#372</a>) (<a href="https://github.com/actions/create-github-app-token/commit/85eb8dd41472213aed25d1a126460e0069138ab6">85eb8dd</a>)</li>
</ul>
<h3>Bug Fixes</h3>
<ul>
<li><strong>deps:</strong> bump <code>@​actions/core</code> from 3.0.0 to 3.0.1 in the production-dependencies group (<a href="https://redirect.github.com/actions/create-github-app-token/issues/364">#364</a>) (<a href="https://github.com/actions/create-github-app-token/commit/43e5c345bfd4d4f3ecea019ad0042001a09dd857">43e5c34</a>)</li>
<li>validate private-key input (<a href="https://redirect.github.com/actions/create-github-app-token/issues/376">#376</a>) (<a href="https://github.com/actions/create-github-app-token/commit/f24bbd89643991c0de27ae823c01791b2c6bafdd">f24bbd8</a>)</li>
</ul>
</blockquote>
</details>
<details>
<summary>Commits</summary>
<ul>
<li><a href="https://github.com/actions/create-github-app-token/commit/f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc"><code>f418cff</code></a> chore(main): release 3.4.0 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/415">#415</a>)</li>
<li><a href="https://github.com/actions/create-github-app-token/commit/09c1ab7079f14af5f0d64c9325739c49a8541f56"><code>09c1ab7</code></a> feat: bump actions/setup-node from 6 to 7 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/410">#410</a>)</li>
<li><a href="https://github.com/actions/create-github-app-token/commit/01b8009bd6d3d8cce95b612d9793c2b76ef46ee3"><code>01b8009</code></a> test: strip ANSI escape codes from snapshot output (<a href="https://redirect.github.com/actions/create-github-app-token/issues/412">#412</a>)</li>
<li><a href="https://github.com/actions/create-github-app-token/commit/e05686484174f08cd73b6c67321c77132a9ace91"><code>e056864</code></a> build(deps-dev): bump undici from 8.12.3 to 8.12.4 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/416">#416</a>)</li>
<li><a href="https://github.com/actions/create-github-app-token/commit/679345a20e2e07130130e6cf0301b9e897f18cd5"><code>679345a</code></a> feat: bump actions/stale from 10 to 11 (<a href="https://redirect.github.com/actions/create-github-app-token/issues/409">#409</a>)</li>
<li><a href="https://github.com/actions/create-github-app-token/commit/660c44c8ce22207448fbba2730cd2913052c9de3"><code>660c44c</code></a> feat: bump stefanzweifel/git-auto-commit-action from 7.2.0 to 7.2.1 in the gi...</li>
<li><a href="https://github.com/actions/create-github-app-token/commit/18e9994c8d13ac7c7e2bbcc3355a1a4f31d30de7"><code>18e9994</code></a> fix(deps): bump undici (<a href="https://redirect.github.com/actions/create-github-app-token/issues/406">#406</a>)</li>
<li>See full diff in <a href="https://github.com/actions/create-github-app-token/compare/64ab729a6294000f5aa4a4bc0b73d1f32bc45510...f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc">compare view</a></li>
</ul>
</details>
<br />

Updates `aws-actions/configure-aws-credentials` from 6.3.0 to 6.3.1
<details>
<summary>Release notes</summary>
<p><em>Sourced from <a href="https://github.com/aws-actions/configure-aws-credentials/releases">aws-actions/configure-aws-credentials's releases</a>.</em></p>
<blockquote>
<h2>v6.3.1</h2>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.3.0...v6.3.1">6.3.1</a> (2026-11-25)</h2>
<h3>Bug Fixes</h3>
<ul>
<li>abort proxied requests when CONNECT does not return HTTP 200 (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2037">#2037</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/f9f13dcf7f3201e964ea61246bdc67dbd587c335">f9f13dc</a>)</li>
</ul>
</blockquote>
</details>
<details>
<summary>Changelog</summary>
<p><em>Sourced from <a href="https://github.com/aws-actions/configure-aws-credentials/blob/main/CHANGELOG.md">aws-actions/configure-aws-credentials's changelog</a>.</em></p>
<blockquote>
<h1>Changelog</h1>
<p>All notable changes to this project will be documented in this file. See <a href="https://github.com/conventional-changelog/standard-version">standard-version</a> for commit guidelines.</p>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.3.1...v6.3.2">6.3.2</a> (2026-11-30)</h2>
<h3>Bug Fixes</h3>
<ul>
<li>explictly disabling using existing creds works now (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2047">#2047</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/ba75ef8845e118a89b467015713752e35b644c4a">ba75ef8</a>)</li>
</ul>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.3.0...v6.3.1">6.3.1</a> (2026-11-25)</h2>
<h3>Bug Fixes</h3>
<ul>
<li>abort proxied requests when CONNECT does not return HTTP 200 (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2037">#2037</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/f9f13dcf7f3201e964ea61246bdc67dbd587c335">f9f13dc</a>)</li>
</ul>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.2.4...v6.3.0">6.3.0</a> (2026-09-11)</h2>
<h3>Features</h3>
<ul>
<li>add translate-env-variables option (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/1961">#1961</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/57b83659c2db2eb3b9c655186bef9a6a8f6620cb">57b8365</a>)</li>
</ul>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.2.3...v6.2.4">6.2.4</a> (2026-08-31)</h2>
<h3>Bug Fixes</h3>
<ul>
<li>account-ids handling, mask proxy as secret in logs (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/1943">#1943</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/aa6526434b08748f8776b29964e3f1f5d90e7b63">aa65264</a>)</li>
<li>skip backoff sleep after the final retryAndBackoff attempt (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/1937">#1937</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/3852440c21363386b7b790605685d08a7c1a4876">3852440</a>)</li>
</ul>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.2.2...v6.2.3">6.2.3</a> (2026-07-22)</h2>
<h3>Bug Fixes</h3>
<ul>
<li>attach git credentials before Tag Major Version push (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/1877">#1877</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/9ae780b171afa8c5a3a6a2d154a765b709492482">9ae780b</a>)</li>
<li>PackedPolicyTooLarge detection in STS tags (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/1899">#1899</a>) (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/fa8d6a57bbf44b34439fb080bbdadc7c92c285eb">fa8d6a5</a>)</li>
</ul>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.2.1...v6.2.2">6.2.2</a> (2026-07-07)</h2>
<h3>Miscellaneous Chores</h3>
<ul>
<li>release 6.2.2 (<a href="https://github.com/aws-actions/configure-aws-credentials/commit/d01d678e65d6d2bd9d5ca7a95d6f07b00e25f2c2">d01d678</a>)</li>
</ul>
<h2><a href="https://github.com/aws-actions/configure-aws-credentials/compare/v6.2.0...v6.2.1">6.2.1</a> (2026-06-26)</h2>
<!-- raw HTML omitted -->
</blockquote>
<p>... (truncated)</p>
</details>
<details>
<summary>Commits</summary>
<ul>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/45666896f5d8e0f10ae255413f3a4cdd03bdc8f5"><code>4566689</code></a> chore(main): release 6.3.1 (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2044">#2044</a>)</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/604a2754b2866353c394126ba7c532f28a7a8a60"><code>604a275</code></a> chore(deps-dev): bump the vitest group across 1 directory with 2 updates (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2038">#2038</a>)</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/09f23a7abf4e3ff55c190bc8150f60c1177ea7c2"><code>09f23a7</code></a> chore: Update dist</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/fcf719e8b6632e4f28e4f3837971ea7ec77e460b"><code>fcf719e</code></a> chore(deps): bump <code>@​aws-sdk/client-sts</code> from 3.1164.0 to 3.1175.0 (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2042">#2042</a>)</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/27ebcfae2040c52c116ad46b3563d949a90bdb4c"><code>27ebcfa</code></a> chore(deps-dev): bump <code>@​biomejs/biome</code> from 2.6.6 to 2.6.8 (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2040">#2040</a>)</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/aa4ab60741bfeccae87e7d8fadd2a5ca8fb576ae"><code>aa4ab60</code></a> chore: Update dist</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/af12814245b5079c20e3ff44dc71d8255444aeb4"><code>af12814</code></a> chore(deps-dev): bump <code>@​aws-sdk/credential-provider-env</code> (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2039">#2039</a>)</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/c75b23c2a1a560c190e6fb61e218e0417bcb8538"><code>c75b23c</code></a> chore(deps-dev): bump memfs from 4.80.0 to 4.80.1 (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2036">#2036</a>)</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/7466f1e7de7e9bb6bcb2019e5a88f017ec425060"><code>7466f1e</code></a> chore: Update dist</li>
<li><a href="https://github.com/aws-actions/configure-aws-credentials/commit/8db220dc0479cf8d0a2206a21e437e913b9d0b29"><code>8db220d</code></a> chore(deps): bump basic-ftp and proxy-agent (<a href="https://redirect.github.com/aws-actions/configure-aws-credentials/issues/2046">#2046</a>)</li>
<li>Additional commits viewable in <a href="https://github.com/aws-actions/configure-aws-credentials/compare/e1253824e5c10ff9df46874f81ed3ec929e19cfd...45666896f5d8e0f10ae255413f3a4cdd03bdc8f5">compare view</a></li>
</ul>
</details>
<br />

<!-- codesmith:footer -->
---
<a href="https://dashboardbackend.blacksmith.sh/track/run-proof?expires=1798768820&installation_model_id=442121&pr_number=1551&ref=codesmith_pr_footer&repository=dreadnought-foundry%2Fbureau-pipeline&return_to=https%3A%2F%2Fgithub.com%2Fdreadnought-foundry%2Fbureau-pipeline%2Fpull%2F1551&variant=see_it_in_action&signature=a390e941a6f72068a29e3b3c48a90e97292672ca19177f80406946d3ee10b51b"><picture><source media="(prefers-color-scheme: dark)" srcset="https://pr-comments-assets.blacksmith.sh/codesmith/proof-see-it-in-action-v2-dark.svg"><source media="(prefers-color-scheme: light)" srcset="https://pr-comments-assets.blacksmith.sh/codesmith/proof-see-it-in-action-v2-light.svg"><img alt="See it in action" src="https://pr-comments-assets.blacksmith.sh/codesmith/proof-see-it-in-action-v2-dark-3x.png" width="132" height="28"></picture></a>
<sup><a href="https://app.blacksmith.sh/dreadnought-foundry/codesmith/bureau-pipeline/pr/1551?autoLogin=true&ref=codesmith_pr_footer">Open in [code]smith</a> · Need help on this PR? Tag <code>@codesmith-bot</code> with what you need.</sup>

<!-- codesmith:autofix:disabled -->
<!-- /codesmith:footer -->'''


#: The critic's verdict on #1551, as posted, but for one row of its awk table:
#: DRE-9729 cut the row for the Operator Agent's workflow, a file it deleted,
#: so the table counts 28 files and shows 27. Nothing here reads the table.
PR_1551_VERDICT = r'''🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @df923e755ddfa096c3004870dffa0e16faa529c0 content:aa78e0badd1f1c30f715ece2c15d5aee06fd77c391f9e617810ffdebb9d24533


## Summary

This is routine housekeeping. It moves two outside tools our build robots rely
on to their newest safe releases — one small feature release, one single bug
fix. Both moves are correct, and I confirmed each one points at exactly the
release it claims to.

It still cannot ship as it stands.

The part I want to flag: twelve of our own safety checks have the OLD release
numbers written inside them. Updating the tools makes those checks report a
problem that is not real. Nothing in the product is broken — the checks are
simply out of date with the update, and until somebody brings them along, the
automatic approval step refuses to let the change through, correctly.

There is a second, older problem underneath it. One of our safety gates cannot
start at all on a change opened by the update robot, because that robot is
deliberately denied the passwords the gate needs. The identical failure stopped
last month's update, that update was then abandoned, and the same thing will
happen every month until the gate is repaired. So this one is not really a
fault in today's change — it is a recurring hole that keeps throwing away safe
updates.

Risk if we ship it as is: we cannot. The approval step will not pass it, and
that is the approval step working.

Risk if we leave it: we stay a month behind on two tools, one of them carrying
a security fix, and we go on discarding these updates unread.

My recommendation: hold this change, bring the twelve stale checks up to the
new release numbers, and open separate work for the gate so next month's
update does not die the same way.

## For the fixing agent

### Scope of this review

All 28 changed files reviewed; none skipped. The whole diff reduces to two
distinct lines repeated across the 28 workflow files — I verified that
mechanically rather than by eye:

```
$ awk '/^diff --git /{f=$4; sub("^b/","",f)} /^\+[^+]/{add[f]++} /^-[^-]/{del[f]++} /^\+[^+]/{if ($0 !~ /uses: actions\/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3\.4\.0$/ && $0 !~ /uses: aws-actions\/configure-aws-credentials@45666896f5d8e0f10ae255413f3a4cdd03bdc8f5 # v6\.3\.1$/) other[f]++} END{for (k in add) printf "%-45s +%-4s -%-4s unexpected=%s\n", k, add[k], del[k], (other[k]?other[k]:0)}' /tmp/qa-full.diff | sort
.github/workflows/agent-fix.yml               +12   -12   unexpected=0
.github/workflows/agent-task.yml              +9    -9    unexpected=0
.github/workflows/alarm-repair.yml            +1    -1    unexpected=0
.github/workflows/channel-watch.yml           +1    -1    unexpected=0
.github/workflows/deliver-rescue.yml          +1    -1    unexpected=0
.github/workflows/groom-week.yml              +1    -1    unexpected=0
.github/workflows/groomer.yml                 +9    -9    unexpected=0
.github/workflows/harness.yml                 +8    -8    unexpected=0
.github/workflows/hygiene.yml                 +1    -1    unexpected=0
.github/workflows/linear-sync.yml             +2    -2    unexpected=0
.github/workflows/medic.yml                   +2    -2    unexpected=0
.github/workflows/merge-gate.yml              +2    -2    unexpected=0
.github/workflows/model-adoption.yml          +10   -10   unexpected=0
.github/workflows/nightly-watch.yml           +1    -1    unexpected=0
.github/workflows/parts-count.yml             +1    -1    unexpected=0
.github/workflows/parts-roster.yml            +1    -1    unexpected=0
.github/workflows/parts-sweep.yml             +5    -5    unexpected=0
.github/workflows/plan.yml                    +37   -37   unexpected=0
.github/workflows/promote-channel.yml         +2    -2    unexpected=0
.github/workflows/proof-task.yml              +12   -12   unexpected=0
.github/workflows/qa-review.yml               +8    -8    unexpected=0
.github/workflows/reconcile.yml               +6    -6    unexpected=0
.github/workflows/red-main-repair.yml         +6    -6    unexpected=0
.github/workflows/release-train.yml           +2    -2    unexpected=0
.github/workflows/tests.yml                   +2    -2    unexpected=0
.github/workflows/triage-repair.yml           +3    -3    unexpected=0
.github/workflows/verify.yml                  +7    -7    unexpected=0
```

158 added / 158 deleted, every added line one of the two expected pin lines,
zero unexpected. No scope creep inside the diff.

### What passes the dependency policy

- **semver class — OK.** `actions/create-github-app-token` 3.3.0 → 3.4.0
  (minor), `aws-actions/configure-aws-credentials` 6.3.0 → 6.3.1 (patch). No
  major in the group.
- **Pin integrity — OK.** All four SHAs resolve to exactly the tags their
  trailing comments name:

```
$ gh api repos/actions/create-github-app-token/git/ref/tags/v3.4.0 --jq '.object.sha'
f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc
$ gh api repos/actions/create-github-app-token/git/ref/tags/v3.3.0 --jq '.object.sha'
64ab729a6294000f5aa4a4bc0b73d1f32bc45510
$ gh api repos/aws-actions/configure-aws-credentials/git/ref/tags/v6.3.1 --jq '.object.sha'
45666896f5d8e0f10ae255413f3a4cdd03bdc8f5
$ gh api repos/aws-actions/configure-aws-credentials/git/ref/tags/v6.3.0 --jq '.object.sha'
e1253824e5c10ff9df46874f81ed3ec929e19cfd
```

  and `scripts/check_action_pins.py --resolve` agrees at the PR head: `376
  pinned reference(s): 376 agree, 0 name a release the sha is not, 0 unknown`.
- **Changelog risk — low, and checked rather than assumed.** `action.yml` is
  byte-identical v3.3.0 → v3.4.0 and byte-identical v6.3.0 → v6.3.1 (`diff -u`
  on each pair exits 0), so no input was added, removed or renamed and
  `runs.using` did not move off `node24`. v3.4.0 changes only the action's own
  CI workflows, `dist/*.cjs` (an `undici` security bump) and package metadata;
  v6.3.1 is one fix, "abort proxied requests when CONNECT does not return HTTP
  200", touching `src/ProxyResolver.ts` and `src/helpers.ts`. The OIDC feature
  in the body's release-notes excerpt is from the `v3.4.0-beta` prerelease and
  is not reflected in `action.yml`, so it changes nothing for our call sites.
- `TDD commit discipline` passes on this head, and the `dependabot/` branch
  owes no `What's new:` line (`whats_new.required_for`).

### Finding 1 — BLOCKING: twelve checks record the pre-bump pins as literals

The bump moves pins that seven test modules hold as string constants, so the
suite goes red. At the PR head (`df923e7`), full history available:

```
$ cd /tmp/pr1551 && BUREAU_REQUIRE_GIT_HISTORY=1 python3 -m pytest \
    tests/test_app_token_inputs.py tests/test_proof_task_workflow.py \
    tests/test_node24_action_runtime.py tests/test_groomer_verify_wiring.py \
    tests/test_model_home_scope.py tests/test_groomer_wiring.py \
    tests/test_operator_do_workflow.py -q -p no:cacheprovider --tb=no
FAILED tests/test_app_token_inputs.py::test_each_pin_comment_names_the_recorded_version
FAILED tests/test_app_token_inputs.py::test_every_pinned_sha_is_recorded
FAILED tests/test_app_token_inputs.py::test_each_exception_is_still_needed[exception0]
FAILED tests/test_proof_task_workflow.py::ReadOnlyIdentityTest::test_the_mint_is_read_only_by_its_permissions
FAILED tests/test_proof_task_workflow.py::CallerAwsIdentityTest::test_the_action_is_at_release_trains_pin
FAILED tests/test_proof_task_workflow.py::CallerAwsIdentityTest::test_the_session_length_is_the_callers_variable_and_nothing_else_moved
FAILED tests/test_node24_action_runtime.py::test_the_pin_is_the_recorded_node24_sha_and_version
FAILED tests/test_groomer_verify_wiring.py::RoutingJobTest::test_the_lookup_job_is_byte_identical_to_main
FAILED tests/test_model_home_scope.py::test_every_named_step_reads_the_home_and_holds_the_token
FAILED tests/test_model_home_scope.py::test_every_live_model_home_mint_asks_for_no_subset
FAILED tests/test_groomer_wiring.py::VerifyJobHoldsNoWriteTokenTest::test_the_app_token_is_read_only_and_scoped_to_the_cards_repo
FAILED tests/test_operator_do_workflow.py::TestTheMints::test_the_app_token_inputs_suite_passes_with_no_new_exception
12 failed, 475 passed, 20 subtests passed in 93.92s (0:01:33)
```

The same seven modules on `main` (`4413186`), same command, same machine:

```
$ cd /home/runner/work/bureau-pipeline/bureau-pipeline && BUREAU_REQUIRE_GIT_HISTORY=1 python3 -m pytest \
    tests/test_app_token_inputs.py tests/test_proof_task_workflow.py \
    tests/test_node24_action_runtime.py tests/test_groomer_verify_wiring.py \
    tests/test_model_home_scope.py tests/test_groomer_wiring.py \
    tests/test_operator_do_workflow.py -q -p no:cacheprovider --tb=no
487 passed, 20 subtests passed in 96.02s (0:01:36)
```

So all twelve are caused by this diff, not inherited. Sample assertion:

```
>                   assert step["uses"].startswith(PINNED), (path.name, step["id"])
E                   AssertionError: ('agent-fix.yml', 'model_home')
E                   assert False
E                    +  where False = 'actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc'.startswith('actions/create-github-app-token@64ab729a6294000f5aa4a4bc0b73d1f32bc45510')
tests/test_model_home_scope.py:478: AssertionError
```

**One caution before you start.** A thirteenth test,
`tests/test_proof_task_workflow.py::ParkCompletesThreeLinesTest::test_the_diff_touches_no_other_step`,
fails on a shallow checkout at this head and ALSO fails on `main` there — it is
an artifact of the missing history (`_before_and_after()` falls through its
`git log -S` lookup to the merge-base branch), not a consequence of the bump.
With full history it passes at the PR head. Do not "fix" it.

What to change, file by file:

1. **`tests/fixtures/create-github-app-token-inputs.json`** — add a `pins`
   entry keyed `f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc` with
   `"version": "v3.4.0"`, `"action_yml":
   "https://github.com/actions/create-github-app-token/blob/f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc/action.yml"`
   and the release's declared `inputs`. v3.4.0's `action.yml` is byte-identical
   to v3.3.0's, so the `inputs` list is the existing `64ab729…` entry's list
   copied verbatim — say so in the entry or the commit message, since the whole
   point of the fixture is that the list was read off the release and not
   guessed. This one entry clears
   `test_every_pinned_sha_is_recorded`,
   `test_each_pin_comment_names_the_recorded_version`,
   `test_each_exception_is_still_needed[exception0]`,
   `test_no_step_passes_an_undeclared_input`, and
   `tests/test_operator_do_workflow.py::TestTheMints::test_the_app_token_inputs_suite_passes_with_no_new_exception`
   (that one just re-runs the module).

2. **`tests/test_app_token_inputs.py:105-108`** — the
   `test_the_release_declares_no_variables_input` parametrize list carries
   v3.2.0 and v3.3.0 only. Add `"f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc",  #
   v3.4.0`. Not currently failing, but that test is the recorded reason the
   model-home mints ask for no `permission-*` subset, and without the new entry
   the pin the tree actually carries is the one release nothing asserts it for.

3. **`tests/test_model_home_scope.py:31`** — `PINNED` to
   `actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc`,
   and line 245's `f"{PINNED} # v3.3.0"` to `# v3.4.0`.

4. **`tests/test_groomer_wiring.py:1155`** — the literal
   `…@64ab729a6294000f5aa4a4bc0b73d1f32bc45510` to the new SHA.

5. **`tests/test_groomer_verify_wiring.py:73`** — re-take `LOOKUP_SHA256` to
   `e5462e2f0775b51fd858d86c6775b09f7bd8ca0fc58e7e115384650ac0f5c2ab` (that is
   the value the failing assertion reports for the head). Extend the comment
   above it the way DRE-8857 already did for the v3.2.0 → v3.3.0 move: it
   records each re-take and why the job's text changed, and a re-take with no
   note turns a deliberate pin move into an unexplained edit of a job the
   comment says is never edited. Confirm by eye that the only changed line
   inside the `lookup:` job is the mint's `uses:`.

6. **`tests/test_proof_task_workflow.py:63-68`** — `APP_TOKEN_VERSION`
   `"v3.3.0"` → `"v3.4.0"` and the App-token SHA beside it → `f418cff…`; the
   `AWS_CREDS` pin → `45666896f5d8e0f10ae255413f3a4cdd03bdc8f5` / `v6.3.1`.

7. **`tests/test_node24_action_runtime.py:57-67`** — `PINNED_VERSION`
   `"v6.3.0"` → `"v6.3.1"` and the recorded SHA → `45666896…`. Its docstring
   (lines 14-33) records which release is newest and summarizes v6.3.0's notes;
   update it to v6.3.1's single fix, "abort proxied requests when CONNECT does
   not return HTTP 200", and keep the `runs.using: node24` claim — v6.3.1's
   `action.yml` is byte-identical to v6.3.0's, so node24 still holds.

8. **Prose that now names the wrong pin** (engineering standard: a change that
   contradicts a document updates that document in the same pull request) —
   `config/README.md:506` and `scripts/check_model_home_scope.py:49` and `:115`
   all read "(v3.2.0, and v3.3.0 after it) declares no input for repository
   variables". After this bump the live pin is v3.4.0 and none of the three
   mentions it. Add it, on the evidence that v3.4.0's `action.yml` is identical
   to v3.3.0's.

A durable alternative worth considering instead of items 3, 4, 6 and 7: have
those modules read the pin out of the workflow files once and assert that every
mint agrees, rather than each holding its own copy of the SHA. The guard that
matters — "no mint drifts off the one reviewed pin" — survives, and a reviewed
bump stops costing seven file edits. `scripts/check_action_pins.py --resolve`
already covers the separate question of whether the pin is the release it
claims. That is a judgment call and a bigger change than this branch should
carry; raise it as its own card rather than doing it here.

### Finding 2 — BLOCKING: `replay / groom` cannot start on a Dependabot head

Two check runs on `df923e7` are `failure`, and the merge gate counts only
`{"success", "skipped", "neutral"}` as green (`GREEN_CONCLUSIONS`,
`scripts/merge_gate.py:540`), so this pull request cannot merge while they
stand.

`replay / groom` — job `142993368947` in run `46745154702` (Groom Replay Gate,
`pull_request`, head `df923e755ddfa096c3004870dffa0e16faa529c0`) — completed
`failure` with ZERO steps, a startup failure. Its annotation:

```
$ gh api repos/dreadnought-foundry/bureau-pipeline/check-runs/142993368947/annotations --jq '.[] | {annotation_level, message}'
{"annotation_level":"failure","message":"Error when evaluating 'secrets'. .github/workflows/groom-replay-gate.yml (Line: 119, Col: 11): Secret LINEAR_API_KEY is required, but not provided while calling."}
```

This is `standards/vendor-boundaries.md` Q2, live: a dependabot-triggered
`pull_request` run gets the separate, empty Dependabot secrets store, and
`secrets: inherit` on `groom-replay-gate.yml:127` passes nothing, while
`groomer.yml:160-162` declares `LINEAR_API_KEY: required: true`.

The gate reached the replay because the bump touches `groomer.yml`, which is in
`groom_replay_gate.VERIFY_STEP_PATHS` (`scripts/groom_replay_gate.py:135-140`).
The `reach` job said so itself — job `142993369437` in the same run:

```
reach	UNKNOWN STEP	2026-12-01T21:06:36.8937078Z groom-replay-gate: reach true cards=13 — .github/workflows/groomer.yml
```

`judge` (job `142993403563`) then failed downstream on the artifact the replay
never produced: `##[error]Unable to download artifact(s): Artifact not found
for name: groom-proposal-verified`.

**The gate's own premortem is wrong about this, and must be corrected.**
`.github/workflows/groom-replay-gate.yml:32-34` reads "A Dependabot pull
request touches no verify-step path, so `reach` is false and nothing calls a
model." `groomer.yml` is itself a verify-step path, so every grouped
github-actions bump touches one. Fix the comment in whichever change fixes the
gate.

**It has already cost one update.** The identical annotation appears on PR
#1351's `replay / groom` (job `125186003319`, 2026-11-01), differing only in
the line number:

```
$ gh api repos/dreadnought-foundry/bureau-pipeline/check-runs/125186003319/annotations --jq '.[] | .message'
Error when evaluating 'secrets'. .github/workflows/groom-replay-gate.yml (Line: 118, Col: 11): Secret LINEAR_API_KEY is required, but not provided while calling.
```

PR #1351 was closed unmerged on 2026-11-02. Without a fix this recurs on every
monthly grouped github-actions bump.

Two shapes that would work, both honoring CI rule 1:

- **(a) Skip the replay on a head the store cannot serve.** A job-level `if:`
  on `replay` and on `judge` excluding a `dependabot/` head (or a
  `github.actor == 'dependabot[bot]'` test). A job that runs and decides to
  skip concludes `skipped`, which the gate admits; a `paths:` filter would
  create no check run at all and wedge the gate forever, so do not reach for
  one. `judge`'s condition is `!cancelled() && reached && cases != '0'` —
  whatever gates `replay` must gate `judge` too, or `judge` stays red on the
  missing artifact. State plainly in the comment that the gate is not run on a
  robot head because the credentials are unavailable there, not because the
  risk is absent.
- **(b) Narrow `reach`.** Return `false` when every change to a
  `VERIFY_STEP_PATHS` file is a third-party action pin move. More precise, more
  machinery, and it must keep failing open on any input it cannot parse. If you
  take this one it needs its own RED test per
  `standards/engineering.md`.

I did not pick between them — that is a design call for whoever owns the gate.

### Finding 3 — process note, not a defect in the diff

This repo's own `.github/dependabot.yml` records that "nothing in the fleet
fixes a `dependabot/*` branch" (the DRE-4336 note, written off PR #452). If
that still holds, finding 1 cannot be repaired on this head by the fix loop,
and the realistic route is: land the recorded-pin updates (items 1-8 above) as
their own card against `main`, then let Dependabot rebase or re-file this
bump, which will then be green. Finding 2 needs a card of its own either way.
I am naming this so nobody spends fix-loop rounds pushing at a branch the loop
cannot own.

### Coverage of my own check

I ran, at the PR head, every test module in the repo that mentions
`create-github-app-token` (50 files) plus
`tests/test_node24_action_runtime.py`, against a clean `main` baseline of the
same files. A whole-suite run at the head was still in flight when I wrote
this, so I assert nothing about modules outside that set; `python3 -m pytest
tests -q` at `df923e7` with full history would settle whether any further
module records either pin. Nothing I found outside that set suggests one does —
`git grep -l "create-github-app-token" -- tests` and `git grep -n
"configure-aws-credentials"` are how I built the set, and both are repeatable.

🕰️ PR description read at 2026-12-01T21:09:07Z.
'''


PR_1551_DISPATCH_RECEIPT = r'''🔁 dependabot-review-dispatch @df923e755ddfa096c3004870dffa0e16faa529c0: dependabot-triggered pull_request runs get GitHub's empty Dependabot secrets store, so the reconcile sweep dispatched the critic via workflow_dispatch instead (DRE-2047). At most 2 dispatches per head sha — a crashed review run earns one retry (DRE-2071); a rebase re-arms a fresh budget.

📎 pipeline-act: dependabot-review-forced · kind: recovery · state: dispatched · next: qa-review.yml · discharges: nothing · subscriber: qa-review.yml · tag: dependabot-review-dispatch'''


PR_4772_BODY = r'''[//]: # (dependabot-start)
⚠️  **Dependabot is rebasing this PR** ⚠️ 

Rebasing might not happen immediately, so don't worry if this takes some time.

Note: if you make any changes to this PR yourself, they will take precedence over the rebase.

---

[//]: # (dependabot-end)

**Card:** DRE-9449 — filed by the reconcile sweep for this dependabot pull request (DRE-3665); linear-sync and the console read the card id here.

Bumps the backend-docker-minor-patch group in /console/backend with 1 update: python.

Updates `python` from 3.14-slim to 3.15-slim


[![Dependabot compatibility score](https://dependabot-badges.githubapp.com/badges/compatibility_score?dependency-name=python&package-manager=docker&previous-version=3.14-slim&new-version=3.15-slim)](https://docs.github.com/en/github/managing-security-vulnerabilities/about-dependabot-security-updates#about-compatibility-scores)

Dependabot will resolve any conflicts with this PR as long as you don't alter it yourself. You can also trigger a rebase manually by commenting `@dependabot rebase`.

[//]: # (dependabot-automerge-start)
[//]: # (dependabot-automerge-end)

---

<details>
<summary>Dependabot commands and options</summary>
<br />

You can trigger Dependabot actions by commenting on this PR:
- `@dependabot rebase` will rebase this PR
- `@dependabot recreate` will recreate this PR, overwriting any edits that have been made to it
- `@dependabot show <dependency name> ignore conditions` will show all of the ignore conditions of the specified dependency
- `@dependabot ignore <dependency name> major version` will close this group update PR and stop Dependabot creating any more for the specific dependency's major version (unless you unignore this specific dependency's major version or upgrade to it yourself)
- `@dependabot ignore <dependency name> minor version` will close this group update PR and stop Dependabot creating any more for the specific dependency's minor version (unless you unignore this specific dependency's minor version or upgrade to it yourself)
- `@dependabot ignore <dependency name>` will close this group update PR and stop Dependabot creating any more for the specific dependency (unless you unignore this specific dependency or upgrade to it yourself)
- `@dependabot unignore <dependency name>` will remove all of the ignore conditions of the specified dependency
- `@dependabot unignore <dependency name> <ignore condition>` will remove the ignore condition of the specified dependency and ignore conditions


</details>

<!-- codesmith:footer -->
---
<sup><a href="https://app.blacksmith.sh/dreadnought-foundry/codesmith/agent-bureau/pr/4772?autoLogin=true&ref=codesmith_pr_footer">Open in [code]smith</a> · Need help on this PR? Tag <code>@codesmith</code> with what you need.</sup>

<!-- codesmith:autofix:disabled -->
<!-- /codesmith:footer -->'''


PR_4772_VERDICT = r'''🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @a293e287faeb79ec97e3d59e07d3aa3a65bae115 content:2b1869a3c46bfb3ff309c118af2ce0be579292a3d2a5de869c2ad3f7b08d4190


## Summary

This is routine monthly maintenance filed by our automated dependency service: it moves the console's back-end service one version forward on the language it is built in.

## For the fixing agent

Snapshot reviewed: head `a293e287faeb79ec97e3d59e07d3aa3a65bae115`, PR body re-read at `updatedAt 2026-12-01T15:39:09Z` (2026-12-01 07:39 PT). Diff is one line: `console/backend/Dockerfile:15`, `FROM python:3.14-slim` → `FROM python:3.15-slim`. No scope creep, semver class is minor (allowed), no lockfile/manifest to drift, `TDD commit discipline` and `Lint · Guards` are green. The findings below are all about what the bump leaves behind.

### 1. BLOCKING — the interpreter bump is half-applied: production moves to 3.15, everything that builds, checks and previews the backend stays on 3.14

`console/backend/Dockerfile:15` is the deployed runtime (`console-release.yml` builds this file into the image App Runner serves). After this PR it is 3.15 while every other interpreter declaration in the repo is still 3.14:

- `console/backend/.python-version:1` — `3.14`
- `console/Makefile:23` — `BACKEND_PYTHON ?= python3.14` (what `make back` builds `backend/.venv` with)
- `console/README.md:23` — "**Python 3.14** — `make back` creates `backend/.venv` with `python3.14`."
- `.github/workflows/ci.yml` — `python-version: "3.14"` at lines 261, 273, 661, 673, 834, 846, 934, 946, 1016, 1028, 1133, 1145, 1568; line 959 states the intent outright: "3.14 is the CI interpreter, matching every other Python job here". The 16 `Console backend shard N` jobs on this very PR run the backend suite on 3.14.
- `docker/docker-compose.yml:84` (`work-back`), `docker/docker-compose.yml:273` (`main-back`), `docker/docker-compose.review.yml:63` (`review-back`) — all still `FROM python:3.14-slim`. Those are the WORK, MAIN and REVIEW stacks, i.e. the stacks the ship-it flow verifies a console change on before it reaches production.

That is precisely the dev/prod drift DRE-1433 exists to prevent — `console/backend/tests/test_runtime_version_pins.py:3-8`: *"Local dev was running on much newer runtimes than the deployed containers … so a fresh setup could fail, or pass locally and break in prod."* The documented remedy from the last interpreter move is in the same docstring, lines 14-17: *"the deployed container and pins were bumped up from 3.12 to python:3.14-slim so dev/prod agree."* All sides moved together, in one deliberate change.

Fix, pick one:

- **(a) Move it properly, in one PR under a deliberate upgrade card** (the shape `.github/dependabot.yml:1-11` already prescribes for anything that is not a routine library bump): `Dockerfile:15`, `.python-version`, `console/Makefile:23`, `console/README.md:23`, the three `python:3.14-slim` lines under `docker/`, and every `python-version: "3.14"` in `.github/workflows/ci.yml` — plus the comment fixes in finding 2 and the guard fix in finding 3.
- **(b) Decline the bump and make the decision durable**: close this PR and add, to the `/console/backend` docker entry in `.github/dependabot.yml` (the stanza whose group is `backend-docker-minor-patch`), an ignore rule for the `python` image, so the interpreter only ever moves by card. A bare close re-files next sweep — see the DRE-2064 note at `.github/dependabot.yml:3-11`.

Do **not** "fix" this by bumping `.python-version` alone and leaving CI on 3.14. The point of the finding is that all four sides agree.
'''


PR_4777_VERDICT = r'''🔎 QA Critic — VERDICT: APPROVE @bf4b8b25684b3d108f3bbf9c3549d444fb3445be content:962ed169dc566e672eec28d92f037a6fc9ba4ff91d8b02a0380d0a31fa3d6a4e


## Summary

This is routine maintenance: it raises the minimum accepted version of one of the off-the-shelf parts the console uses to talk to its database, so we no longer accept three versions that the vendor has since fixed. Nothing the user sees changes.

It delivers what this kind of change is supposed to: a single-line version raise, nothing else riding along.

Good news on risk: the vendor's own release notes for the three versions in question list only fixes — memory use while loading data in bulk, cleaner recovery when a query is canceled, and a few data-conversion corrections. No removals, no behavior anyone depends on changing. Because the console already accepted "this version or newer", it was in practice already running the newer release; this change just makes the floor match reality.

Every automated check on the change passed, including the full console back-end suite across all sixteen shards.

My recommendation: approve and let it merge.

🕰️ PR description read at 2026-12-01T15:53:29Z.
'''



URL_1551 = "https://github.com/dreadnought-foundry/bureau-pipeline/pull/1551"
VERDICT_1551_URL = URL_1551 + "#issuecomment-7326524759"
#: The head the critic reviewed and bound its verdict to.
SHA_1551_REVIEWED = "df923e755ddfa096c3004870dffa0e16faa529c0"
#: The head Dependabot pushed after it — the verdict above does not bind it.
SHA_1551_LATER = "ab5fd04a575886290fda37b91079bc85541758c2"

URL_4772 = "https://github.com/dreadnought-foundry/agent-bureau/pull/4772"
SHA_4772 = "a293e287faeb79ec97e3d59e07d3aa3a65bae115"
SHA_4777 = "bf4b8b25684b3d108f3bbf9c3549d444fb3445be"

QA_BOT = "agent-bureau-qa-bot"
WORKER_BOT = "agent-bureau-bot"

#: The card's sentence, word for word.
ALREADY_SENTENCE = (
    "If the default branch already carries every version this pull request "
    "proposes — another takeover card can make the same update first, as "
    "agent-bureau #4772 and #4773 both move `python:3.14-slim` — open no pull "
    "request: write a `nothing-to-change` blocker that attests each acceptance "
    "criterion against what the default branch carries, and the card is "
    "canceled with no diff."
)

#: The closing-keyword sentence, word for word (DRE-9675). bureau-pipeline
#: #1577's description put `closes` straight before `#1551`, so its merge shut
#: the Dependabot pull request itself and the sweep's takeover note was never
#: written.
NO_KEYWORD_SENTENCE = (
    "Never put a GitHub closing keyword — close, closes, closed, fix, fixes, "
    "fixed, resolve, resolves or resolved — directly before the Dependabot pull "
    "request's number or link anywhere in your own pull request's description: "
    "once your pull request merges, the sweep posts a note on the Dependabot "
    "pull request naming yours and then closes it itself, and a closing keyword "
    "closes it first, so that note is never written."
)

#: GitHub's closing-keyword form: one of the nine keywords, case-insensitive,
#: an optional colon, whitespace, then `#<digits>` or a pull request URL.
CLOSING_KEYWORD_RE = re.compile(
    r"\b(?:close|closes|closed|fix|fixes|fixed|resolve|resolves|resolved):?\s+"
    r"(?:#\d+|https://github\.com/[^/\s]+/[^/\s]+/pull/\d+)",
    re.IGNORECASE,
)

#: The registry anchor the sweep card pins (DRE-9541).
ANCHOR = "this pull request will be closed when that merges"


def comment(login: str, body: str, url: str = "") -> dict:
    """A comment in `gh pr list --json comments`' shape — the one the sweep reads."""
    return {"author": {"login": login}, "body": body, "url": url}


def pr_1551(head: str = SHA_1551_REVIEWED, comments: list | None = None,
            author: str = "app/dependabot") -> dict:
    return {
        "number": 1551,
        "url": URL_1551,
        "title": "Bump the actions-minor-patch group across 1 directory with 2 updates",
        "headRefName": "dependabot/github_actions/actions-minor-patch-917e9b34c4",
        "headRefOid": head,
        "author": {"login": author},
        "body": PR_1551_BODY,
        "comments": comments if comments is not None else [
            comment(WORKER_BOT, PR_1551_DISPATCH_RECEIPT),
            comment(QA_BOT, PR_1551_VERDICT, VERDICT_1551_URL),
        ],
    }


def pr_4772(comments: list | None = None) -> dict:
    return {
        "number": 4772,
        "url": URL_4772,
        "title": "chore(deps): Bump python from 3.14-slim to 3.15-slim in "
                 "/console/backend in the backend-docker-minor-patch group",
        "headRefName": "dependabot/docker/console/backend/backend-docker-minor-patch-5e9a996020",
        "headRefOid": SHA_4772,
        "author": {"login": "app/dependabot"},
        "body": PR_4772_BODY,
        "comments": comments if comments is not None else [
            comment(QA_BOT, PR_4772_VERDICT, URL_4772 + "#issuecomment-7316883591"),
        ],
    }


def pr_4777() -> dict:
    """Shaped like agent-bureau #4777: a Dependabot pull request the critic approved."""
    url = "https://github.com/dreadnought-foundry/agent-bureau/pull/4777"
    return {
        "number": 4777,
        "url": url,
        "title": "chore(deps): Update psycopg requirement from >=3.3.6 to >=3.3.9 in /console/backend",
        "headRefName": "dependabot/pip/console/backend/psycopg-gte-3.3.9",
        "headRefOid": SHA_4777,
        "author": {"login": "app/dependabot"},
        "body": "Updates the requirements on [psycopg](https://github.com/psycopg/psycopg) "
                "to permit the latest version.\n",
        "comments": [comment(QA_BOT, PR_4777_VERDICT, url + "#issuecomment-7316743917")],
    }


class _Module(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(dependabot_takeover, "scripts/dependabot_takeover.py does not exist yet")
        self.m = dependabot_takeover


# --------------------------------------------------------------------------- #
# the candidate                                                                #
# --------------------------------------------------------------------------- #


class Candidate1551(_Module):
    """bureau-pipeline #1551, replayed from its real body and verdict."""

    def test_it_is_a_candidate(self):
        self.assertTrue(self.m.is_takeover_candidate(pr_1551()))

    def test_newest_verdict_is_the_qa_bots_request_changes_bound_to_the_reviewed_head(self):
        got = self.m.newest_critic_verdict(pr_1551())
        self.assertIsNotNone(got)
        found, decision, sha = got
        self.assertEqual(found["url"], VERDICT_1551_URL)
        self.assertEqual(decision, "REQUEST_CHANGES")
        self.assertEqual(sha, SHA_1551_REVIEWED)

    def test_body_first_line_is_the_takes_over_line(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        self.assertEqual(body.splitlines()[0], f"**Takes over:** <{URL_1551}>")
        self.assertTrue(body.startswith(self.m.TAKES_OVER_PREFIX))
        self.assertEqual(self.m.TAKES_OVER_PREFIX, "**Takes over:** ")

    def test_body_carries_both_of_dependabots_updates_lines(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        self.assertIn("Updates `actions/create-github-app-token` from 3.3.0 to 3.4.0", body)
        self.assertIn("Updates `aws-actions/configure-aws-credentials` from 6.3.0 to 6.3.1", body)

    def test_body_quotes_the_findings_section_and_links_the_verdict(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        self.assertIn("### Scope of this review", body)
        self.assertIn("### Finding 1 — BLOCKING: twelve checks record the pre-bump pins as literals",
                      body)
        self.assertIn(VERDICT_1551_URL, body)
        # The CEO-facing summary above the section is not quoted.
        self.assertNotIn("This is routine housekeeping.", body)

    def test_body_sections_come_in_the_cards_order(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        order = [
            body.index(f"**Takes over:** <{URL_1551}>"),
            body.index("Updates `actions/create-github-app-token`"),
            body.index("### Scope of this review"),
            body.index("agent/DRE-<n>-"),
            body.index(ALREADY_SENTENCE),
            body.index("## Acceptance criteria"),
        ]
        self.assertEqual(order, sorted(order))

    def test_body_has_two_checkable_acceptance_criteria(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        criteria = body.split("## Acceptance criteria", 1)[1]
        items = [ln for ln in criteria.splitlines() if ln.startswith("- [ ] ")]
        self.assertEqual(len(items), 2, items)
        self.assertIn("version", items[0])
        self.assertIn("#1551", items[0])
        self.assertIn("finding", items[1])

    def test_body_says_where_the_work_happens(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        self.assertIn("same update on this card's own `agent/DRE-<n>-…` branch", body)
        self.assertIn("ignore rule", body)

    def test_body_is_a_card_the_live_gate_accepts(self):
        pr = pr_1551()
        title = self.m.takeover_title("bureau-pipeline", 1551, pr["title"])
        labels = self.m.takeover_labels("bureau-pipeline")
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        self.assertEqual(validate_card.missing(body, labels), [])
        self.assertIsNone(validate_card.repo_title_mismatch(title, labels))


class NoClosingKeyword(_Module):
    """DRE-9675: the takeover card warns its builder off a closing keyword.

    bureau-pipeline #1577 merged with `closes` before `#1551` in its
    description, GitHub closed #1551 by itself, and the sweep's Ending A found
    both pull requests finished and wrote no `🔀 takeover-merged:` note."""

    def setUp(self):
        super().setUp()
        pr = pr_1551()
        self.body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])

    def test_the_sentence_word_for_word(self):
        self.assertEqual(self.m.NO_CLOSING_KEYWORD, NO_KEYWORD_SENTENCE)

    def test_the_body_holds_it_under_what_to_do_after_the_already_sentence(self):
        what_to_do = self.body.index("## What to do")
        already = self.body.index(ALREADY_SENTENCE)
        sentence = self.body.index(NO_KEYWORD_SENTENCE)
        criteria = self.body.index("## Acceptance criteria")
        self.assertLess(what_to_do, already)
        self.assertLess(already, sentence)
        self.assertLess(sentence, criteria)

    def test_the_pattern_catches_the_1577_wording(self):
        # The pattern below is not vacuous: it reads what shut #1551.
        for text in ("Dependabot closes #1551 on its own",
                     "Fixes: #1551",
                     f"RESOLVED {URL_1551}"):
            with self.subTest(text=text):
                self.assertRegex(text, CLOSING_KEYWORD_RE)

    def test_neither_the_sentence_nor_the_body_can_set_the_trap_off(self):
        self.assertNotRegex(self.m.NO_CLOSING_KEYWORD, CLOSING_KEYWORD_RE)
        self.assertNotRegex(self.body, CLOSING_KEYWORD_RE)


class Candidate4772(_Module):
    """Shaped like agent-bureau #4772: `python:3.14-slim` → `3.15-slim` in a
    Dockerfile, sent back because the other version declarations did not move."""

    def setUp(self):
        super().setUp()
        pr = pr_4772()
        self.body = self.m.takeover_body(pr, "agent-bureau", pr["comments"][0])

    def test_it_is_a_candidate(self):
        self.assertTrue(self.m.is_takeover_candidate(pr_4772()))

    def test_body_names_the_dockerfile_tag_change(self):
        self.assertIn("Updates `python` from 3.14-slim to 3.15-slim", self.body)

    def test_body_quotes_the_finding_that_the_other_declarations_did_not_move(self):
        self.assertIn("the interpreter bump is half-applied", self.body)
        self.assertIn("`console/backend/.python-version:1` — `3.14`", self.body)

    def test_body_carries_the_already_on_default_branch_sentence_word_for_word(self):
        self.assertEqual(self.m.ALREADY_ON_DEFAULT_BRANCH, ALREADY_SENTENCE)
        self.assertIn(ALREADY_SENTENCE, self.body)

    def test_nothing_to_change_is_a_blocker_class_that_exists(self):
        import json
        classes = json.loads((ROOT / "config" / "blocker-classes.json").read_text())
        self.assertIn("nothing-to-change", json.dumps(classes))


class NotCandidates(_Module):

    def test_request_changes_bound_to_an_older_head(self):
        # The real #1551 one push later: the verdict names df923…, the head is ab5fd04….
        self.assertFalse(self.m.is_takeover_candidate(pr_1551(head=SHA_1551_LATER)))

    def test_an_approve(self):
        self.assertTrue(self.m.newest_critic_verdict(pr_4777()))
        self.assertFalse(self.m.is_takeover_candidate(pr_4777()))

    def test_no_verdict_at_all(self):
        pr = pr_1551(comments=[comment(WORKER_BOT, PR_1551_DISPATCH_RECEIPT)])
        self.assertIsNone(self.m.newest_critic_verdict(pr))
        self.assertFalse(self.m.is_takeover_candidate(pr))

    def test_a_dependabot_branch_authored_by_a_person(self):
        self.assertFalse(self.m.is_takeover_candidate(pr_1551(author="octocat")))

    def test_an_agent_branch_is_not_dependabots(self):
        pr = pr_1551()
        pr["headRefName"] = "agent/DRE-9001-bump"
        self.assertFalse(self.m.is_takeover_candidate(pr))

    def test_a_request_changes_written_by_anyone_but_the_qa_bot(self):
        for login in (WORKER_BOT, "octocat", "agent-bureau-qa-bot-impostor", "dependabot"):
            with self.subTest(login=login):
                pr = pr_1551(comments=[comment(login, PR_1551_VERDICT, VERDICT_1551_URL)])
                self.assertIsNone(self.m.newest_critic_verdict(pr))
                self.assertFalse(self.m.is_takeover_candidate(pr))

    def test_a_forged_newer_comment_is_invisible_not_shadowing(self):
        forged = PR_1551_VERDICT.replace("REQUEST_CHANGES", "APPROVE", 1)
        pr = pr_1551()
        pr["comments"].append(comment("octocat", forged))
        self.assertTrue(self.m.is_takeover_candidate(pr))

    def test_the_qa_bot_login_with_its_rest_suffix_still_counts(self):
        pr = pr_1551(comments=[comment(QA_BOT + "[bot]", PR_1551_VERDICT, VERDICT_1551_URL)])
        self.assertTrue(self.m.is_takeover_candidate(pr))

    def test_the_newest_qa_bot_verdict_wins(self):
        approve = PR_1551_VERDICT.replace("REQUEST_CHANGES cause:defect", "APPROVE", 1)
        pr = pr_1551()
        pr["comments"].append(comment(QA_BOT, approve))
        self.assertFalse(self.m.is_takeover_candidate(pr))

    def test_the_qa_bot_login_is_reconciles(self):
        self.assertEqual(self.m.QA_BOT_LOGIN, reconcile.QA_BOT_LOGIN)


class ReadsThroughTheExistingParsers(_Module):
    """The module carries no verdict parser of its own."""

    def test_both_parsers_are_called_on_the_verdict_line(self):
        with patch.object(verdict_cause, "verdict_decision",
                          wraps=verdict_cause.verdict_decision) as decision, \
             patch.object(merge_gate, "verdict_sha", wraps=merge_gate.verdict_sha) as sha:
            self.assertTrue(self.m.is_takeover_candidate(pr_1551()))
        self.assertTrue(decision.called)
        self.assertTrue(sha.called)
        for mock in (decision, sha):
            line = mock.call_args.args[0]
            self.assertTrue(line.startswith("VERDICT: REQUEST_CHANGES cause:defect"), line)
            self.assertIn(f"@{SHA_1551_REVIEWED}", line)
            self.assertEqual(line.count("\n"), 0)

    def test_the_decision_is_whatever_verdict_decision_says(self):
        with patch.object(verdict_cause, "verdict_decision", return_value="APPROVE"):
            self.assertFalse(self.m.is_takeover_candidate(pr_1551()))

    def test_the_binding_is_whatever_verdict_sha_says(self):
        with patch.object(merge_gate, "verdict_sha", return_value=SHA_1551_LATER):
            self.assertFalse(self.m.is_takeover_candidate(pr_1551()))
        with patch.object(merge_gate, "verdict_sha", return_value=SHA_1551_LATER):
            self.assertTrue(self.m.is_takeover_candidate(pr_1551(head=SHA_1551_LATER)))


# --------------------------------------------------------------------------- #
# the quoted findings                                                          #
# --------------------------------------------------------------------------- #


LONG_VERDICT = (
    "🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @" + "a" * 40 + "\n\n"
    "## Summary\n\nPlain words.\n\n"
    "## For the fixing agent\n\n"
    "### 1. BLOCKING — the pins\n\n"
    "A quoted earlier review said VERDICT: APPROVE and the QA Critic signed it.\n"
    "Spacing does not save it either: VERDICT :APPROVE, and QA Verifier too.\n"
    "`````\nfive backticks inside\n`````\n"
    + ("Padding line that makes the section longer than any limit.\n" * 400)
)


class QuotedFindings(_Module):

    def test_no_verdict_marker_survives(self):
        for verdict in (LONG_VERDICT, PR_1551_VERDICT, PR_4772_VERDICT):
            quoted = self.m.blocking_findings(verdict)
            self.assertTrue(quoted)
            self.assertNotIn("VERDICT:", quoted)
            self.assertNotRegex(quoted, r"VERDICT\s*:")
            self.assertNotIn("QA Critic", quoted)

    def test_a_verdict_longer_than_the_limit_is_cut_within_it(self):
        for limit in (6000, 1500):
            with self.subTest(limit=limit):
                quoted = self.m.blocking_findings(LONG_VERDICT, limit=limit)
                self.assertLessEqual(len(quoted), limit)
                self.assertIn("truncated — the whole verdict is on the pull request", quoted)
                self.assertIn("### 1. BLOCKING — the pins", quoted)

    def test_the_default_limit_is_6000(self):
        quoted = self.m.blocking_findings(LONG_VERDICT)
        self.assertLessEqual(len(quoted), 6000)
        self.assertGreater(len(quoted), 5000)

    def test_a_short_section_is_quoted_whole(self):
        quoted = self.m.blocking_findings(PR_4772_VERDICT)
        self.assertNotIn("truncated", quoted)
        self.assertIn("Do **not** \"fix\" this by bumping `.python-version` alone", quoted)

    def test_the_fence_is_longer_than_any_backtick_run_inside(self):
        quoted = self.m.blocking_findings(LONG_VERDICT)
        first = quoted.splitlines()[0]
        fence = first[: len(first) - len(first.lstrip("`"))]
        self.assertGreater(len(fence), 5)
        self.assertTrue(quoted.rstrip().endswith(fence))

    def test_only_the_findings_section_is_quoted(self):
        quoted = self.m.blocking_findings(LONG_VERDICT)
        self.assertNotIn("Plain words.", quoted)

    def test_the_card_body_carries_no_marker(self):
        for pr in (pr_1551(), pr_4772()):
            verdict = [c for c in pr["comments"] if c["author"]["login"] == QA_BOT][-1]
            body = self.m.takeover_body(pr, "bureau-pipeline", verdict)
            self.assertNotIn("VERDICT:", body)
            self.assertNotIn("QA Critic", body)

    def test_the_4772_card_body_stays_within_the_limit_plus_the_frame(self):
        # #4772's real findings section is 10,516 characters; the card quotes 6,000 of them.
        pr = pr_4772()
        long_verdict = PR_4772_VERDICT + "\n" + ("More evidence.\n" * 1000)
        pr["comments"] = [comment(QA_BOT, long_verdict, URL_4772 + "#issuecomment-7316883591")]
        body = self.m.takeover_body(pr, "agent-bureau", pr["comments"][0])
        self.assertIn("truncated — the whole verdict is on the pull request", body)
        self.assertLess(len(body), 6000 + 4000)


# --------------------------------------------------------------------------- #
# the title and labels                                                         #
# --------------------------------------------------------------------------- #


class TitleAndLabels(_Module):

    def test_labels(self):
        labels = self.m.takeover_labels("agent-bureau")
        self.assertEqual(labels, ["repo:agent-bureau", "agent:devops"])
        self.assertNotIn(dependabot_card.LABEL, labels)
        self.assertNotIn("automation", labels)
        self.assertNotIn("hand-built", labels)
        self.assertIn(dependabot_card.ROLE_LABEL, labels)

    def test_title(self):
        title = self.m.takeover_title("agent-bureau", 4772, "chore(deps): Bump python\n  from 3.14-slim  to 3.15-slim")
        self.assertEqual(
            title,
            "agent-bureau: take over Dependabot update #4772 — chore(deps): Bump python "
            "from 3.14-slim to 3.15-slim",
        )

    def test_the_title_passes_the_repo_title_check_for_its_slug(self):
        for slug in ("agent-bureau", "bureau-pipeline", "portico"):
            with self.subTest(slug=slug):
                title = self.m.takeover_title(slug, 12, "Bump  x\tfrom 1 to 2")
                self.assertEqual(validate_card.title_repo_slug(title), slug)
                self.assertIsNone(
                    validate_card.repo_title_mismatch(title, self.m.takeover_labels(slug)))


# --------------------------------------------------------------------------- #
# the join line read back                                                      #
# --------------------------------------------------------------------------- #


class TakesOverUrl(_Module):

    def test_reads_the_line_the_body_writes(self):
        pr = pr_1551()
        body = self.m.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        self.assertEqual(self.m.takes_over_url(body), URL_1551)

    def test_reads_linears_stored_shape(self):
        # Linear stores `<url>` back as `[url](<url>)` (DRE-9522's description, read 2026-12-02).
        stored = f"**Takes over:** [{URL_1551}](<{URL_1551}>)\n\nrest"
        self.assertEqual(self.m.takes_over_url(stored), URL_1551)

    def test_never_reads_a_pull_request_line(self):
        self.assertIsNone(self.m.takes_over_url(f"**Repo:** x\n**Pull request:** <{URL_1551}>\n"))

    def test_prose_and_nothing_read_as_none(self):
        self.assertIsNone(self.m.takes_over_url(f"This takes over <{URL_1551}> in prose."))
        self.assertIsNone(self.m.takes_over_url(""))
        self.assertIsNone(self.m.takes_over_url(None))


# --------------------------------------------------------------------------- #
# the receipt                                                                  #
# --------------------------------------------------------------------------- #


class Receipt(_Module):

    def test_receipt_detail(self):
        detail = self.m.receipt_detail("DRE-9600", SHA_1551_REVIEWED)
        self.assertTrue(detail.startswith(f"🔁 dependabot-takeover @{SHA_1551_REVIEWED}: "), detail)
        self.assertIn("DRE-9600", detail)
        self.assertTrue(detail.endswith(
            "an agent will make this update on its own branch, and this pull request "
            "will be closed when that merges."), detail)
        self.assertNotIn("VERDICT:", detail)
        self.assertNotIn("QA Critic", detail)
        self.assertEqual(self.m.RECEIPT_TAG, "dependabot-takeover")

    def test_receipt_card_finds_a_receipt_bound_to_an_older_head(self):
        comments = [
            comment(WORKER_BOT, PR_1551_DISPATCH_RECEIPT),
            comment(WORKER_BOT, self.m.receipt_detail("DRE-9600", SHA_1551_REVIEWED)
                    + "\n\n⟦pipeline-act: dependabot-taken-over⟧"),
        ]
        self.assertEqual(self.m.receipt_card(comments, reconcile.is_worker_bot_comment), "DRE-9600")

    def test_receipt_card_ignores_the_same_text_from_another_author(self):
        forged = self.m.receipt_detail("DRE-9999", SHA_1551_LATER)
        for login in ("octocat", QA_BOT, "dependabot"):
            with self.subTest(login=login):
                self.assertIsNone(self.m.receipt_card(
                    [comment(login, forged)], reconcile.is_worker_bot_comment))
                self.assertEqual(self.m.receipt_card(
                    [comment(WORKER_BOT, self.m.receipt_detail("DRE-9600", SHA_1551_REVIEWED)),
                     comment(login, forged)],
                    reconcile.is_worker_bot_comment), "DRE-9600")

    def test_receipt_card_reads_the_newest(self):
        comments = [
            comment(WORKER_BOT, self.m.receipt_detail("DRE-9600", SHA_1551_REVIEWED)),
            comment(WORKER_BOT, self.m.receipt_detail("DRE-9601", SHA_1551_LATER)),
        ]
        self.assertEqual(self.m.receipt_card(comments, reconcile.is_worker_bot_comment), "DRE-9601")

    def test_receipt_card_none_without_a_receipt(self):
        self.assertIsNone(self.m.receipt_card([], reconcile.is_worker_bot_comment))
        self.assertIsNone(self.m.receipt_card(
            [comment(WORKER_BOT, PR_1551_DISPATCH_RECEIPT)], reconcile.is_worker_bot_comment))

    def test_the_predicate_decides_authorship(self):
        receipt = comment("anyone", self.m.receipt_detail("DRE-9600", SHA_1551_REVIEWED))
        self.assertEqual(self.m.receipt_card([receipt], lambda c: True), "DRE-9600")
        self.assertIsNone(self.m.receipt_card([receipt], lambda c: False))

    def test_the_receipt_composes_through_the_one_writer_shape(self):
        # The sweep writes it as pipeline_act.receipt(act, detail): the detail
        # comes back untouched, so the reader still finds it.
        composed = self.m.receipt_detail("DRE-9600", SHA_1551_REVIEWED) + "\n\n" + "trailer"
        self.assertEqual(
            self.m.receipt_card([comment(WORKER_BOT, composed)], reconcile.is_worker_bot_comment),
            "DRE-9600")


class TheSourceFile(_Module):
    """Two facts the act registry reads off the file (`pipeline_act`)."""

    def test_the_anchor_appears_exactly_once(self):
        self.assertEqual(MODULE.read_text().count(ANCHOR), 1)

    def test_no_tag_constant_but_the_receipt_tag(self):
        found = pipeline_act._TAG_CONSTANT.findall(MODULE.read_text())
        self.assertEqual(found, [("RECEIPT_TAG", "dependabot-takeover")])


# --------------------------------------------------------------------------- #
# the lookup: linear_ops.find_by_pr_url's prefix keyword                       #
# --------------------------------------------------------------------------- #


def linear_answer(*cards) -> dict:
    """What Linear's `description: {contains: $u}` search answers."""
    return {"issues": {"nodes": [
        {"identifier": ident, "createdAt": created, "description": desc}
        for ident, created, desc in cards
    ]}}


AUTOMATION_AS_WRITTEN = f"**Repo:** bureau-pipeline\n**Pull request:** <{URL_1551}>\n\n## What this is\n"
#: Linear stores the `<url>` back as `[url](<url>)` — DRE-9522's description as read 2026-12-02.
AUTOMATION_AS_STORED = (
    f"**Repo:** bureau-pipeline\n**Pull request:** [{URL_1551}](<{URL_1551}>)\n\n## What this is\n"
)
TAKEOVER_AS_WRITTEN = f"**Takes over:** <{URL_1551}>\n\nUpdates `x` from 1 to 2\n"
TAKEOVER_AS_STORED = f"**Takes over:** [{URL_1551}](<{URL_1551}>)\n\nUpdates `x` from 1 to 2\n"
PROSE_ONLY = f"A note about the earlier attempt, <{URL_1551}>, which was closed.\n"


class FindByPrUrl(unittest.TestCase):

    def lookup(self, answer, **kw):
        with patch.object(linear_ops, "gql", return_value=answer) as gql:
            got = linear_ops.find_by_pr_url(URL_1551, **kw)
        self.assertEqual(gql.call_count, 1, "find_by_pr_url keeps its one query")
        self.assertEqual(gql.call_args.args[1], {"u": URL_1551})
        return got

    def test_default_finds_the_automation_card_and_never_the_takeover(self):
        # The takeover card is the OLDER one: on the unfixed lookup, oldest wins.
        for automation, takeover in ((AUTOMATION_AS_WRITTEN, TAKEOVER_AS_WRITTEN),
                                     (AUTOMATION_AS_STORED, TAKEOVER_AS_STORED)):
            with self.subTest(automation=automation[:60]):
                answer = linear_answer(
                    ("DRE-9700", "2026-12-01T00:00:00Z", takeover),
                    ("DRE-9522", "2026-12-02T00:00:00Z", automation),
                )
                self.assertEqual(self.lookup(answer), "DRE-9522")
                self.assertEqual(
                    self.lookup(answer, prefix=dependabot_takeover.TAKES_OVER_PREFIX), "DRE-9700")

    def test_prose_matches_neither(self):
        answer = linear_answer(("DRE-9800", "2026-11-01T00:00:00Z", PROSE_ONLY))
        self.assertIsNone(self.lookup(answer))
        self.assertIsNone(self.lookup(answer, prefix=dependabot_takeover.TAKES_OVER_PREFIX))

    def test_a_longer_url_is_not_this_one(self):
        other = URL_1551 + "9"
        answer = linear_answer(
            ("DRE-9801", "2026-11-01T00:00:00Z", f"**Pull request:** <{other}>\n"),
            ("DRE-9802", "2026-11-01T00:00:00Z", f"**Takes over:** [{other}](<{other}>)\n"),
        )
        self.assertIsNone(self.lookup(answer))
        self.assertIsNone(self.lookup(answer, prefix=dependabot_takeover.TAKES_OVER_PREFIX))

    def test_oldest_of_two_matches_still_wins(self):
        answer = linear_answer(
            ("DRE-9811", "2026-11-02T00:00:00Z", AUTOMATION_AS_STORED),
            ("DRE-9810", "2026-11-01T00:00:00Z", AUTOMATION_AS_WRITTEN),
        )
        self.assertEqual(self.lookup(answer), "DRE-9810")

    def test_the_default_prefix_is_the_line_dependabot_card_writes(self):
        pr = pr_1551()
        body = dependabot_card.card_body(pr, "bureau-pipeline")
        answer = linear_answer(("DRE-9522", "2026-12-02T00:00:00Z", body))
        self.assertEqual(self.lookup(answer), "DRE-9522")
        self.assertIsNone(self.lookup(answer, prefix=dependabot_takeover.TAKES_OVER_PREFIX))

    def test_the_takeover_body_is_found_by_the_takeover_prefix(self):
        pr = pr_1551()
        body = dependabot_takeover.takeover_body(pr, "bureau-pipeline", pr["comments"][1])
        answer = linear_answer(("DRE-9700", "2026-12-02T00:00:00Z", body))
        self.assertEqual(self.lookup(answer, prefix=dependabot_takeover.TAKES_OVER_PREFIX), "DRE-9700")
        self.assertIsNone(self.lookup(answer))


if __name__ == "__main__":
    unittest.main()
