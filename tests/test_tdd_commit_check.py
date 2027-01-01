"""RED-first tests for the TDD commit-discipline check (DRE-2022).

Origin: bureau-pipeline's own PRs are hand-built (not dispatched), so TDD was
enforced only by convention in builder prompts plus the critic's judgment.
The rail's discipline — fail tests → implementation → checks → PR → critic →
merge — needs a mechanical enforcer here too.

The fix is a cheap, deterministic script (no LLM call) run as a job in the
Pipeline Tests workflow: on the PR's ordered commit list, at least one commit
touching files under `tests/` must appear BEFORE the first commit that changes
non-test code. Docs-only and ops-only PRs are exempt, classified by changed
paths. The failure message says exactly what's missing in plain language.

These tests must FAIL before scripts/check_tdd_commits.py exists / before
tests.yml gains the job, and PASS after.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
SCRIPT = ROOT / "scripts" / "check_tdd_commits.py"

sys.path.insert(0, str(ROOT / "scripts"))

import check_tdd_commits  # noqa: E402


def commit(paths, subject="a commit"):
    """A commit record the way the checker consumes them (oldest-first list)."""
    return {"sha": "f" * 40, "subject": subject, "paths": list(paths)}


class ClassifyPathTest(unittest.TestCase):
    """Path → category. The categories drive both the ordering rule (test vs
    code) and the exemption (docs-only / ops-only PRs)."""

    def test_tests_tree_is_test(self):
        self.assertEqual(check_tdd_commits.classify_path("tests/test_x.py"), "test")

    def test_scripts_tree_is_code(self):
        self.assertEqual(check_tdd_commits.classify_path("scripts/reconcile.py"), "code")

    def test_docs_tree_is_docs(self):
        self.assertEqual(check_tdd_commits.classify_path("docs/self-hosting.md"), "docs")

    def test_any_markdown_is_docs(self):
        # README, standards/, briefs/ — prose lives in .md wherever it sits.
        self.assertEqual(check_tdd_commits.classify_path("README.md"), "docs")
        self.assertEqual(check_tdd_commits.classify_path("standards/comms.md"), "docs")
        self.assertEqual(check_tdd_commits.classify_path("briefs/engineer.md"), "docs")

    def test_github_tree_is_ops(self):
        self.assertEqual(
            check_tdd_commits.classify_path(".github/workflows/tests.yml"), "ops"
        )

    def test_config_tree_is_ops(self):
        self.assertEqual(check_tdd_commits.classify_path("config/repos.yml"), "ops")

    def test_agents_registry_is_ops(self):
        self.assertEqual(check_tdd_commits.classify_path("agents.yaml"), "ops")

    # --- the catalog snapshot is data (DRE-3879) ------------------------
    #
    # `models.json` is the frozen Anthropic catalog snapshot the console
    # reads — data derived from the vendor's model list rather than code
    # anybody authored. It classified as `code` (it is neither a docs path nor
    # an ops one), so a regeneration could not satisfy a check whose finding is the ORDER of commits that
    # already exist: there is no RED test to write for a vendor's model list,
    # and DRE-2694 means no added commit clears it.
    #
    # The CEO decided it on 2026-09-16 (signed console answer): count
    # `models.json` as data, beside `config/` and `agents.yaml` — and NOTHING
    # ELSE is exempted. The tests below hold both halves of that sentence.

    def test_the_catalog_snapshot_is_ops(self):
        self.assertEqual(check_tdd_commits.classify_path("models.json"), "ops")

    def test_the_snapshot_exemption_is_that_one_path_and_no_other(self):
        # Exact-path membership, never a prefix, a suffix or a directory: a
        # `models.json` somewhere else in the tree is somebody's source file.
        for path in ("console/models.json", "scripts/models.json",
                     "models.json.bak", "my-models.json", "models.yaml"):
            with self.subTest(path=path):
                self.assertNotEqual(
                    check_tdd_commits.classify_path(path), "ops",
                    f"{path} gained an exemption nobody decided on",
                )

    def test_no_other_data_file_joined_the_list(self):
        # The whole ops list, pinned. A later edit that quietly adds a second
        # root-level data file is a new TDD exemption, and that is a decision
        # rather than a tidy-up.
        self.assertEqual(set(check_tdd_commits._OPS_FILES), {"agents.yaml",
                                                             "models.json"})
        self.assertEqual(tuple(check_tdd_commits._OPS_PREFIXES),
                         (".github/", "config/"))

    def test_a_python_change_beside_the_snapshot_still_needs_its_test_first(self):
        """The boundary the CEO drew, as the check sees it: a pull request
        that refreshes `models.json` AND edits code still owes the RED test
        first. The exemption is about which files need one, never about
        whether the rule applies."""
        ok, reason = check_tdd_commits.check_commits([
            commit(["models.json"], "chore(models): refresh the snapshot"),
            commit(["scripts/model_catalog.py"], "feat: a real behaviour change"),
        ])
        self.assertFalse(ok, reason)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)
        # …and with the test commit first, the same pair passes.
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_model_catalog.py"], "RED"),
            commit(["models.json"], "chore(models): refresh the snapshot"),
            commit(["scripts/model_catalog.py"], "feat: a real behaviour change"),
        ])
        self.assertTrue(ok)

    def test_a_snapshot_only_pull_request_is_exempt(self):
        ok, reason = check_tdd_commits.check_commits([
            commit(["models.json"], "chore(models): refresh the catalog snapshot"),
        ])
        self.assertTrue(ok, reason)

    def test_the_bot_branches_get_no_identity_exemption(self):
        """The exemption the CEO chose is the PATH, not the branch. A `bot/`
        branch that is not standards-sync buys its pull request no
        standards-sync identity exemption — a `.py` change riding on it is
        still code."""
        for branch in ("bot/anything-else",):
            with self.subTest(branch=branch):
                self.assertFalse(check_tdd_commits.is_standards_sync_pr(
                    branch, "agent-bureau-bot", ["agent-bureau-bot"]))

    # --- nested test trees (DRE-2741) -----------------------------------
    #
    # DRE-2022 built this check for bureau-pipeline's OWN PRs, and this repo
    # keeps its tests in a top-level `tests/`. The check then went fleet-wide
    # and the classifier did not. Every consumer that nests its tests — which
    # is all of them — had no path that could ever classify as `test`, so a
    # genuinely test-first branch still read as code-then-code and failed a
    # check DRE-2694 makes unfixable-by-another-commit. Measured on
    # agent-bureau: 0 of its 4 test trees matched.

    def test_a_nested_tests_directory_is_test(self):
        # console/backend/tests/, cloud/relay/tests/ — the common shape.
        self.assertEqual(
            check_tdd_commits.classify_path("console/backend/tests/test_auth.py"),
            "test",
        )

    def test_a_singular_test_directory_is_test(self):
        # infra/test/ — jest's convention, and agent-bureau's for CDK.
        self.assertEqual(
            check_tdd_commits.classify_path("infra/test/rollback/test_rollback.py"),
            "test",
        )

    def test_a_dotted_test_suffix_is_test(self):
        # A TS/JS test need not live in a test directory at all.
        self.assertEqual(
            check_tdd_commits.classify_path("infra/lib/backend-stack.test.ts"), "test"
        )
        self.assertEqual(
            check_tdd_commits.classify_path("web/src/App.spec.tsx"), "test"
        )

    def test_a_test_prefixed_filename_is_test(self):
        # pytest's own discovery rule, wherever the file sits.
        self.assertEqual(
            check_tdd_commits.classify_path("scripts/test_reconcile.py"), "test"
        )

    def test_a_go_style_test_suffix_is_test(self):
        self.assertEqual(
            check_tdd_commits.classify_path("internal/relay/handler_test.go"), "test"
        )

    def test_source_living_beside_tests_is_still_code(self):
        # The limit of the widening, pinned deliberately. Only a directory
        # whose NAME says it holds tests, or a filename in a test convention,
        # counts — a helper that merely sits near them does not, or the
        # discipline could be dodged by moving implementation next to a suite.
        self.assertEqual(
            check_tdd_commits.classify_path("console/backend/services/tenant.py"),
            "code",
        )
        self.assertEqual(
            check_tdd_commits.classify_path("infra/rollback-console.sh"), "code"
        )
        self.assertEqual(
            check_tdd_commits.classify_path("scripts/latest_test_results.py"), "code"
        )

    def test_a_nested_test_commit_satisfies_the_ordering_rule(self):
        # The end-to-end point of the widening: the classification change must
        # actually clear the gate, not merely relabel a path.
        ok, _ = check_tdd_commits.check_commits(
            [
                commit(["infra/test/rollback/test_annotation_digest.py"], "red"),
                commit(["infra/rollback-console.sh"], "fix"),
            ]
        )
        self.assertTrue(ok)

    def test_unknown_paths_default_to_code(self):
        # Fail-closed: anything unrecognized counts as implementation, so a
        # new source tree can't silently dodge the discipline.
        self.assertEqual(check_tdd_commits.classify_path("relay/handler.py"), "code")

    def test_plugin_manifests_stay_code(self):
        # DRE-3885, and the whole reason that card is an author/branch
        # exemption rather than a path one: `plugins/**` carries the generated
        # standards-sync manifests AND real plugin source, so moving the folder
        # out of `code` would let implementation there skip the discipline
        # forever. The manifests are exempted by WHO wrote them and WHERE,
        # never by what they are called.
        for path in (
            "plugins/.claude-plugin/marketplace.json",
            "plugins/dreadnought-standards/.claude-plugin/plugin.json",
            "plugins/dreadnought-standards/skills/card-quality/hook.py",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    # --- static design records (DRE-3763) --------------------------------
    #
    # agent-bureau #2523 was one commit adding one file — the CEO-approved
    # Green Light page, `console/design/screens/web-green-light-after-2026-09-13.html`
    # — and it classified as `code`, so "no test commit precedes the
    # implementation" failed a check no added commit can clear (DRE-2694). The
    # only RED test you can write for a static page is a vacuous one, which the
    # engineering standard bans. A design record is documentation of a decision;
    # it is docs by the same reasoning as `docs/` and `*.md`.

    def test_a_design_screen_under_console_design_is_docs(self):
        # The exact path that stranded #2523.
        self.assertEqual(
            check_tdd_commits.classify_path(
                "console/design/screens/web-green-light-after-2026-09-13.html"
            ),
            "docs",
        )

    def test_every_static_design_record_extension_is_docs(self):
        for path in (
            "console/design/screens/web-one-river-header-2026-09-11.html",
            "console/design/DESIGN.md",
            "console/design/images/one-river-1280-light.png",
            "console/design/images/pulse.jpg",
            "console/design/images/pulse.jpeg",
            "console/design/brand/logomark.svg",
            "console/design/bureau-console.pen",
            "console/design/_ds_manifest.json",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "docs")

    def test_a_top_level_design_directory_is_docs_too(self):
        # Foundry (the design master), every repo built from Foundry's
        # templates/company/ (what every new repo is built from) and deltasolv
        # keep the same record at the repo root, not under console/.
        self.assertEqual(
            check_tdd_commits.classify_path("design/screens/web-dashboard.html"),
            "docs",
        )
        self.assertEqual(
            check_tdd_commits.classify_path("design/foundations/colors.html"),
            "docs",
        )

    def test_an_uppercase_image_extension_is_still_a_record(self):
        # A screenshot saved as `.PNG` is the same record as one saved `.png`.
        self.assertEqual(
            check_tdd_commits.classify_path("console/design/images/shot.PNG"),
            "docs",
        )

    def test_source_under_a_design_directory_is_still_code(self):
        # The limit of the exemption, pinned. CSS tokens feed the app build and
        # a `.ts`/`.tsx`/`.js`/`.py` file is source wherever it sits — the
        # extension allowlist, not the directory, is what makes a file a record.
        for path in (
            "console/design/tokens.css",
            "console/design/fonts.css",
            "console/design/logomark.js",
            "console/design/components/Badge.ts",
            "console/design/components/react/StatusBadge.tsx",
            "console/design/build_manifest.py",
            "design/tokens.css",
            "design/tailwind.preset.js",
            "design/components/react/StatusBadge.tsx",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    def test_unlisted_extensions_under_design_stay_code(self):
        # Fail-closed: only the listed record formats move out of `code`.
        for path in (
            "console/design/agent-field.glsl",
            "console/design/specs/web-sign-up.txt",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    def test_a_design_directory_nested_inside_source_is_not_a_record(self):
        # Matched by PREFIX, not by directory segment the way test trees are: a
        # `design/` folder inside an application's source is part of the app, and
        # its JSON can be imported by the build.
        for path in (
            "web/src/design/theme.json",
            "console/frontend/src/design/screen.html",
            "packages/ui/design/tokens.json",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    # --- records under architecture/ (DRE-5311) ---------------------------
    #
    # agent-bureau #2920 (DRE-5031, the release-brake proof record) changed two
    # `.md` files and four screenshots under `architecture/proofs/release-brake/`.
    # The screenshots classified as `code`, so the gate demanded a RED test for
    # an image — a failure no added commit can clear (DRE-2694). `architecture/`
    # is where the fleet keeps decisions, forensics and proof records; it gets
    # the design-record rule: matched by prefix, decided by extension.

    def test_a_proof_screenshot_under_architecture_is_docs(self):
        # The exact path that stranded #2920.
        self.assertEqual(
            check_tdd_commits.classify_path(
                "architecture/proofs/release-brake/1-before-releases-on.jpg"
            ),
            "docs",
        )

    def test_every_record_extension_under_architecture_is_docs(self):
        for path in (
            "architecture/proofs/release-brake/2-brake-pressed.png",
            "architecture/proofs/release-brake/3-held.JPG",
            "architecture/proofs/release-brake/4-resumed.jpeg",
            "architecture/diagrams/relay.svg",
            "architecture/forensics/timeline.html",
            "architecture/forensics/runs.json",
            "architecture/design/console.pen",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "docs")

    def test_source_under_architecture_is_still_code(self):
        # The limit of the exemption, pinned: the extension decides, so source
        # and stylesheets stay code wherever they sit.
        for path in (
            "architecture/tools/render.py",
            "architecture/x.ts",
            "architecture/proofs/style.css",
            "architecture/forensics/runs.csv",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    def test_an_architecture_directory_nested_inside_source_is_not_a_record(self):
        # Matched by PREFIX, like `design/`: an `architecture/` folder inside an
        # application's source is part of the app.
        for path in (
            "web/src/architecture/diagram.svg",
            "console/frontend/architecture/shot.png",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    # --- plain-text evidence under architecture/ (DRE-7330) ----------------
    #
    # agent-bureau #3652 (DRE-5830's proof record, the Sunday edition) failed on
    # a commit adding only `architecture/proofs/sunday-edition.md`, its `.html`
    # and `sunday-edition-2026-10-11.txt` — the first Sunday's actual email,
    # saved as evidence. `.txt` was not a record format, so the commit was
    # `[code,docs]` and the gate demanded a RED test for a saved email. #3675
    # (DRE-6123) failed the same way on a `.txt` report. A plain-text capture
    # under `architecture/` is evidence the way a screenshot is, so `.txt` and
    # `.log` are records there — and only there.

    def test_plain_text_evidence_under_architecture_is_docs(self):
        for path in (
            "architecture/proofs/x-capture.txt",
            "architecture/forensics/run.log",
            "architecture/proofs/X-CAPTURE.TXT",
            # The exact paths that stranded #3652 and #3675.
            "architecture/proofs/sunday-edition-2026-10-11.txt",
            "architecture/proofs/linear-parity-full-scope-report.txt",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "docs")

    def test_a_proof_record_with_its_text_capture_is_a_docs_commit(self):
        self.assertEqual(
            check_tdd_commits.commit_categories(commit(
                ["architecture/proofs/x.md", "architecture/proofs/x-capture.txt"],
                "docs: proof record and its capture",
            )),
            {"docs"},
        )

    def test_plain_text_under_the_design_folders_stays_code(self):
        # The design folders sit beside application builds; DRE-7330 moved
        # text under `architecture/` only.
        for path in (
            "design/notes.txt",
            "console/design/build.log",
            "console/design/specs/web-sign-up.txt",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    def test_plain_text_outside_architecture_stays_code(self):
        # The limits of DRE-7330, pinned: the prefix and the extension both
        # still decide, and a nested `architecture/` is part of the app.
        for path in (
            "scripts/notes.txt",
            "requirements.txt",
            "architecture/proofs/tool.py",
            "web/src/architecture/capture.txt",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    # --- learnings records under .mulch/ (DRE-9544) -----------------------
    #
    # agent-bureau #4764 (`make mulch-sync`, branch `bot/mulch-sync`) was one
    # commit appending two lines to `.mulch/expertise/architecture.jsonl`. The
    # path classified as `code`, and no RED test can precede a line of notes,
    # so every learnings sweep failed the gate. A `.jsonl` under a root
    # `.mulch/` is a record — matched by prefix, decided by extension.

    def test_a_learnings_record_under_mulch_is_docs(self):
        for path in (
            # The exact path that stranded #4764.
            ".mulch/expertise/architecture.jsonl",
            ".mulch/expertise/architecture.JSONL",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "docs")

    def test_a_learnings_commit_is_a_docs_commit(self):
        self.assertEqual(
            check_tdd_commits.commit_categories(commit(
                [".mulch/expertise/architecture.jsonl"],
                "chore(mulch): sweep recorded learnings into main",
            )),
            {"docs"},
        )

    def test_everything_else_under_or_beside_mulch_stays_code(self):
        # The limits of DRE-9544, pinned: the prefix is the ROOT `.mulch/`,
        # and only `.jsonl` moves — the tool's own config and any other
        # format there stay code, and so does `.jsonl` anywhere else.
        for path in (
            "console/.mulch/expertise/x.jsonl",
            "scripts/data/records.jsonl",
            ".mulch/mulch.config.yaml",
            ".mulch/hooks/sync.py",
            ".mulch/expertise/x.json",
        ):
            with self.subTest(path=path):
                self.assertEqual(check_tdd_commits.classify_path(path), "code")

    def test_the_mulch_readme_is_still_docs(self):
        self.assertEqual(
            check_tdd_commits.classify_path(".mulch/README.md"), "docs"
        )

    def test_the_existing_docs_rules_are_unchanged(self):
        self.assertEqual(check_tdd_commits.classify_path("docs/runbook.html"), "docs")
        self.assertEqual(check_tdd_commits.classify_path("docs/self-hosting.md"), "docs")
        self.assertEqual(check_tdd_commits.classify_path("console/backend/NOTES.md"), "docs")
        # A non-.md file outside docs/ and outside a design record is still code.
        self.assertEqual(check_tdd_commits.classify_path("console/index.html"), "code")
        self.assertEqual(check_tdd_commits.classify_path("brand/logo.svg"), "code")


class CheckCommitsTest(unittest.TestCase):
    """The ordering rule on an oldest-first commit list."""

    # --- the acceptance cases, verbatim from the card -------------------

    def test_red_test_then_fix_passes(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_widget.py"], "test(DRE-1): RED"),
            commit(["scripts/widget.py"], "fix(DRE-1): make it pass"),
        ])
        self.assertTrue(ok)

    def test_implementation_first_fails_with_plain_language_message(self):
        ok, reason = check_tdd_commits.check_commits([
            commit(["scripts/widget.py"], "fix(DRE-1): implementation"),
            commit(["tests/test_widget.py"], "test(DRE-1): after the fact"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_docs_only_pr_passes_without_a_test_commit(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["docs/self-hosting.md", "README.md"], "docs: notes"),
        ])
        self.assertTrue(ok)

    # --- exemption boundaries --------------------------------------------

    def test_ops_only_pr_passes_without_a_test_commit(self):
        ok, _ = check_tdd_commits.check_commits([
            commit([".github/workflows/reconcile.yml"], "ops: tweak schedule"),
        ])
        self.assertTrue(ok)

    def test_mixed_docs_and_ops_pr_is_still_exempt(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["docs/adr.md", ".github/workflows/medic.yml"], "chore"),
        ])
        self.assertTrue(ok)

    def test_tests_only_pr_passes(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_more_coverage.py"], "test: backfill"),
        ])
        self.assertTrue(ok)

    def test_empty_commit_list_passes(self):
        ok, _ = check_tdd_commits.check_commits([])
        self.assertTrue(ok)

    def test_docs_beside_code_does_not_exempt(self):
        # A README edit riding along with implementation is NOT a docs-only
        # PR — the code still needs a preceding test commit.
        ok, reason = check_tdd_commits.check_commits([
            commit(["README.md", "scripts/widget.py"], "feat: with docs"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    # --- design records (DRE-3763) ----------------------------------------

    def test_a_design_record_only_branch_passes_without_a_test_commit(self):
        # agent-bureau #2523's shape: one commit, one static design page.
        ok, _ = check_tdd_commits.check_commits([
            commit(
                ["console/design/screens/web-green-light-after-2026-09-13.html"],
                "docs(DRE-3762): the CEO-approved Green Light design page",
            ),
        ])
        self.assertTrue(ok)

    def test_a_design_record_with_its_screenshots_and_manifest_passes(self):
        ok, _ = check_tdd_commits.check_commits([
            commit([
                "console/design/screens/web-x-2026-09-13.html",
                "console/design/images/web-x-1280-light.png",
                "console/design/_ds_manifest.json",
            ], "docs: design record"),
        ])
        self.assertTrue(ok)

    def test_a_design_record_beside_code_does_not_exempt(self):
        # A mixed commit is still code — the page rides along with a real
        # change that needs its RED test first.
        ok, reason = check_tdd_commits.check_commits([
            commit([
                "console/design/screens/web-x-2026-09-13.html",
                "console/frontend/src/views/GreenLight.tsx",
            ], "feat: page and build together"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_a_token_stylesheet_under_design_still_needs_a_test(self):
        # tokens.css feeds the app build; it is code, and a branch that changes
        # only it still needs a preceding test commit.
        ok, reason = check_tdd_commits.check_commits([
            commit(["console/design/tokens.css"], "style: new accent"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    # --- records under architecture/ (DRE-5311) ---------------------------

    def test_a_proof_record_with_its_screenshots_passes(self):
        # agent-bureau #2920's shape, commit for commit.
        ok, reason = check_tdd_commits.check_commits([
            commit([
                "architecture/proofs/README.md",
                "architecture/proofs/release-brake-from-the-console.md",
            ], "docs(DRE-5031): the release-brake proof record"),
            *(
                commit(
                    [f"architecture/proofs/release-brake/{name}.jpg"],
                    f"docs(DRE-5031): screenshot {name}",
                )
                for name in ("1-before-releases-on", "2-brake-pressed",
                             "3-held", "4-resumed")
            ),
            commit([
                "architecture/proofs/README.md",
                "architecture/proofs/release-brake-from-the-console.md",
            ], "docs(DRE-5031): link the screenshots"),
        ])
        self.assertTrue(ok)
        self.assertEqual(
            reason, "exempt: no non-test code changed (docs/ops/tests only)"
        )

    def test_a_proof_record_with_its_saved_email_passes(self):
        # agent-bureau #3652's commit 9ea9082 (DRE-7330), path for path.
        ok, reason = check_tdd_commits.check_commits([
            commit([
                "architecture/proofs/sunday-edition.md",
                "architecture/proofs/sunday-edition-2026-10-11.html",
                "architecture/proofs/sunday-edition-2026-10-11.txt",
            ], "docs(DRE-5830): the Sunday edition proof record"),
        ])
        self.assertTrue(ok, reason)

    def test_source_under_architecture_still_needs_a_test(self):
        ok, reason = check_tdd_commits.check_commits([
            commit(["architecture/tools/render.py"], "feat: render diagrams"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    # --- learnings records under .mulch/ (DRE-9544) -----------------------

    def test_the_learnings_sweep_passes(self):
        # agent-bureau #4764 replayed: head `bot/mulch-sync`, base `main`, one
        # commit, one path (two lines added, none removed). The sha and path
        # are recorded; the subject is CHOSEN, not recorded — it is the pull
        # request's title, `chore(mulch): sweep recorded learnings into main`.
        commits = [{
            "sha": "4edbb012970f02ec12893b61b758d921175b3fa4",
            "subject": "chore(mulch): sweep recorded learnings into main",
            "paths": [".mulch/expertise/architecture.jsonl"],
        }]
        ok, reason = check_tdd_commits.check_commits(commits)
        self.assertTrue(ok, reason)
        self.assertEqual(
            reason, "exempt: no non-test code changed (docs/ops/tests only)"
        )
        ok, reason = check_tdd_commits.check_floor(commits)
        self.assertTrue(ok, reason)

    def test_a_learning_beside_source_still_needs_a_test(self):
        # Which files need a test first, never whether the rule applies.
        ok, reason = check_tdd_commits.check_commits([
            commit([
                ".mulch/expertise/architecture.jsonl",
                "scripts/reconcile.py",
            ], "feat: a learning and a change together"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    # --- split-commit discipline: SAME commit is not "before" ------------

    def test_test_and_code_in_one_commit_fails(self):
        # The standard is split commits: history must SHOW the test existed
        # before the fix. A mixed commit proves nothing about order.
        ok, reason = check_tdd_commits.check_commits([
            commit(["tests/test_widget.py", "scripts/widget.py"], "feat: all at once"),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_test_commit_after_first_code_commit_does_not_rescue(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["scripts/a.py"], "fix: impl"),
            commit(["tests/test_a.py"], "test: late"),
            commit(["scripts/b.py"], "fix: more impl"),
        ])
        self.assertFalse(ok)

    def test_docs_commits_before_the_red_test_are_harmless(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["docs/plan.md"], "docs: plan"),
            commit(["tests/test_widget.py"], "test: RED"),
            commit(["scripts/widget.py"], "fix: green"),
        ])
        self.assertTrue(ok)

    def test_failure_message_is_the_exact_plain_language_string(self):
        # The card pins the wording — a builder reading the red check must be
        # told exactly what's missing, no jargon.
        self.assertEqual(
            check_tdd_commits.FAILURE_MESSAGE,
            "no test commit precedes the implementation — commit the RED test first",
        )


class DependabotExemptionTest(unittest.TestCase):
    """DRE-2049: dependabot-authored PRs are exempt from the RED-test-first
    rule. A dependency bump has no behavior of its own to test — its proof is
    the whole suite running against the bumped pins (the `unit` job installs
    from requirements-dev.txt). Without this, every dependabot PR carries a
    permanent red check and the merge gate can never auto-merge a
    critic-APPROVEd minor (live: bp #93, 2026-07-11)."""

    def test_dependabot_author_login_shapes_all_count(self):
        # Same normalization as reconcile.is_dependabot_pr: GraphQL surfaces
        # "dependabot", REST "dependabot[bot]", gh's bot marker "app/dependabot".
        for login in ("dependabot", "dependabot[bot]", "app/dependabot"):
            self.assertTrue(
                check_tdd_commits.is_dependabot_author(login),
                f"login shape {login!r} is dependabot and must be exempt",
            )

    def test_human_and_agent_authors_are_not_exempt(self):
        for login in ("alice", "agent-bureau-bot", "", None):
            self.assertFalse(check_tdd_commits.is_dependabot_author(login))

    def test_dependabot_impersonating_substring_is_not_exempt(self):
        # The match is exact on the normalized login — a user account NAMED
        # to look like the bot must not dodge the discipline.
        for login in ("notdependabot", "dependabot-fan", "dependabot2[bot]"):
            self.assertFalse(check_tdd_commits.is_dependabot_author(login))


BOT = "agent-bureau-bot[bot]"


class StandardsSyncExemptionTest(unittest.TestCase):
    """DRE-3885: the nightly standards-sync PR is exempt, the way a dependabot
    bump is — and, like dependabot's, decided by the GitHub-ATTESTED login that
    opened the PR, never by path.

    The job (agent-bureau's `standards-sync.yml`) opens one PR a night on
    `bot/standards-sync` carrying two generated manifests and one instructions
    file — no behaviour of its own, so the only RED test it could carry is a
    vacuous one, which the engineering standard bans. It failed the gate twice
    and cannot fix itself: the finding is the commit ORDER, which no added
    commit clears (DRE-2694).

    The branch and the per-commit git author NARROW the exemption to that one
    job — the bot authors most of the fleet's PRs, and a human commit riding
    along on the branch must end it — but neither authenticates anything: a
    branch name is chosen by whoever pushes it and `git commit --author` asks
    nobody's permission. Keying the exemption on those alone let ANY PR opener
    take it (found in review of this card, reproduced below in
    `test_forged_commit_authors_do_not_exempt_a_stranger_s_pr`)."""

    def test_the_bot_name_shapes_all_count(self):
        # Same normalization as the dependabot exemption: GitHub surfaces a Bot
        # identity as "agent-bureau-bot" (GraphQL), "agent-bureau-bot[bot]"
        # (REST / the git author line a workflow commit carries) or
        # "app/agent-bureau-bot" (gh's bot marker) — one actor, three spellings.
        for name in (
            "agent-bureau-bot",
            "agent-bureau-bot[bot]",
            "app/agent-bureau-bot",
        ):
            with self.subTest(name=name):
                self.assertTrue(check_tdd_commits.names_standards_sync_bot(name))

    def test_other_identities_are_not_the_sync_bot(self):
        # The pool bots and the merging identity are DIFFERENT actors, and the
        # match is exact on the normalized login so none of them inherits the
        # exemption (the DRE-2020 lesson, read the other way round).
        for name in (
            "agent-bureau-bot-3",
            "agent-bureau-qa-bot",
            "not-agent-bureau-bot",
            "agent-bureau-bot-fan[bot]",
            "dependabot[bot]",
            "alice",
            "",
            None,
        ):
            with self.subTest(name=name):
                self.assertFalse(check_tdd_commits.names_standards_sync_bot(name))

    def test_the_attested_bot_on_the_sync_branch_is_exempt(self):
        self.assertTrue(
            check_tdd_commits.is_standards_sync_pr(
                "bot/standards-sync", BOT, [BOT] * 2
            )
        )

    def test_forged_commit_authors_do_not_exempt_a_stranger_s_pr(self):
        # THE finding this exemption was rewritten for. Both narrowing signals
        # are free text: anyone who can open a PR can name their branch
        # `bot/standards-sync` and run `git commit --author "agent-bureau-bot
        # [bot] <x>"`. With the attested opener required, the forgery buys
        # nothing — and if this assertion is inverted, untested code merges
        # behind the bot's name.
        for opener in ("mallory", "agent-bureau-bot-3", "dependabot[bot]"):
            with self.subTest(pr_author=opener):
                self.assertFalse(
                    check_tdd_commits.is_standards_sync_pr(
                        "bot/standards-sync", opener, [BOT, BOT]
                    )
                )

    def test_an_unknown_opener_is_not_exempt(self):
        # Fail-closed: nothing threaded PR_AUTHOR and no event payload was
        # readable (a pre-push local run), so there is no identity to trust.
        for opener in (None, ""):
            with self.subTest(pr_author=opener):
                self.assertFalse(
                    check_tdd_commits.is_standards_sync_pr(
                        "bot/standards-sync", opener, [BOT]
                    )
                )

    def test_one_foreign_commit_on_the_sync_branch_ends_the_exemption(self):
        # EVERY commit, not the first or the last: an operator's own commit
        # pushed into the nightly PR is work the discipline still covers.
        self.assertFalse(
            check_tdd_commits.is_standards_sync_pr(
                "bot/standards-sync", BOT, [BOT, "alice"]
            )
        )
        self.assertFalse(
            check_tdd_commits.is_standards_sync_pr(
                "bot/standards-sync", BOT, ["alice", BOT]
            )
        )

    def test_the_bot_on_any_other_branch_is_still_checked(self):
        # This bot opens nearly every PR in the fleet — the branch is what
        # narrows the exemption to the one nightly job.
        for ref in (
            "agent/DRE-3885-standards-sync-tdd-exemption",
            "bot/standards-sync-2",
            "bot/standards-sync/evil",
            "evil/bot/standards-sync",
            "main",
            "",
            None,
        ):
            with self.subTest(head_ref=ref):
                self.assertFalse(
                    check_tdd_commits.is_standards_sync_pr(ref, BOT, [BOT])
                )

    def test_no_commits_is_not_exempt(self):
        # Fail-closed: `all()` over an empty list is True, which would exempt a
        # branch whose commits could not be read at all.
        self.assertFalse(
            check_tdd_commits.is_standards_sync_pr("bot/standards-sync", BOT, [])
        )


class AttestedPrAuthorTest(unittest.TestCase):
    """DRE-3885: where the one trustworthy signal comes from. `PR_AUTHOR` is
    `github.event.pull_request.user.login` threaded by a workflow; the fallback
    is the same field read out of the event payload GitHub itself writes, so
    the exemption reaches agent-bureau — which runs this checker from
    `.bureau-pipeline/scripts/` through a workflow this repo cannot edit."""

    def _event(self, payload):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        self.addCleanup(os.unlink, f.name)
        with f:
            f.write(payload)
        return f.name

    def test_threaded_pr_author_wins(self):
        self.assertEqual(
            check_tdd_commits.attested_pr_author(
                {"PR_AUTHOR": BOT,
                 "GITHUB_EVENT_PATH": self._event(
                     '{"pull_request": {"user": {"login": "alice"}}}')}
            ),
            BOT,
        )

    def test_the_event_payload_answers_when_nothing_threads_it(self):
        path = self._event('{"pull_request": {"user": {"login": "%s"}}}' % BOT)
        self.assertEqual(
            check_tdd_commits.attested_pr_author({"GITHUB_EVENT_PATH": path}),
            BOT,
        )
        # An empty PR_AUTHOR is "not threaded", not "authored by nobody".
        self.assertEqual(
            check_tdd_commits.attested_pr_author(
                {"PR_AUTHOR": "", "GITHUB_EVENT_PATH": path}),
            BOT,
        )

    def test_unreadable_or_non_pull_request_payloads_answer_nothing(self):
        # Fail-closed, every way it can go wrong: no variable at all, a path
        # that does not exist, JSON that does not parse, a push event's payload
        # (no `pull_request` key), and a payload whose login is not a string.
        cases = {
            "nothing set": {},
            "missing file": {"GITHUB_EVENT_PATH": "/nonexistent/event.json"},
            "not json": {"GITHUB_EVENT_PATH": self._event("not json {")},
            "push event": {"GITHUB_EVENT_PATH": self._event('{"ref": "main"}')},
            "login not a string": {"GITHUB_EVENT_PATH": self._event(
                '{"pull_request": {"user": {"login": null}}}')},
        }
        for label, env in cases.items():
            with self.subTest(case=label):
                self.assertIsNone(check_tdd_commits.attested_pr_author(env))


class GitRepoMixin:
    """A throwaway git repo plus the few helpers the end-to-end tests need.
    Mixed into each TestCase that drives the real script over real commits."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.repo = Path(self._td.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.write("README.md", "seed")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: seed")

    def tearDown(self):
        self._td.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True,
                       capture_output=True, text=True)

    def write(self, rel, content):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def add_commit(self, rel, msg, author=None):
        """One commit. `author` overrides the git author line the way a bot's
        own workflow commit carries it (DRE-3885)."""
        self.write(rel, f"content for {msg}")
        self.git("add", "-A")
        extra = ["--author", f"{author} <{author}@users.noreply.github.com>"] \
            if author else []
        self.git("commit", "-q", "-m", msg, *extra)

    def run_check(self, base="main", head="HEAD", author=None, head_ref=None,
                  github_head_ref=None, event_author=None):
        """Drive the script the way CI does. `author` threads PR_AUTHOR;
        `event_author` instead writes a `pull_request` event payload and points
        GITHUB_EVENT_PATH at it, the way the runner does for a workflow that
        threads nothing."""
        env = {**os.environ}
        # Popped, never inherited: this suite runs inside a pull_request
        # workflow, where GitHub sets GITHUB_HEAD_REF and GITHUB_EVENT_PATH for
        # real — and that payload names whoever opened THIS PR.
        for var in ("PR_AUTHOR", "HEAD_REF", "GITHUB_HEAD_REF",
                    "GITHUB_EVENT_PATH"):
            env.pop(var, None)
        if author is not None:
            env["PR_AUTHOR"] = author
        if head_ref is not None:
            env["HEAD_REF"] = head_ref
        if github_head_ref is not None:
            env["GITHUB_HEAD_REF"] = github_head_ref
        if event_author is not None:
            payload = self.repo / "event.json"
            payload.write_text(
                '{"pull_request": {"user": {"login": "%s"}}}' % event_author
            )
            env["GITHUB_EVENT_PATH"] = str(payload)
        return subprocess.run(
            [sys.executable, str(SCRIPT), base, head],
            cwd=self.repo, capture_output=True, text=True, env=env,
        )


class GitCliTest(GitRepoMixin, unittest.TestCase):
    """End-to-end against a real (temp) git repo, invoked the way the
    workflow invokes it: `check_tdd_commits.py <base> <head>`. Exit 0 = pass,
    1 = discipline violation, 2 = cannot evaluate (fail loud, never pass)."""

    def test_test_first_branch_exits_0(self):
        self.git("checkout", "-q", "-b", "agent/DRE-1-x")
        self.add_commit("tests/test_widget.py", "test(DRE-1): RED")
        self.add_commit("scripts/widget.py", "fix(DRE-1): green")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_implementation_first_branch_exits_1_with_message(self):
        self.git("checkout", "-q", "-b", "agent/DRE-2-x")
        self.add_commit("scripts/widget.py", "fix(DRE-2): impl first")
        self.add_commit("tests/test_widget.py", "test(DRE-2): late")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(
            "no test commit precedes the implementation — commit the RED test first",
            p.stdout,
        )

    def test_docs_only_branch_exits_0(self):
        self.git("checkout", "-q", "-b", "docs/DRE-3-notes")
        self.add_commit("docs/notes.md", "docs(DRE-3): notes")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_design_record_only_branch_exits_0(self):
        # DRE-3763: agent-bureau #2523, reproduced commit for commit — one
        # commit adding one static design page, no test anywhere.
        self.git("checkout", "-q", "-b", "agent/DRE-3762-green-light-design-record")
        self.add_commit(
            "console/design/screens/web-green-light-after-2026-09-13.html",
            "docs(DRE-3762): the CEO-approved Green Light design page",
        )
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[docs]", p.stdout)

    def test_proof_record_branch_exits_0(self):
        # DRE-5311: agent-bureau #2920, reproduced commit for commit — the
        # record's two `.md` files, four screenshots one commit each, then an
        # edit to the two `.md` files. No test anywhere, and none possible.
        self.git("checkout", "-q", "-b", "docs/DRE-5031-release-brake-proof")
        self.write("architecture/proofs/README.md", "index")
        self.write("architecture/proofs/release-brake-from-the-console.md", "record")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs(DRE-5031): the release-brake proof record")
        for name in ("1-before-releases-on", "2-brake-pressed", "3-held",
                     "4-resumed"):
            self.add_commit(
                f"architecture/proofs/release-brake/{name}.jpg",
                f"docs(DRE-5031): screenshot {name}",
            )
        self.write("architecture/proofs/README.md", "index, linked")
        self.write("architecture/proofs/release-brake-from-the-console.md",
                   "record, with screenshots")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs(DRE-5031): link the screenshots")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("[code]", p.stdout)
        self.assertIn(
            "exempt: no non-test code changed (docs/ops/tests only)", p.stdout
        )

    def test_design_record_with_code_and_no_test_exits_1(self):
        self.git("checkout", "-q", "-b", "agent/DRE-3763-mixed")
        self.write("console/design/screens/web-x.html", "<html></html>")
        self.write("console/frontend/src/views/X.tsx", "export const X = 1;")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: page and build together")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_merging_advanced_main_into_the_branch_does_not_flag(self):
        # main moves on (someone else's code-only squash-merge) while the
        # branch is open; the branch merges main back in. Those mainline
        # commits are NOT the PR's own work and must not trip the check.
        self.git("checkout", "-q", "-b", "agent/DRE-4-x")
        self.add_commit("tests/test_widget.py", "test(DRE-4): RED")
        self.add_commit("scripts/widget.py", "fix(DRE-4): green")
        self.git("checkout", "-q", "main")
        self.add_commit("scripts/other.py", "feat: unrelated mainline work")
        self.git("checkout", "-q", "agent/DRE-4-x")
        self.git("merge", "-q", "--no-edit", "main")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_unknown_ref_exits_2_never_passes(self):
        p = self.run_check(head="no-such-ref")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    # --- dependabot exemption end-to-end (DRE-2049) -----------------------

    def test_dependabot_authored_bump_exits_0_without_a_test_commit(self):
        # A dependency bump: one code-classified commit (the pinned
        # manifest), no test commit anywhere — the exact shape of bp #93.
        self.git("checkout", "-q", "-b", "dependabot/pip/pip-minor-patch-1a2b3c")
        self.add_commit("requirements-dev.txt", "build(deps): bump the pip group")
        p = self.run_check(author="dependabot[bot]")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("exempt", p.stdout)
        self.assertIn("dependabot", p.stdout)

    def test_human_author_env_does_not_exempt(self):
        # PR_AUTHOR set but not dependabot: the discipline holds unchanged.
        self.git("checkout", "-q", "-b", "agent/DRE-5-x")
        self.add_commit("scripts/widget.py", "fix(DRE-5): impl first")
        p = self.run_check(author="alice")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    # --- standards-sync exemption end-to-end (DRE-3885) --------------------

    def _standards_sync_commit(self, msg, author):
        """The nightly job's own commit, reproduced: two generated manifests
        and the instructions file, in one commit, with no test anywhere."""
        self.write("plugins/.claude-plugin/marketplace.json", '{"version": "1"}')
        self.write(
            "plugins/dreadnought-standards/.claude-plugin/plugin.json",
            '{"version": "1"}',
        )
        self.write(
            "plugins/dreadnought-standards/skills/dreadnought-card-quality/SKILL.md",
            "# card quality\n",
        )
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg,
                 "--author", f"{author} <{author}@users.noreply.github.com>")

    def test_sync_pr_opened_by_the_bot_exits_0_without_a_test_commit(self):
        # The live shape: one commit, code-classified manifests, no RED test —
        # the failure that repeated nightly and cannot fix itself.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self._standards_sync_commit("chore: sync dreadnought standards", BOT)
        p = self.run_check(head_ref="bot/standards-sync", author=BOT)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("exempt", p.stdout)
        self.assertIn("bot/standards-sync", p.stdout)

    def test_a_forged_sync_branch_and_author_do_not_exempt_a_stranger_s_pr(self):
        # The review finding, reproduced end-to-end against the real script:
        # anyone can name a branch `bot/standards-sync` and pass
        # `git commit --author "agent-bureau-bot[bot] <…>"`. The only thing
        # they cannot fake is who GitHub says opened the PR, so a made-up
        # feature with no test is checked like any other.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self.add_commit("scripts/backdoor.py", "feat: totally not a backdoor",
                        author=BOT)
        p = self.run_check(head_ref="bot/standards-sync", author="mallory")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)
        # Every exemption verdict opens `exempt:`. The bare word no longer
        # works as the pin: since DRE-3009 every run names the exemption list
        # it read, and a red run lists what a later commit could claim.
        self.assertNotIn("exempt:", p.stdout)
        self.assertNotIn("standards-sync PR", p.stdout)

    def test_sync_branch_with_a_foreign_commit_is_still_checked(self):
        # Every commit: one by somebody else and the gate is back, even when
        # the bot did open the PR.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self._standards_sync_commit("chore: sync dreadnought standards", BOT)
        self.add_commit("scripts/widget.py", "feat: smuggled in", author="alice")
        p = self.run_check(head_ref="bot/standards-sync", author=BOT)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_the_bot_on_another_branch_is_still_checked(self):
        # The same opener, an ordinary agent branch: the discipline holds.
        self.git("checkout", "-q", "-b", "agent/DRE-9-x")
        self.add_commit("scripts/widget.py", "feat(DRE-9): impl first",
                        author=BOT)
        p = self.run_check(head_ref="agent/DRE-9-x", author=BOT)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_both_signals_can_arrive_from_githubs_own_run_context(self):
        # The fleet runs this check from `.bureau-pipeline/scripts/` through
        # each product repo's OWN workflow, which this PR cannot edit. GitHub
        # sets GITHUB_HEAD_REF and writes the event payload itself on every
        # pull_request run, so the exemption reaches agent-bureau — where the
        # nightly PR is opened — with nothing threaded there.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self._standards_sync_commit("chore: sync dreadnought standards", BOT)
        p = self.run_check(github_head_ref="bot/standards-sync",
                           event_author=BOT)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("exempt", p.stdout)

    def test_the_event_payload_names_the_opener_not_the_committer(self):
        # Same run context, but GitHub says someone else opened the PR — the
        # payload is the attested answer and it overrides the commit line.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self._standards_sync_commit("chore: sync dreadnought standards", BOT)
        p = self.run_check(github_head_ref="bot/standards-sync",
                           event_author="mallory")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_the_sync_branch_with_no_run_context_at_all_is_still_checked(self):
        # Fail-closed: with nothing set (the pre-push local run) the checker
        # knows neither the branch nor the opener, so it checks.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self._standards_sync_commit("chore: sync dreadnought standards", BOT)
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_the_branch_alone_does_not_exempt_without_an_opener(self):
        # The branch is threaded but nothing names the opener: refused.
        self.git("checkout", "-q", "-b", "bot/standards-sync")
        self._standards_sync_commit("chore: sync dreadnought standards", BOT)
        p = self.run_check(head_ref="bot/standards-sync")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)


# --- fixtures for the AST-equivalence classifier (DRE-2409) --------------
#
# One .py file in four versions: a baseline, a prose-only rewrite, a
# prose-plus-behaviour rewrite, and a behaviour-only rewrite.

_PY_BASE = '''"""Widget.

Old prose.
"""

VALUE = 1


def widget(x):
    """Return x plus the value."""
    return x + VALUE
'''

_PY_PROSE_ONLY = '''"""Widget.

Rewritten prose, several new paragraphs, a worked example, and a note about
why the module looks the way it does.
"""

VALUE = 1


def widget(x):
    """Return x plus the value.

    Now with an explanation nobody can test.
    """
    return x + VALUE
'''

_PY_PROSE_AND_CODE = '''"""Widget.

Rewritten prose.
"""

VALUE = 2


def widget(x):
    """Return x plus the value.

    Now with an explanation nobody can test.
    """
    return x + VALUE
'''

_PY_CODE_ONLY = '''"""Widget.

Old prose.
"""

VALUE = 1


def widget(x):
    """Return x plus the value."""
    return x - VALUE
'''


class DocstringOnlyPythonChangeTest(unittest.TestCase):
    """DRE-2409: this repo keeps its architecture narrative in module
    DOCSTRINGS, not only in .md files. Classifying by path alone meant a
    seven-line prose paragraph appended to `scripts/reconcile.py` was read as
    implementation and a RED test was demanded for it (live: bp #145) — and
    the only test you can write for a paragraph is a vacuous one, which the
    engineering standard separately bans.

    The classifier therefore compares the two versions' ABSTRACT SYNTAX TREES
    with every docstring stripped. Identical trees ⇒ nothing executable
    changed ⇒ documentation. This is ungameable: any real behaviour change
    moves the AST. Everything else stays fail-closed to `code`."""

    def test_prose_only_rewrite_is_documentation(self):
        self.assertTrue(
            check_tdd_commits.is_docs_only_python_change(_PY_BASE, _PY_PROSE_ONLY)
        )

    def test_prose_plus_behaviour_is_not_documentation(self):
        # The hole that would matter: a real edit smuggled in beside a
        # docstring rewrite must still demand a RED test.
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(_PY_BASE, _PY_PROSE_AND_CODE)
        )

    def test_behaviour_only_change_is_not_documentation(self):
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(_PY_BASE, _PY_CODE_ONLY)
        )

    def test_comment_only_change_is_documentation(self):
        # Deliberate: `#` comments never reach the AST, so a comment-only
        # edit compares equal and lands in `docs`. That is the intended
        # reading — a comment is prose with no executable effect, exactly
        # like a docstring, and demanding a RED test for one produces the
        # same vacuous test. (Linter and type-checker pragmas ride this same
        # path; they change tooling output, never runtime behaviour, and the
        # lint job is what judges them.)
        self.assertTrue(
            check_tdd_commits.is_docs_only_python_change(
                "VALUE = 1\n", "# why VALUE is 1\nVALUE = 1\n"
            )
        )

    def test_non_docstring_string_literal_change_is_not_documentation(self):
        # A string that is not in docstring position is data the code uses —
        # a message, a path, a SQL fragment. It stays `code`.
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(
                'MSG = "old"\n', 'MSG = "new"\n'
            )
        )

    def test_statement_reordering_is_not_documentation(self):
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(
                "a()\nb()\n", "b()\na()\n"
            )
        )

    def test_added_file_has_no_base_version_and_is_not_documentation(self):
        # A file the PR ADDS has no `before`. New source is new behaviour.
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(None, _PY_BASE)
        )

    def test_deleted_file_has_no_head_version_and_is_not_documentation(self):
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(_PY_BASE, None)
        )

    def test_both_versions_missing_is_not_documentation(self):
        self.assertFalse(check_tdd_commits.is_docs_only_python_change(None, None))

    def test_untokenizable_base_fails_closed_to_code(self):
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change("def (\n", _PY_BASE)
        )

    def test_untokenizable_head_fails_closed_to_code(self):
        # `def (` leaves a bracket open at end of file, so neither `ast` nor
        # `tokenize` can read it. Source that only fails to parse is compared
        # by its tokens (DRE-11199); source neither reader can read is code.
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change(_PY_BASE, "def (\n")
        )

    def test_both_untokenizable_fails_closed_to_code(self):
        self.assertFalse(
            check_tdd_commits.is_docs_only_python_change("def (\n", "def (\n")
        )


# DRE-11199: deltasolv `backend/app/company_sign_in.py` uses the
# unparenthesized `except A, B, C:` (PEP 758), which the checker's own Python
# could not parse, so a docstring-only edit to it was read as code.
_PY_NEW_SYNTAX = '''"""Company sign-in."""


def sign_in(token):
    """Check the token."""
    try:
        return verify(token)
    except KeyError, ValueError, TypeError:
        return None
'''

_PY_NEW_SYNTAX_PROSE = '''"""Company sign-in.

Rewritten prose about how a company signs in.
"""

# A comment nobody can test.


def sign_in(token):
    """Check the token.

    Now with an explanation.
    """
    try:
        return verify(token)  # the one call that matters
    except KeyError, ValueError, TypeError:
        return None
'''

_PY_NEW_SYNTAX_LOGIC = _PY_NEW_SYNTAX.replace(
    "        return None\n", "        return False\n")

_PY_NEW_SYNTAX_STATEMENT = _PY_NEW_SYNTAX.replace(
    "        return verify(token)\n",
    "        audit(token)\n        return verify(token)\n")

_PY_NEW_SYNTAX_LITERAL = _PY_NEW_SYNTAX.replace(
    "        return verify(token)\n", "        return verify(token, 3)\n")

_PY_NEW_SYNTAX_PROSE_AND_CODE = _PY_NEW_SYNTAX_PROSE.replace(
    "        return None\n", "        return False\n")


def _parse_always_fails(*_args, **_kwargs):
    raise SyntaxError("forced: the checker's Python cannot read this file")


class UnparseablePythonFallbackTest(unittest.TestCase):
    """DRE-11199: when `ast.parse` cannot read a version of a `.py` file —
    the file uses syntax newer than the checker's interpreter — the
    docs-only rule falls back to comparing the two versions' TOKENS with
    comments and docstrings dropped, rather than calling every edit code.

    Every test here forces the parse failure by patching `ast.parse`, so the
    fallback is exercised on every interpreter, including 3.14 and later,
    where `except A, B, C:` parses."""

    def setUp(self):
        patcher = mock.patch.object(
            check_tdd_commits.ast, "parse", side_effect=_parse_always_fails)
        patcher.start()
        self.addCleanup(patcher.stop)

    def docs_only(self, before, after):
        return check_tdd_commits.is_docs_only_python_change(before, after)

    def test_the_patch_really_forces_the_parse_failure(self):
        # Guard: if the patch stopped reaching the checker, every test below
        # would be checking the AST path, not the fallback.
        self.assertIsNone(check_tdd_commits._executable_shape(_PY_NEW_SYNTAX))

    def test_docstring_and_comment_only_edit_is_documentation(self):
        self.assertTrue(self.docs_only(_PY_NEW_SYNTAX, _PY_NEW_SYNTAX_PROSE))

    def test_docstring_only_edit_is_documentation(self):
        after = _PY_NEW_SYNTAX.replace(
            '"""Check the token."""', '"""Check the token, then sign in."""')
        self.assertTrue(self.docs_only(_PY_NEW_SYNTAX, after))

    def test_comment_only_edit_is_documentation(self):
        after = _PY_NEW_SYNTAX.replace(
            "    try:\n", "    # Three errors mean a bad token.\n    try:\n")
        self.assertTrue(self.docs_only(_PY_NEW_SYNTAX, after))

    def test_adding_and_removing_a_docstring_is_documentation(self):
        bare = _PY_NEW_SYNTAX.replace('    """Check the token."""\n', "")
        self.assertTrue(self.docs_only(bare, _PY_NEW_SYNTAX))
        self.assertTrue(self.docs_only(_PY_NEW_SYNTAX, bare))

    def test_one_line_def_docstring_edit_is_documentation(self):
        self.assertTrue(self.docs_only(
            'def f(): "old"\nexcept_all = 1\n',
            'def f(): "new"\nexcept_all = 1\n'))

    def test_logic_change_is_code(self):
        self.assertFalse(self.docs_only(_PY_NEW_SYNTAX, _PY_NEW_SYNTAX_LOGIC))

    def test_changed_statement_is_code(self):
        self.assertFalse(
            self.docs_only(_PY_NEW_SYNTAX, _PY_NEW_SYNTAX_STATEMENT))

    def test_changed_literal_is_code(self):
        self.assertFalse(
            self.docs_only(_PY_NEW_SYNTAX, _PY_NEW_SYNTAX_LITERAL))

    def test_code_change_beside_a_docstring_change_is_code(self):
        self.assertFalse(
            self.docs_only(_PY_NEW_SYNTAX, _PY_NEW_SYNTAX_PROSE_AND_CODE))

    def test_changed_exception_list_is_code(self):
        after = _PY_NEW_SYNTAX.replace(
            "except KeyError, ValueError, TypeError:",
            "except KeyError, ValueError:")
        self.assertFalse(self.docs_only(_PY_NEW_SYNTAX, after))

    def test_reindented_block_is_code(self):
        # `return None` moved out of the `except` body changes what runs.
        after = _PY_NEW_SYNTAX.replace(
            "        return None\n", "    return None\n")
        self.assertFalse(self.docs_only(_PY_NEW_SYNTAX, after))

    def test_string_that_is_not_a_docstring_is_code(self):
        # A string statement after the first one, a string in an `if` body,
        # and a string the code goes on to use are data, never docstrings.
        self.assertFalse(self.docs_only(
            'x = 1\n"old"\n', 'x = 1\n"new"\n'))
        self.assertFalse(self.docs_only(
            'if x:\n    "old"\n', 'if x:\n    "new"\n'))
        self.assertFalse(self.docs_only(
            'def f():\n    "old".join(y)\n',
            'def f():\n    "new".join(y)\n'))
        self.assertFalse(self.docs_only(
            'def f():\n    "old"; y = 1\n',
            'def f():\n    "new"; y = 1\n'))

    def test_bytes_and_f_strings_in_docstring_position_are_code(self):
        # The AST never strips them (a bytes or f-string first statement is
        # not a docstring), so the fallback must not either.
        self.assertFalse(self.docs_only(
            'def f():\n    b"old"\n', 'def f():\n    b"new"\n'))
        self.assertFalse(self.docs_only(
            'def f():\n    f"{old}"\n', 'def f():\n    f"{new}"\n'))

    def test_added_or_deleted_file_is_code(self):
        self.assertFalse(self.docs_only(None, _PY_NEW_SYNTAX))
        self.assertFalse(self.docs_only(_PY_NEW_SYNTAX, None))

    def test_source_the_tokenizer_cannot_read_either_is_code(self):
        # `def (` leaves a bracket open at end of file: `tokenize` raises
        # TokenError, so the fallback has nothing to compare.
        self.assertFalse(self.docs_only("def (\n", _PY_NEW_SYNTAX))
        self.assertFalse(self.docs_only(_PY_NEW_SYNTAX, "def (\n"))
        self.assertFalse(self.docs_only("def (\n", "def (\n"))


class UnparseableEverywherePythonFallbackTest(unittest.TestCase):
    """The same fallback with no patch: `x = = 1` is syntax no released
    Python parses, but `tokenize` still reads it."""

    _BASE = '"""Old prose."""\nx = = 1\n'

    def test_docstring_only_edit_is_documentation(self):
        self.assertIsNone(check_tdd_commits._executable_shape(self._BASE))
        self.assertTrue(check_tdd_commits.is_docs_only_python_change(
            self._BASE, '"""New prose."""\nx = = 1\n'))

    def test_logic_change_is_code(self):
        self.assertFalse(check_tdd_commits.is_docs_only_python_change(
            self._BASE, '"""Old prose."""\nx = = 2\n'))

    def test_a_dangling_def_or_class_keyword_does_not_arm_a_later_colon(self):
        # `obj.class = 1` holds a `class` keyword with no header colon on its
        # line. The `:` on the next line is an annotation, not a body start,
        # so the string after it is a plain statement and its edit is code.
        self.assertFalse(check_tdd_commits.is_docs_only_python_change(
            'obj.class = 1\nwidth: "old"\n', 'obj.class = 1\nwidth: "new"\n'))


class ClassifyPathWithContentTest(unittest.TestCase):
    """`classify_path` gains optional before/after source. Without it the
    path-only rules are unchanged — that default is what every other caller
    and every pre-DRE-2409 test relies on."""

    def test_python_prose_only_change_classifies_as_docs(self):
        self.assertEqual(
            check_tdd_commits.classify_path(
                "scripts/reconcile.py", _PY_BASE, _PY_PROSE_ONLY
            ),
            "docs",
        )

    def test_python_prose_plus_code_change_stays_code(self):
        self.assertEqual(
            check_tdd_commits.classify_path(
                "scripts/reconcile.py", _PY_BASE, _PY_PROSE_AND_CODE
            ),
            "code",
        )

    def test_no_content_supplied_still_means_code(self):
        # Regression guard on the fail-closed default: a caller that cannot
        # produce the two versions gets the old, strict answer.
        self.assertEqual(
            check_tdd_commits.classify_path("scripts/reconcile.py"), "code"
        )

    def test_test_tree_python_stays_test_even_when_prose_only(self):
        # Path rules are checked first: a docstring tweak under tests/ is
        # still a test commit, not a docs commit.
        self.assertEqual(
            check_tdd_commits.classify_path(
                "tests/test_widget.py", _PY_BASE, _PY_PROSE_ONLY
            ),
            "test",
        )

    def test_non_python_file_is_never_ast_compared(self):
        # Identical content on a non-.py path must not become `docs` — only
        # Python has an AST we can prove equivalence with.
        self.assertEqual(
            check_tdd_commits.classify_path(
                "scripts/deploy.sh", "echo hi\n", "echo hi\n"
            ),
            "code",
        )


class CommitCategoriesTest(unittest.TestCase):
    """The per-commit rollup the ordering rule consumes. Commits may carry a
    `sources` map {path: (before, after)}; commits without one behave exactly
    as they did before DRE-2409."""

    def _commit(self, paths, sources=None, subject="a commit"):
        rec = {"sha": "f" * 40, "subject": subject, "paths": list(paths)}
        if sources is not None:
            rec["sources"] = sources
        return rec

    def test_prose_only_python_commit_is_docs_and_needs_no_red_test(self):
        # bp #145 exactly: one commit, one .py file, docstring only.
        ok, reason = check_tdd_commits.check_commits([
            self._commit(
                ["scripts/reconcile.py"],
                {"scripts/reconcile.py": (_PY_BASE, _PY_PROSE_ONLY)},
                "docs(DRE-2409): note the restart in the sweep's own summary",
            ),
        ])
        self.assertTrue(ok, reason)

    def test_prose_plus_code_commit_still_demands_a_red_test(self):
        ok, reason = check_tdd_commits.check_commits([
            self._commit(
                ["scripts/reconcile.py"],
                {"scripts/reconcile.py": (_PY_BASE, _PY_PROSE_AND_CODE)},
                "feat: prose and behaviour together",
            ),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_prose_only_python_beside_a_real_source_file_stays_code(self):
        # A PR touching a docstring AND a real source file is code.
        ok, reason = check_tdd_commits.check_commits([
            self._commit(
                ["scripts/reconcile.py", "scripts/widget.py"],
                {
                    "scripts/reconcile.py": (_PY_BASE, _PY_PROSE_ONLY),
                    "scripts/widget.py": (_PY_BASE, _PY_CODE_ONLY),
                },
                "feat: docstring here, behaviour there",
            ),
        ])
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_commit_without_sources_is_unchanged(self):
        ok, _ = check_tdd_commits.check_commits([
            self._commit(["scripts/widget.py"], None, "fix: impl first"),
        ])
        self.assertFalse(ok)


class AstDocsCliTest(GitRepoMixin, unittest.TestCase):
    """DRE-2409 end-to-end, over real commits in a real repo — the classifier
    is only worth anything if `pr_commits` actually hands it both versions."""

    def seed_python(self):
        self.write("scripts/widget.py", _PY_BASE)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: seed widget")

    def test_docstring_only_commit_exits_0(self):
        # The live shape of bp #145: one commit, one .py file, +7/-0 of prose.
        self.seed_python()
        self.git("checkout", "-q", "-b", "agent/DRE-2409-prose")
        self.write("scripts/widget.py", _PY_PROSE_ONLY)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs(DRE-2409): expand the narrative")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("docs", p.stdout)

    def test_docstring_plus_code_commit_exits_1(self):
        self.seed_python()
        self.git("checkout", "-q", "-b", "agent/DRE-2409-mixed")
        self.write("scripts/widget.py", _PY_PROSE_AND_CODE)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs: prose (and a quiet behaviour change)")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_added_python_file_exits_1(self):
        # No base version to compare against — new source, RED test required.
        self.git("checkout", "-q", "-b", "agent/DRE-2409-added")
        self.write("scripts/brand_new.py", _PY_BASE)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: brand new module")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_deleted_python_file_exits_1(self):
        self.seed_python()
        self.git("checkout", "-q", "-b", "agent/DRE-2409-deleted")
        self.git("rm", "-q", "scripts/widget.py")
        self.git("commit", "-q", "-m", "chore: drop widget")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_unparseable_python_exits_1_not_2(self):
        # A syntax error must land as a discipline violation, never be
        # waved through as documentation.
        self.seed_python()
        self.git("checkout", "-q", "-b", "agent/DRE-2409-broken")
        self.write("scripts/widget.py", "def (\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "wip: broken")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_docstring_change_beside_a_real_source_change_exits_1(self):
        self.seed_python()
        self.write("scripts/other.py", _PY_BASE)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: seed other")
        self.git("checkout", "-q", "-b", "agent/DRE-2409-two-files")
        self.write("scripts/widget.py", _PY_PROSE_ONLY)
        self.write("scripts/other.py", _PY_CODE_ONLY)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs: prose here, behaviour there")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_prose_commit_before_a_red_test_still_passes(self):
        # Ordering is unaffected: a docs-classified .py commit is not the
        # "first code commit", so a later test → fix pair still reads clean.
        self.seed_python()
        self.git("checkout", "-q", "-b", "agent/DRE-2409-order")
        self.write("scripts/widget.py", _PY_PROSE_ONLY)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "docs: narrative")
        self.add_commit("tests/test_widget.py", "test(DRE-2409): RED")
        self.add_commit("scripts/thing.py", "fix(DRE-2409): green")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


# --- fixtures for the generated-region classifier (DRE-3896) -------------
#
# One .py file carrying a GENERATED region, in the shape
# scripts/validate_card.py carries it: prose, a marker line, a literal that
# `scripts/sync_fallback_map.py` renders from config/repo-map.json, a closing
# marker, and ordinary code below. The variants are the five answers the rule
# owes: regenerated inside the region, regenerated plus an edit outside it, a
# marker line itself edited, a region whose END is missing, and source that
# will not parse.
#
# The PATH matters as much as the content: the exemption only exists for files
# a generator's `--check` proves, so every fixture below is exercised against
# MIRROR — one of those files — and the unproven-path case is tested on its own.

MIRROR = "scripts/validate_card.py"   # proved by sync_fallback_map.py
CARD_VALIDATOR = MIRROR
UNPROVEN = "scripts/evil_auth.py"     # no generator; never exempt
# No longer proved (DRE-6982): its generator is gone, and its literal is the
# hand-written CODE_DEFAULTS.
UNPROVED_MODEL_DEFAULTS = "scripts/model_fallback.py"

_PY_GENERATED = '''"""Widget with a generated mirror.

The literal below mirrors config/repo-map.json; `sync_fallback_map.py --check`
fails red if the two drift.
"""

VALUE = 1

# GENERATED REGION: do not hand-edit. Edit config/repo-map.json, then run
# `python3 scripts/sync_fallback_map.py` to regenerate it.
# --- BEGIN generated repo mirror (from config/repo-map.json) ---
_FALLBACK_REPO_MAP = {
    "bureau-pipeline": "dreadnought-foundry/bureau-pipeline",
}
# --- END generated repo mirror ---


def widget(x):
    """Return x plus the value."""
    return x + VALUE
'''

# The onboarding PR's shape: config/repo-map.json gained a repo, the mirror
# was regenerated, nothing else moved.
_PY_GENERATED_REGENERATED = _PY_GENERATED.replace(
    '    "bureau-pipeline": "dreadnought-foundry/bureau-pipeline",\n',
    '    "bureau-pipeline": "dreadnought-foundry/bureau-pipeline",\n'
    '    "newco": "dreadnought-foundry/newco",\n',
)

# One line inside the region and one outside it — the hole that would matter.
_PY_GENERATED_AND_OUTSIDE = _PY_GENERATED_REGENERATED.replace(
    "VALUE = 1", "VALUE = 2"
)

# The marker itself moved: the region is no longer the one the generator wrote.
_PY_GENERATED_MARKER_EDITED = _PY_GENERATED_REGENERATED.replace(
    "# --- BEGIN generated repo mirror (from config/repo-map.json) ---",
    "# --- BEGIN generated repo mirror (from config/other.json) ---",
)

# No closing marker: everything below BEGIN would otherwise be swallowed.
_PY_GENERATED_NO_END = _PY_GENERATED.replace(
    "# --- END generated repo mirror ---\n", ""
)
_PY_GENERATED_NO_END_REGENERATED = _PY_GENERATED_REGENERATED.replace(
    "# --- END generated repo mirror ---\n", ""
)


class GeneratedRegionChangeTest(unittest.TestCase):
    """DRE-3896: a change confined to a GENERATED region is generated, not
    authored. An onboarding PR edits config/repo-map.json and then runs
    `scripts/sync_fallback_map.py`, which rewrites the `_FALLBACK_REPO_MAP`
    literal in `scripts/validate_card.py`. That literal moves the AST, so the
    docstring rule cannot exempt it and there is nobody to write the RED test
    — a failure DRE-2694 makes unfixable by adding a commit. (The rule was
    written for the model adoption PR, whose generator and literal DRE-6982
    removed.)

    The exemption is safe because the region's content is proved elsewhere:
    `sync_fallback_map.py --check` (run by the unit suite, so red in CI) fails
    when a generated region does not match its canonical render, so code
    cannot hide there. Everything outside that proof stays fail-closed."""

    def test_regenerated_region_is_a_generated_change(self):
        self.assertTrue(
            check_tdd_commits.is_generated_region_change(
                MIRROR, _PY_GENERATED, _PY_GENERATED_REGENERATED
            )
        )

    def test_a_line_outside_the_region_is_not(self):
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(
                MIRROR, _PY_GENERATED, _PY_GENERATED_AND_OUTSIDE
            )
        )

    def test_editing_a_marker_line_is_not(self):
        # The markers delimit the proof. Move one and the "generated" claim is
        # about a region the generator never wrote.
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(
                MIRROR, _PY_GENERATED, _PY_GENERATED_MARKER_EDITED
            )
        )

    def test_a_region_with_no_closing_marker_is_not(self):
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(
                MIRROR, _PY_GENERATED, _PY_GENERATED_NO_END
            )
        )

    def test_both_sides_missing_the_closing_marker_is_not(self):
        # An unterminated region must not swallow the rest of the file and
        # exempt every line below the BEGIN marker.
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(
                MIRROR, _PY_GENERATED_NO_END, _PY_GENERATED_NO_END_REGENERATED
            )
        )

    def test_a_file_with_no_region_is_not(self):
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(MIRROR, _PY_BASE, _PY_CODE_ONLY)
        )

    def test_unparseable_before_fails_closed_to_code(self):
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(
                MIRROR, "def (\n", _PY_GENERATED_REGENERATED
            )
        )

    def test_unparseable_after_fails_closed_to_code(self):
        # A syntax error inside the region is still a syntax error: source
        # that will not parse is never waved through as generated.
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(
                MIRROR, _PY_GENERATED,
                _PY_GENERATED.replace("_FALLBACK_REPO_MAP = {", "def ("),
            )
        )

    def test_added_file_has_no_base_version_and_is_not_generated(self):
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(MIRROR, None, _PY_GENERATED)
        )

    def test_deleted_file_has_no_head_version_and_is_not_generated(self):
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(MIRROR, _PY_GENERATED, None)
        )

    def test_wrapping_code_in_new_markers_is_not(self):
        # The adversarial shape: a commit that INTRODUCES markers around code
        # it wants exempted. The marker lines are themselves outside the
        # region, so adding them is a change outside it — code.
        wrapped = _PY_BASE.replace(
            "VALUE = 1",
            "# --- BEGIN generated ---\nVALUE = 2\n# --- END generated ---",
        )
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(MIRROR, _PY_BASE, wrapped)
        )

    def test_deleting_the_region_is_not(self):
        # Dropping the mirror is a decision, not a render — the markers that
        # carried the proof are gone, so nothing proves what replaced them.
        without = "\n".join(
            line for line in _PY_GENERATED.splitlines()
            if "generated repo mirror" not in line
        ) + "\n"
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(MIRROR, _PY_GENERATED, without)
        )

    def test_an_unproven_path_is_never_a_generated_change(self):
        # The hole this exemption must not open: markers are comment lines,
        # so any file can carry them. If marker-shape alone were enough, one
        # ordinary reviewed commit adding them to an arbitrary file would buy
        # that file a permanent untested edit channel — every later edit
        # strictly inside the markers skipping the RED-test requirement, with
        # no generator and no `--check` anywhere near it.
        before = '''"""Totally unrelated helper."""

# --- BEGIN generated evil (from nowhere) ---
def is_authorized(user):
    return False
# --- END generated evil (from nowhere) ---
'''
        after = before.replace("return False", "return True")
        # Confined to the region by shape — and still not exempt, because
        # nothing proves what the region says.
        self.assertFalse(
            check_tdd_commits.is_generated_region_change(UNPROVEN, before, after)
        )
        self.assertEqual(
            check_tdd_commits.classify_path(UNPROVEN, before, after), "code"
        )

    def test_a_neighbour_of_a_proved_file_is_not_covered(self):
        # The proof is per-file. Sitting in the same directory as a mirror,
        # or being named like one, proves nothing.
        for path in ("scripts/validate_card_extra.py", "scripts/validate_car.py",
                     "vendor/scripts/validate_card.py"):
            with self.subTest(path=path):
                self.assertFalse(check_tdd_commits.has_generated_region_proof(path))
                self.assertEqual(
                    check_tdd_commits.classify_path(
                        path, _PY_GENERATED, _PY_GENERATED_REGENERATED
                    ),
                    "code",
                )

    def test_every_proved_path_is_a_real_file_with_a_real_generator(self):
        # A proof that does not exist is not a proof. Each entry must name a
        # live file that actually carries generated markers, and a command
        # whose script is in this repo — otherwise the allowlist drifts into
        # exempting files nothing checks.
        proofs = check_tdd_commits._GENERATED_REGION_PROOFS
        self.assertTrue(proofs, "the allowlist must not be empty")
        for path, command in proofs.items():
            with self.subTest(path=path):
                target = ROOT / path
                self.assertTrue(target.is_file(), f"{path} is not in the repo")
                self.assertIn("BEGIN generated", target.read_text())
                self.assertIn("--check", command)
                generator = command.split()[1]
                self.assertTrue(
                    (ROOT / generator).is_file(),
                    f"{path}'s proof names a generator that is not here: {generator}",
                )

    def test_the_card_validator_mirror_is_covered(self):
        # The repo's other proved mirror: sync_fallback_map.py renders
        # _FALLBACK_REPO_MAP into validate_card.py from config/repo-map.json.
        source = (ROOT / CARD_VALIDATOR).read_text()
        self.assertIn("BEGIN generated repo mirror", source)
        regenerated = source.replace(
            '"bureau-pipeline": "dreadnought-foundry/bureau-pipeline",',
            '"bureau-pipeline": "dreadnought-foundry/bureau-pipeline",\n'
            '    "newco": "dreadnought-foundry/newco",',
        )
        self.assertNotEqual(source, regenerated, "fixture no longer matches")
        self.assertTrue(
            check_tdd_commits.is_generated_region_change(
                CARD_VALIDATOR, source, regenerated
            )
        )
        self.assertEqual(
            check_tdd_commits.classify_path(CARD_VALIDATOR, source, regenerated),
            "docs",
        )

    def test_the_model_defaults_are_no_longer_a_proved_mirror(self):
        # DRE-6982: the generator that proved scripts/model_fallback.py's
        # region is gone, so the file is off the list and its hand-written
        # CODE_DEFAULTS is code like any other. validate_card.py keeps its
        # entry, because sync_fallback_map.py still proves it.
        proofs = check_tdd_commits._GENERATED_REGION_PROOFS
        self.assertNotIn(UNPROVED_MODEL_DEFAULTS, proofs)
        self.assertEqual(
            proofs.get(CARD_VALIDATOR), "python3 scripts/sync_fallback_map.py --check")
        self.assertFalse(
            check_tdd_commits.has_generated_region_proof(UNPROVED_MODEL_DEFAULTS))
        self.assertEqual(
            check_tdd_commits.classify_path(
                UNPROVED_MODEL_DEFAULTS, _PY_GENERATED, _PY_GENERATED_REGENERATED
            ),
            "code",
        )
        source = (ROOT / UNPROVED_MODEL_DEFAULTS).read_text()
        self.assertNotIn("BEGIN generated", source)
        # The docstring's live example is the proof that is left.
        doc = check_tdd_commits.__doc__ or ""
        self.assertIn("scripts/sync_fallback_map.py", doc)
        self.assertNotIn(UNPROVED_MODEL_DEFAULTS, doc)


class ClassifyPathGeneratedRegionTest(unittest.TestCase):
    """The classifier reads a generated-region change as `docs`, beside the
    docstring-only exemption, and everything else stays `code`."""

    def test_generated_region_change_classifies_as_docs(self):
        self.assertEqual(
            check_tdd_commits.classify_path(
                MIRROR,
                _PY_GENERATED,
                _PY_GENERATED_REGENERATED,
            ),
            "docs",
        )

    def test_region_plus_an_outside_line_stays_code(self):
        self.assertEqual(
            check_tdd_commits.classify_path(
                MIRROR,
                _PY_GENERATED,
                _PY_GENERATED_AND_OUTSIDE,
            ),
            "code",
        )

    def test_marker_edit_stays_code(self):
        self.assertEqual(
            check_tdd_commits.classify_path(
                MIRROR,
                _PY_GENERATED,
                _PY_GENERATED_MARKER_EDITED,
            ),
            "code",
        )

    def test_the_docstring_exemption_is_unaffected(self):
        # Both rules live on the same branch of classify_path; neither may
        # shadow the other.
        self.assertEqual(
            check_tdd_commits.classify_path(
                "scripts/reconcile.py", _PY_BASE, _PY_PROSE_ONLY
            ),
            "docs",
        )

    def test_a_path_with_no_proving_generator_stays_code(self):
        # Same content, same markers, same confinement as the exempt case
        # above — only the path differs, and the path is what carries the
        # proof. This is the whole of the scoping rule in one assertion.
        self.assertEqual(
            check_tdd_commits.classify_path(
                UNPROVEN, _PY_GENERATED, _PY_GENERATED_REGENERATED
            ),
            "code",
        )
        self.assertEqual(
            check_tdd_commits.classify_path(
                MIRROR, _PY_GENERATED, _PY_GENERATED_REGENERATED
            ),
            "docs",
        )

    def test_a_non_python_generated_region_is_never_exempt(self):
        # agents.yaml carries generated regions too, and it is already `ops`.
        # No other extension gets this reading — only .py is AST-checked.
        self.assertEqual(
            check_tdd_commits.classify_path(
                "scripts/deploy.sh",
                "# BEGIN generated\nX=1\n# END generated\n",
                "# BEGIN generated\nX=2\n# END generated\n",
            ),
            "code",
        )


class GeneratedRegionCliTest(GitRepoMixin, unittest.TestCase):
    """DRE-3896 end-to-end: an onboarding branch, commit for commit —
    config/repo-map.json edited, the mirror regenerated, no test anywhere and
    nobody to write one."""

    def seed_mirror(self):
        self.write(MIRROR, _PY_GENERATED)
        self.write("config/repo-map.json",
                   '{"bureau-pipeline": "dreadnought-foundry/bureau-pipeline"}\n')
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: seed the repo map and its mirror")

    def test_adoption_branch_is_exempt(self):
        self.seed_mirror()
        self.git("checkout", "-q", "-b", "agent/DRE-3892-onboard-newco")
        self.write("config/repo-map.json",
                   '{"bureau-pipeline": "dreadnought-foundry/bureau-pipeline", '
                   '"newco": "dreadnought-foundry/newco"}\n')
        self.write(MIRROR, _PY_GENERATED_REGENERATED)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore(DRE-3892): onboard newco")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        # The exact reason the adoption workflow's contract names.
        self.assertIn(
            "exempt: no non-test code changed (docs/ops/tests only)", p.stdout
        )
        self.assertIn("[docs,ops]", p.stdout)

    def test_a_line_outside_the_region_exits_1(self):
        self.seed_mirror()
        self.git("checkout", "-q", "-b", "agent/DRE-3896-outside")
        self.write(MIRROR, _PY_GENERATED_AND_OUTSIDE)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: regenerate (and one quiet edit)")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_a_marker_edit_exits_1(self):
        self.seed_mirror()
        self.git("checkout", "-q", "-b", "agent/DRE-3896-marker")
        self.write(MIRROR, _PY_GENERATED_MARKER_EDITED)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: move the marker")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_the_two_commit_marker_squat_exits_1(self):
        # The exploitable shape, end to end: commit 1 (on the base branch, an
        # ordinary reviewable `code` commit) adds a file carrying the marker
        # comments; commit 2 — the only commit the gate sees — hand-edits the
        # behaviour strictly INSIDE those markers, no test, no generator.
        # Confinement alone must not clear the gate.
        squatted = '''"""An ordinary helper that happens to carry markers."""

# --- BEGIN generated evil (from nowhere) ---
def is_authorized(user):
    return False
# --- END generated evil (from nowhere) ---
'''
        self.write("scripts/evil_auth.py", squatted)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: add evil_auth with its markers")
        self.git("checkout", "-q", "-b", "agent/DRE-3896-squat")
        self.write(
            "scripts/evil_auth.py",
            squatted.replace("return False", "return True"),
        )
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: regenerate evil_auth (hand edited)")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_a_region_without_its_end_marker_exits_1(self):
        self.seed_mirror()
        self.git("checkout", "-q", "-b", "agent/DRE-3896-unterminated")
        self.write(MIRROR, _PY_GENERATED_NO_END_REGENERATED)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: regenerate over a broken region")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)


class GeneratedRegionStandardTest(unittest.TestCase):
    """The standard states the rule as it is ENFORCED, so a new exemption that
    is not in that sentence is a document the code contradicts — which
    standards/engineering.md itself says must be fixed in the same PR."""

    def test_the_enforced_rule_sentence_names_the_exemption(self):
        text = (ROOT / "standards" / "engineering.md").read_text()
        marker = "The rule as it is ENFORCED, in one sentence."
        self.assertIn(marker, text, "the enforced-rule bullet is gone")
        bullet = text.split(marker, 1)[1].split("\n- **", 1)[0]
        self.assertIn("generated region", bullet)
        # …and the proof that makes the exemption safe, named.
        self.assertIn("sync_fallback_map.py --check", bullet)
        # …and the scope of that proof. The standard claiming an exemption
        # wider than the code grants is the document the code contradicts.
        self.assertIn("_GENERATED_REGION_PROOFS", bullet)


class MulchRecordStandardTest(unittest.TestCase):
    """DRE-9544: the learnings records the check reads as docs are named
    where the rule is written — the standard's paragraph listing the record
    folders, and the module docstring's `docs =` list."""

    def test_the_standard_names_mulch_records_beside_the_record_folders(self):
        text = (ROOT / "standards" / "engineering.md").read_text()
        marker = "The rule as it is ENFORCED, in one sentence."
        self.assertIn(marker, text, "the enforced-rule bullet is gone")
        bullet = text.split(marker, 1)[1].split("\n- **", 1)[0]
        # The paragraph that lists the record folders.
        for card in ("DRE-3763", "DRE-5311", "DRE-7330"):
            self.assertIn(card, bullet)
        self.assertIn(".mulch/", bullet)
        self.assertIn(".jsonl", bullet)

    def test_the_docstring_docs_list_names_mulch_records(self):
        doc = check_tdd_commits.__doc__
        self.assertIn("docs =", doc)
        docs_list = doc.split("docs =", 1)[1].split("ops  =", 1)[0]
        self.assertIn(".mulch/", docs_list)
        self.assertIn(".jsonl", docs_list)


class WorkflowWiringTest(unittest.TestCase):
    """tests.yml must actually run the checker on PRs — the script without
    the job enforces nothing."""

    def setUp(self):
        doc = yaml.safe_load(WORKFLOW.read_text())
        jobs = [
            j for j in doc["jobs"].values()
            if any("check_tdd_commits.py" in (s.get("run") or "")
                   for s in j.get("steps", []))
        ]
        self.assertEqual(
            len(jobs), 1,
            "expected exactly one Pipeline Tests job invoking check_tdd_commits.py",
        )
        self.job = jobs[0]

    def test_job_runs_only_on_pull_requests(self):
        # The workflow also fires on push to main, where there is no PR
        # commit list to judge — the job must gate itself out there.
        self.assertIn("pull_request", self.job.get("if", ""))

    def test_checkout_fetches_full_history(self):
        # The check walks the PR's commit list; a depth-1 checkout can't.
        checkouts = [
            s for s in self.job["steps"]
            if "actions/checkout" in (s.get("uses") or "")
        ]
        self.assertTrue(checkouts, "job has no checkout step")
        self.assertEqual(checkouts[0].get("with", {}).get("fetch-depth"), 0)

    def test_base_and_head_come_from_the_pr_event_via_env(self):
        # Refs are passed through env, not interpolated into the shell line —
        # a crafted branch name must never become shell input.
        step = next(
            s for s in self.job["steps"]
            if "check_tdd_commits.py" in (s.get("run") or "")
        )
        env = step.get("env", {})
        self.assertIn(
            "github.event.pull_request.base.ref", str(env.get("BASE_REF", ""))
        )
        self.assertIn(
            "github.event.pull_request.head.sha", str(env.get("HEAD_SHA", ""))
        )
        self.assertIn('"origin/$BASE_REF"', step["run"])
        self.assertIn('"$HEAD_SHA"', step["run"])

    def test_pr_author_reaches_the_check_for_the_dependabot_exemption(self):
        # DRE-2049: the script decides the dependabot exemption off the PR's
        # author — GitHub-attested identity, not a spoofable branch name. It
        # rides env like the refs, never shell interpolation.
        step = next(
            s for s in self.job["steps"]
            if "check_tdd_commits.py" in (s.get("run") or "")
        )
        self.assertIn(
            "github.event.pull_request.user.login",
            str(step.get("env", {}).get("PR_AUTHOR", "")),
            "the job must hand the PR author to the check via PR_AUTHOR",
        )

    def test_head_ref_reaches_the_check_for_the_standards_sync_exemption(self):
        # DRE-3885: the branch is half the standards-sync exemption (the commit
        # authors are the other half, read from git). Through env like every
        # other ref here — a crafted branch name must not become shell input.
        step = next(
            s for s in self.job["steps"]
            if "check_tdd_commits.py" in (s.get("run") or "")
        )
        self.assertIn(
            "github.event.pull_request.head.ref",
            str(step.get("env", {}).get("HEAD_REF", "")),
            "the job must hand the PR's head branch to the check via HEAD_REF",
        )
        self.assertNotIn(
            "${{", step["run"],
            "no event field may be interpolated into the shell line",
        )



# --- the per-change rule (DRE-3009) ----------------------------------------
#
# The operator's decision of 2026-09-03 — "we should always be doing TDD" —
# raises the floor from one RED commit per branch to one per code commit. The
# rule is one sentence, written once as `RULE`; the exemptions are data, in
# config/tdd-exemptions.json; and a branch whose merge base predates that file
# is judged by the floor it started under.

EXEMPTIONS_PATH = ROOT / "config" / "tdd-exemptions.json"

# The card's sentence, verbatim. Pinned here so a rewording of the constant is
# a reviewed change to this line too, not a silent drift.
CARD_RULE = (
    "Every code commit needs a test commit since the previous code commit — "
    "for the first code commit, since the branch began. Any code commit after "
    "the first may instead carry an exemption from "
    "`config/tdd-exemptions.json`."
)

TRAILER_IDS = ("refactor", "config", "generated")


def committed_exemptions():
    return check_tdd_commits.parse_exemptions(
        EXEMPTIONS_PATH.read_text(encoding="utf-8")
    )


def code(paths, subject, claims=(), added=None, sha=None):
    """A code commit record. `added` maps a path to its added-line count the
    way `git diff-tree --numstat` reports it (None for a binary path); a
    record without it is never a deletion, which is the fail-closed answer."""
    rec = commit(paths, subject)
    rec["claims"] = list(claims)
    if added is not None:
        rec["added"] = dict(added)
    if sha:
        rec["sha"] = sha
    return rec


def sha_of(n):
    return f"{n:x}".rjust(7, "0") + "0" * 33


class RuleConstantTest(unittest.TestCase):
    """The rule is a single constant, and it is the card's sentence."""

    def test_the_constant_is_the_card_sentence(self):
        self.assertEqual(check_tdd_commits.RULE, CARD_RULE)

    def test_the_constant_names_the_data_file(self):
        self.assertIn(check_tdd_commits.EXEMPTIONS_FILE, check_tdd_commits.RULE)
        self.assertEqual(check_tdd_commits.EXEMPTIONS_FILE,
                         "config/tdd-exemptions.json")


class PerChangeRuleTest(unittest.TestCase):
    """Every code commit needs a test commit since the previous code commit."""

    def setUp(self):
        self.ex = committed_exemptions()

    def judge(self, commits):
        return check_tdd_commits.judge_commits(commits, self.ex)

    def test_a_second_code_commit_with_no_test_between_fails(self):
        commits = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green", sha=sha_of(1)),
            code(["scripts/b.py"], "feat: more", sha=sha_of(2)),
        ]
        ok, reason = check_tdd_commits.check_commits(commits, self.ex)
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.LATER_FAILURE_MESSAGE)
        failed = [j for j in self.judge(commits) if not j["ok"]]
        self.assertEqual([j["commit"]["subject"] for j in failed], ["feat: more"])
        self.assertEqual(failed[0]["previous"]["subject"], "fix: green")

    def test_a_test_commit_between_two_code_commits_passes(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED a"),
            code(["scripts/a.py"], "fix: green a"),
            commit(["tests/test_b.py"], "test: RED b"),
            code(["scripts/b.py"], "fix: green b"),
        ], self.ex)
        self.assertTrue(ok)

    def test_each_code_commit_says_which_reason_applied(self):
        notes = [j["note"] for j in self.judge([
            commit(["tests/test_a.py"], "test: RED a"),
            code(["scripts/a.py"], "fix: green a"),
            commit(["tests/test_b.py"], "test: RED b"),
            code(["scripts/b.py"], "fix: green b"),
            code(["scripts/c.py"], "refactor: extract", claims=["refactor"]),
            code(["scripts/d.py"], "chore: drop d", added={"scripts/d.py": 0}),
        ]) if j["code"]]
        self.assertEqual(notes, [
            "test commit since the branch began",
            "test commit since the previous code commit",
            "claimed: refactor",
            "detected: deletion",
        ])

    def test_a_test_only_follow_up_commit_needs_nothing(self):
        # A fix to a broken test is a test commit, not a code commit.
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            commit(["tests/test_a.py"], "test: repair a flaky assertion"),
        ], self.ex)
        self.assertTrue(ok)

    def test_docs_and_ops_commits_between_need_nothing(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            commit(["docs/a.md"], "docs: say so"),
            commit([".github/workflows/x.yml"], "ci: wire it"),
        ], self.ex)
        self.assertTrue(ok)

    def test_docs_or_ops_between_two_code_commits_is_not_a_test(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            commit(["docs/a.md"], "docs: say so"),
            code(["scripts/b.py"], "feat: more"),
        ], self.ex)
        self.assertFalse(ok)

    def test_a_mixed_test_and_code_commit_is_not_its_own_test(self):
        ok, reason = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["tests/test_b.py", "scripts/b.py"], "feat: both at once"),
        ], self.ex)
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.LATER_FAILURE_MESSAGE)

    def test_a_mixed_commit_does_not_count_as_a_test_for_the_next(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["tests/test_b.py", "scripts/b.py"], "feat: both at once"),
        ], self.ex)
        self.assertTrue(ok)
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["tests/test_b.py", "scripts/b.py"], "feat: both"),
            code(["scripts/c.py"], "feat: c"),
        ], self.ex)
        self.assertFalse(ok)

    # --- each exemption passes for its stated reason, and only for it -----

    def test_each_trailer_exemption_passes_and_fails_without_its_claim(self):
        for eid in TRAILER_IDS:
            with self.subTest(exemption=eid):
                base = [
                    commit(["tests/test_a.py"], "test: RED"),
                    code(["scripts/a.py"], "fix: green"),
                ]
                claimed = code(["Dockerfile"], f"chore: {eid}", claims=[eid])
                judged = self.judge(base + [claimed])
                self.assertTrue(all(j["ok"] for j in judged))
                self.assertEqual(judged[-1]["note"], f"claimed: {eid}")
                bare = code(["Dockerfile"], f"chore: {eid}")
                judged = self.judge(base + [bare])
                self.assertFalse(judged[-1]["ok"])
                self.assertEqual(
                    [j["commit"]["subject"] for j in judged if not j["ok"]],
                    [f"chore: {eid}"],
                )

    def test_a_deletion_passes_by_detection(self):
        base = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
        ]
        gone = code(["scripts/old.py", "scripts/older.py"], "chore: drop",
                    added={"scripts/old.py": 0, "scripts/older.py": 0})
        judged = self.judge(base + [gone])
        self.assertTrue(all(j["ok"] for j in judged))
        self.assertEqual(judged[-1]["note"], "detected: deletion")

    def test_one_added_line_is_not_a_deletion(self):
        base = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
        ]
        mixed = code(["scripts/old.py", "scripts/a.py"], "chore: drop and tweak",
                     added={"scripts/old.py": 0, "scripts/a.py": 1})
        judged = self.judge(base + [mixed])
        self.assertFalse(judged[-1]["ok"])

    def test_a_binary_path_is_not_a_deletion(self):
        base = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
        ]
        binary = code(["bin/tool"], "chore: tool", added={"bin/tool": None})
        self.assertFalse(self.judge(base + [binary])[-1]["ok"])

    def test_added_lines_on_non_code_paths_do_not_spoil_a_deletion(self):
        base = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
        ]
        gone = code(["scripts/old.py", "docs/old.md"], "chore: drop, note it",
                    added={"scripts/old.py": 0, "docs/old.md": 3})
        self.assertTrue(self.judge(base + [gone])[-1]["ok"])

    def test_deletion_is_detected_only_while_the_list_names_it(self):
        no_deletion = [e for e in self.ex if e["match"] != "deletion-only"]
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["scripts/old.py"], "chore: drop", added={"scripts/old.py": 0}),
        ], no_deletion)
        self.assertFalse(ok)

    def test_deletion_cannot_be_claimed_by_trailer(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["scripts/b.py"], "feat: b", claims=["deletion"],
                 added={"scripts/b.py": 4}),
        ], self.ex)
        self.assertFalse(ok)

    def test_an_unknown_trailer_id_fails_naming_the_valid_ids(self):
        commits = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["scripts/b.py"], "feat: b", claims=["hotfix"]),
        ]
        judged = self.judge(commits)
        self.assertFalse(judged[-1]["ok"])
        report = check_tdd_commits.failure_report(judged, self.ex)
        self.assertIn("hotfix", report)
        for eid in TRAILER_IDS:
            self.assertIn(eid, judged[-1]["note"])

    def test_an_unknown_id_beside_a_valid_one_still_fails(self):
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["scripts/b.py"], "feat: b", claims=["refactor", "hotfix"]),
        ], self.ex)
        self.assertFalse(ok)

    def test_a_claim_never_covers_the_first_code_commit(self):
        ok, reason = check_tdd_commits.check_commits([
            code(["scripts/a.py"], "refactor: extract", claims=["refactor"]),
        ], self.ex)
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_a_deletion_never_covers_the_first_code_commit(self):
        ok, reason = check_tdd_commits.check_commits([
            code(["scripts/old.py"], "chore: drop", added={"scripts/old.py": 0}),
        ], self.ex)
        self.assertFalse(ok)
        self.assertEqual(reason, check_tdd_commits.FAILURE_MESSAGE)

    def test_adding_an_entry_needs_no_code_change(self):
        extra = self.ex + [{
            "id": "vendored", "match": "trailer",
            "reason": "A vendored copy of somebody else's file.",
            "critic_checks": "Every code path is a vendored copy.",
        }]
        ok, _ = check_tdd_commits.check_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["vendor/x.js"], "chore: vendor x", claims=["vendored"]),
        ], extra)
        self.assertTrue(ok)

    def test_every_branch_the_new_rule_passes_the_old_floor_passes(self):
        # A claim never covers the first code commit, so the new rule only
        # adds requirements.
        branches = [
            [commit(["tests/test_a.py"], "t"), code(["scripts/a.py"], "c"),
             code(["scripts/b.py"], "r", claims=["refactor"])],
            [commit(["docs/a.md"], "d"), commit(["tests/test_a.py"], "t"),
             code(["scripts/a.py"], "c"),
             code(["scripts/b.py"], "x", added={"scripts/b.py": 0})],
        ]
        for commits in branches:
            ok_new, _ = check_tdd_commits.check_commits(commits, self.ex)
            ok_old, _ = check_tdd_commits.check_floor(commits)
            self.assertTrue(ok_new)
            self.assertTrue(ok_old)

    def test_the_floor_is_todays_rule(self):
        commits = [
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green"),
            code(["scripts/b.py"], "feat: more"),
        ]
        self.assertEqual(check_tdd_commits.check_floor(commits)[0], True)
        self.assertEqual(
            check_tdd_commits.check_floor([code(["scripts/a.py"], "c",
                                                claims=["refactor"])]),
            (False, check_tdd_commits.FAILURE_MESSAGE),
        )


class FailureReportTest(unittest.TestCase):
    """A gate that says "no" without saying "or one of these" is the thing that
    produces disputes."""

    def setUp(self):
        self.ex = committed_exemptions()
        self.judged = check_tdd_commits.judge_commits([
            commit(["tests/test_a.py"], "test: RED"),
            code(["scripts/a.py"], "fix: green a", sha="a" * 40),
            code(["scripts/b.py"], "feat: green b", sha="b" * 40),
        ], self.ex)
        self.report = check_tdd_commits.failure_report(self.judged, self.ex)

    def test_names_the_failing_commit_and_the_previous_code_commit(self):
        self.assertIn("bbbbbbb", self.report)
        self.assertIn("feat: green b", self.report)
        self.assertIn("aaaaaaa", self.report)
        self.assertIn("fix: green a", self.report)

    def test_lists_every_trailer_exemption_as_the_exact_line(self):
        for entry in self.ex:
            if entry["match"] == "trailer":
                self.assertIn(f"TDD-Exempt: {entry['id']}", self.report)
                self.assertIn(entry["reason"], self.report)

    def test_says_deletion_is_detected_not_claimed(self):
        self.assertIn("deletion", self.report)
        self.assertIn("detected, not claimed", self.report)
        self.assertNotIn("TDD-Exempt: deletion", self.report)

    def test_a_first_commit_failure_says_since_the_branch_began(self):
        judged = check_tdd_commits.judge_commits([
            code(["scripts/a.py"], "fix: no test", sha="c" * 40),
        ], self.ex)
        report = check_tdd_commits.failure_report(judged, self.ex)
        self.assertIn("ccccccc", report)
        self.assertIn("since the branch began", report)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, report)


class ExemptionsFileTest(unittest.TestCase):
    """The committed list is checked on every pull request: a branch is judged
    by its merge base's list, so a break that slipped in would pass its own
    check and then make every later branch exit 2."""

    def test_the_committed_file_is_one_the_check_accepts(self):
        entries = committed_exemptions()
        self.assertEqual([e["id"] for e in entries],
                         ["deletion", "refactor", "config", "generated"])

    def test_each_entry_has_exactly_the_four_keys(self):
        raw = json.loads(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        for entry in raw["exemptions"]:
            self.assertEqual(set(entry),
                             {"id", "match", "reason", "critic_checks"})

    def test_deletion_is_the_one_detector_and_the_rest_are_claims(self):
        match = {e["id"]: e["match"] for e in committed_exemptions()}
        self.assertEqual(match, {"deletion": "deletion-only",
                                 "refactor": "trailer", "config": "trailer",
                                 "generated": "trailer"})

    def test_the_readme_names_the_cases_the_classifier_already_handles(self):
        readme = json.loads(EXEMPTIONS_PATH.read_text(encoding="utf-8"))["_readme"]
        for word in ("docs", "ops", "generated region", "test commit"):
            self.assertIn(word, readme)

    def test_shapes_the_check_refuses(self):
        good = {"id": "x", "match": "trailer", "reason": "r",
                "critic_checks": "c"}
        bad = {
            "not json": "{",
            "a list at the top": json.dumps([good]),
            "no exemptions key": json.dumps({"_readme": "r"}),
            "exemptions not a list": json.dumps({"exemptions": good}),
            "unknown match": json.dumps({"exemptions": [{**good, "match": "path"}]}),
            "missing key": json.dumps({"exemptions": [
                {k: v for k, v in good.items() if k != "critic_checks"}]}),
            "extra key": json.dumps({"exemptions": [{**good, "paths": ["a"]}]}),
            "empty reason": json.dumps({"exemptions": [{**good, "reason": " "}]}),
            "non-string id": json.dumps({"exemptions": [{**good, "id": 3}]}),
            "duplicate id": json.dumps({"exemptions": [good, good]}),
            "unknown top-level key": json.dumps({"exemptions": [good], "x": 1}),
        }
        for label, text in bad.items():
            with self.subTest(shape=label):
                with self.assertRaises(check_tdd_commits.ExemptionsError):
                    check_tdd_commits.parse_exemptions(text)
        self.assertEqual(
            check_tdd_commits.parse_exemptions(json.dumps({"exemptions": [good]})),
            [good],
        )


class PerChangeCliTest(GitRepoMixin, unittest.TestCase):
    """The new rule end to end, with the script run from this checkout — a
    repository other than the one under check, so it reads the list beside
    itself (the `.bureau-pipeline/` and shared-action case)."""

    def claim_commit(self, rel, msg, eid):
        self.write(rel, f"content for {msg}")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"{msg}\n\nTDD-Exempt: {eid}")

    def red_then_green(self, branch):
        self.git("checkout", "-q", "-b", branch)
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("scripts/widget.py", "fix: green")

    def test_prints_the_rule(self):
        self.red_then_green("agent/DRE-1-a")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.RULE, p.stdout)
        self.assertIn("test commit since the branch began", p.stdout)

    def test_a_second_code_commit_without_a_test_exits_1_naming_it(self):
        self.red_then_green("agent/DRE-1-b")
        self.add_commit("scripts/more.py", "feat: more behavior")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("feat: more behavior", p.stdout)
        self.assertIn("fix: green", p.stdout)
        for eid in TRAILER_IDS:
            self.assertIn(f"TDD-Exempt: {eid}", p.stdout)
        # The DRE-2694 remedy block still follows.
        self.assertIn("cannot", p.stdout.lower())

    def test_each_trailer_claim_passes_and_its_absence_fails(self):
        for eid in TRAILER_IDS:
            with self.subTest(exemption=eid):
                self.git("checkout", "-q", "main")
                self.red_then_green(f"agent/DRE-1-{eid}")
                self.claim_commit("Dockerfile", f"chore: {eid}", eid)
                p = self.run_check()
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn(f"claimed: {eid}", p.stdout)
                self.git("checkout", "-q", "main")
                self.red_then_green(f"agent/DRE-1-{eid}-bare")
                self.add_commit("Dockerfile", f"chore: {eid} unclaimed")
                p = self.run_check()
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertIn(f"chore: {eid} unclaimed", p.stdout)

    def test_a_deletion_passes_and_an_added_line_fails(self):
        self.write("scripts/old.py", "OLD = 1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: seed old")
        self.red_then_green("agent/DRE-1-del")
        self.git("rm", "-q", "scripts/old.py")
        self.git("commit", "-q", "-m", "chore: drop old")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("detected: deletion", p.stdout)

        self.git("checkout", "-q", "main")
        self.red_then_green("agent/DRE-1-del-plus")
        self.git("rm", "-q", "scripts/old.py")
        self.write("scripts/new.py", "NEW = 1\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: drop old, add new")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("chore: drop old, add new", p.stdout)

    def test_an_unknown_trailer_id_exits_1_naming_the_valid_ids(self):
        self.red_then_green("agent/DRE-1-unknown")
        self.claim_commit("scripts/x.py", "feat: x", "hotfix")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("hotfix", p.stdout)
        for eid in TRAILER_IDS:
            self.assertIn(eid, p.stdout)

    def test_the_only_code_commit_claiming_refactor_still_fails(self):
        self.git("checkout", "-q", "-b", "agent/DRE-1-only")
        self.claim_commit("scripts/x.py", "refactor: x", "refactor")
        p = self.run_check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_a_test_only_follow_up_needs_nothing(self):
        self.red_then_green("agent/DRE-1-follow")
        self.add_commit("tests/test_widget.py", "test: repair the assertion")
        p = self.run_check()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


def _copy_checker(dest: Path, exemptions_text: str | None):
    """The checker and its one import, copied into `dest/scripts/`, with the
    given list (or none) at `dest/config/tdd-exemptions.json`."""
    (dest / "scripts").mkdir(parents=True, exist_ok=True)
    for name in ("check_tdd_commits.py", "unfixable_checks.py"):
        (dest / "scripts" / name).write_text(
            (ROOT / "scripts" / name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    if exemptions_text is not None:
        (dest / "config").mkdir(parents=True, exist_ok=True)
        (dest / "config" / "tdd-exemptions.json").write_text(
            exemptions_text, encoding="utf-8")


def _with_entry(eid: str) -> str:
    raw = json.loads(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
    raw["exemptions"].append({
        "id": eid, "match": "trailer", "reason": "A branch's own exemption.",
        "critic_checks": "Nothing, which is the point of the fixture.",
    })
    return json.dumps(raw, indent=2)


class WhichListTest(GitRepoMixin, unittest.TestCase):
    """A branch cannot exempt itself. Run from inside the repository under
    check (bureau-pipeline's own `tdd` job) the list is read at the merge
    base; run from any other checkout it is the copy beside the script. One
    test decides it — the two repository roots — and no flag."""

    def seed(self, exemptions_text):
        """main carries the checker, and the list when one is given."""
        _copy_checker(self.repo, exemptions_text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: seed the checker")

    def run_in_repo(self, base="main", head="HEAD"):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PR_AUTHOR", "HEAD_REF", "GITHUB_HEAD_REF",
                            "GITHUB_EVENT_PATH")}
        return subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "check_tdd_commits.py"),
             base, head],
            cwd=self.repo, capture_output=True, text=True, env=env,
        )

    def merge_base_short(self):
        return subprocess.run(
            ["git", "merge-base", "main", "HEAD"], cwd=self.repo,
            capture_output=True, text=True, check=True,
        ).stdout.strip()[:7]

    def claim_commit(self, rel, msg, eid):
        self.write(rel, f"content for {msg}")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"{msg}\n\nTDD-Exempt: {eid}")

    def branch_adding_and_claiming(self):
        self.git("checkout", "-q", "-b", "agent/DRE-1-self-exempt")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        self.write("config/tdd-exemptions.json", _with_entry("hotfix"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: my own exemption")
        self.claim_commit("lib/more.py", "feat: more", "hotfix")

    def test_a_branch_that_adds_an_entry_and_claims_it_fails_in_repo(self):
        self.seed(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.branch_adding_and_claiming()
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("feat: more", p.stdout)

    def test_a_valid_claim_passes_in_repo(self):
        self.seed(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.git("checkout", "-q", "-b", "agent/DRE-1-ok")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        self.claim_commit("lib/more.py", "refactor: more", "refactor")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("claimed: refactor", p.stdout)

    def test_a_separate_checkout_reads_its_own_copy(self):
        # Standing in for `.bureau-pipeline/`: its own repository, whose list
        # carries an entry the repository under check has never seen.
        self.seed(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.branch_adding_and_claiming()
        with tempfile.TemporaryDirectory() as other:
            other = Path(other)
            subprocess.run(["git", "init", "-q"], cwd=other, check=True)
            _copy_checker(other, _with_entry("hotfix"))
            p = subprocess.run(
                [sys.executable, str(other / "scripts" / "check_tdd_commits.py"),
                 "main", "HEAD"],
                cwd=self.repo, capture_output=True, text=True,
            )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("claimed: hotfix", p.stdout)

    def test_a_separate_checkout_ignores_the_branch_s_own_list(self):
        # The same branch, the same edit, and a pipeline copy WITHOUT the
        # entry: the branch's edit buys nothing.
        self.seed(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.branch_adding_and_claiming()
        with tempfile.TemporaryDirectory() as other:
            other = Path(other)
            _copy_checker(other, EXEMPTIONS_PATH.read_text(encoding="utf-8"))
            p = subprocess.run(
                [sys.executable, str(other / "scripts" / "check_tdd_commits.py"),
                 "main", "HEAD"],
                cwd=self.repo, capture_output=True, text=True,
            )
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_a_missing_copy_beside_the_script_exits_2(self):
        self.git("checkout", "-q", "-b", "agent/DRE-1-x")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        with tempfile.TemporaryDirectory() as other:
            other = Path(other)
            _copy_checker(other, None)
            p = subprocess.run(
                [sys.executable, str(other / "scripts" / "check_tdd_commits.py"),
                 "main", "HEAD"],
                cwd=self.repo, capture_output=True, text=True,
            )
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_a_broken_copy_beside_the_script_exits_2(self):
        self.git("checkout", "-q", "-b", "agent/DRE-1-x")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        with tempfile.TemporaryDirectory() as other:
            other = Path(other)
            _copy_checker(other, '{"exemptions": [{"id": "x", "match": "path", '
                                 '"reason": "r", "critic_checks": "c"}]}')
            p = subprocess.run(
                [sys.executable, str(other / "scripts" / "check_tdd_commits.py"),
                 "main", "HEAD"],
                cwd=self.repo, capture_output=True, text=True,
            )
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    # --- a merge base that predates the list: the once-per-branch floor ----

    def test_no_list_at_the_merge_base_is_judged_by_the_old_floor(self):
        self.seed(None)
        self.git("checkout", "-q", "-b", "agent/DRE-1-old")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        self.add_commit("lib/more.py", "feat: more, no test between")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(self.merge_base_short(), p.stdout)
        self.assertIn("did not exist", p.stdout)
        self.assertIn("once-per-branch", p.stdout)

    def test_the_old_floor_honors_no_claim_on_the_first_code_commit(self):
        self.seed(None)
        self.git("checkout", "-q", "-b", "agent/DRE-1-old-claim")
        self.claim_commit("lib/widget.py", "refactor: no test", "refactor")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)

    def test_the_branch_adding_the_list_is_still_judged_by_the_old_floor(self):
        # This card's own pull request: the list arrives on the branch, so
        # the merge base has none.
        self.seed(None)
        self.git("checkout", "-q", "-b", "agent/DRE-1-adds-list")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.write("config/tdd-exemptions.json",
                   EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.add_commit("lib/widget.py", "fix: green, with the list")
        self.add_commit("lib/more.py", "feat: more")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("did not exist", p.stdout)

    def test_an_unreadable_list_at_the_merge_base_exits_2(self):
        self.seed("{not json")
        self.git("checkout", "-q", "-b", "agent/DRE-1-x")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_an_unknown_match_at_the_merge_base_exits_2(self):
        self.seed('{"exemptions": [{"id": "x", "match": "path", '
                  '"reason": "r", "critic_checks": "c"}]}')
        self.git("checkout", "-q", "-b", "agent/DRE-1-x")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_a_merge_base_git_cannot_compute_exits_2(self):
        self.seed(EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.git("checkout", "-q", "-b", "agent/DRE-1-x")
        self.add_commit("tests/test_widget.py", "test: RED")
        p = self.run_in_repo(base="no-such-ref")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_merging_main_in_moves_the_branch_onto_the_new_rule(self):
        self.seed(None)
        self.git("checkout", "-q", "-b", "agent/DRE-1-moves")
        self.add_commit("tests/test_widget.py", "test: RED")
        self.add_commit("lib/widget.py", "fix: green")
        self.add_commit("lib/more.py", "feat: more, no test between")
        self.git("checkout", "-q", "main")
        self.write("config/tdd-exemptions.json",
                   EXEMPTIONS_PATH.read_text(encoding="utf-8"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: the list lands")
        self.git("checkout", "-q", "agent/DRE-1-moves")
        self.git("merge", "-q", "--no-edit", "main")
        p = self.run_in_repo()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("feat: more, no test between", p.stdout)


def _norm(text: str) -> str:
    return " ".join(text.split())


class TheRuleIsStatedOnceEverywhereTest(unittest.TestCase):
    """Every place that restated the once-per-branch rule now states the new
    one — otherwise the gap between two floors comes straight back."""

    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_the_standard_carries_the_rule_word_for_word(self):
        self.assertIn(_norm(check_tdd_commits.RULE),
                      _norm(self.read("standards/engineering.md")))

    def test_the_critic_defers_to_the_check_and_reads_claims(self):
        brief = _norm(self.read("briefs/critic.md"))
        self.assertIn("exit code", brief)
        self.assertIn("critic_checks", brief)
        self.assertIn("claimed:", brief)
        self.assertIn(check_tdd_commits.EXEMPTIONS_FILE, brief)

    def test_every_build_prompt_copy_states_the_rule_and_the_trailer(self):
        wf = yaml.safe_load(self.read(".github/workflows/agent-task.yml"))
        prompts = [
            (step.get("with") or {}).get("prompt", "")
            for job in wf["jobs"].values() for step in job.get("steps") or []
            if "anthropics/claude-code-action" in (step.get("uses") or "")
        ]
        prompts = [p for p in prompts if "COMMIT-ORDER SELF-CHECK" in p]
        # Three rate-limit attempts and two early-stop continuations (DRE-9619).
        self.assertEqual(len(prompts), 5)
        for prompt in prompts:
            text = _norm(prompt)
            self.assertIn("since the previous code commit", text)
            self.assertIn("TDD-Exempt:", text)
            self.assertNotIn("comes before your first code commit", text)

    def test_the_unfixable_registry_states_the_new_rule(self):
        import unfixable_checks
        entry = unfixable_checks.match(unfixable_checks.TDD_CHECK_NAME)
        self.assertIn("previous code commit", entry.what)
        self.assertNotIn("before the first commit that changes", entry.what)

    def test_the_action_states_the_new_rule(self):
        text = self.read(".github/actions/tdd-commit-check/action.yml")
        action = yaml.safe_load(text)
        self.assertIn("previous code commit", _norm(action["description"]))
        header = text.split("\nname:", 1)[0]
        self.assertIn("previous code commit", _norm(header))

    def test_the_readme_section_states_the_new_rule(self):
        readme = self.read("README.md")
        section = readme.split("### `tdd-commit-check`", 1)[1].split("\n### ", 1)[0]
        self.assertIn("previous code commit", _norm(section))
        self.assertIn("TDD-Exempt:", section)
        self.assertIn(check_tdd_commits.EXEMPTIONS_FILE, section)

    def test_the_config_readme_lists_the_file(self):
        self.assertIn("tdd-exemptions.json", self.read("config/README.md"))

    def test_the_fix_prompt_commits_its_test_before_its_code(self):
        # Measured before shipping: bureau-pipeline #1064 and #1041 both
        # newly fail the per-change rule on the fix loop's one
        # "address review findings" commit carrying test and code together.
        # The fix agent cannot reorder a pushed commit, so the prompt has to
        # split them before the push or every such round strands its PR.
        wf = yaml.safe_load(self.read(".github/workflows/agent-fix.yml"))
        prompts = [
            (step.get("with") or {}).get("prompt", "")
            for job in wf["jobs"].values() for step in job.get("steps") or []
            if "anthropics/claude-code-action" in (step.get("uses") or "")
        ]
        prompts = [p for p in prompts if "address review" in p]
        self.assertTrue(prompts)
        for prompt in prompts:
            text = _norm(prompt)
            self.assertIn("since the previous code commit", text)
            self.assertRegex(text, r"test\(\$\{\{ steps\.pr\.outputs\.card \}\}\): RED")
            self.assertIn("TDD-Exempt:", text)


if __name__ == "__main__":
    unittest.main()
