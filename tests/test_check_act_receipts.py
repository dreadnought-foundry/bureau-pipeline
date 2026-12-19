"""RED-first tests: the completeness guard (DRE-2826).

Wrapping today's receipt sites is true for one day. `scripts/check_act_receipts.py`
is what makes it stay true: every call in `scripts/` or `.github/workflows/`
that writes a comment, and whose body is not composed through
`pipeline_act.receipt()`, fails CI.

"Every call" is the whole difficulty, and it has cost two review rounds. The
guard was built from the three `gh` forms the card names, and each widening
since found the same class of gap one layer further out:

  * a CARD comment never touches `gh` at all — `linear_ops.cmd_comment` posts
    straight to the Linear GraphQL API, and eight of the ten `reconcile.py`
    sites this epic converts go that way. Leaving it out made the guard pass on
    a hand-reverted `flag_stranded()`. `TestACardCommentIsAReceiptSite` says so.
  * the SAME write from SHELL — `python3 …/linear_ops.py comment "$CARD"` — is
    how the workflow side posts, forty-odd times across seven files, and none
    of them were sites. `TestAShellCardCommentIsAReceiptSite` says so.
  * `scripts/gate_note.py` and the `gh api --method POST …/comments` underneath
    it are a third mechanism, and the merge gate's hand-off to a human takes
    it. `TestTheOtherPRCommentMechanismsAreReceiptSites` says so.

The lesson each of those encodes: "0 problem(s)" is evidence about the SCANNER
until a test proves the scanner can see the form.

WHAT THESE TESTS PIN, and what they deliberately do not.

They do NOT assert "the shipped tree is clean" and stop there — a guard that
finds nothing is indistinguishable from a guard that looks at nothing. Every
test below builds a small tree with a receipt site in it and asserts the guard's
answer changes with the tree: an unwrapped site is found, a composed one is not,
a declaration that no longer matches a site is found, and a declaration that
matches a site which now composes is found too.

The last one is the anti-mute rule. An excuse block is only worth having if it
cannot become the place things go to be forgotten: a declaration must match
exactly one real site, carry a reason, and disappear the moment the site it
excused starts composing.

Run: cd bureau-pipeline && python3 -m pytest tests/test_check_act_receipts.py -v
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import check_act_receipts as guard  # noqa: E402
import pipeline_act  # noqa: E402

CONFIG = ROOT / "config" / "pipeline-acts.json"
AN_ACT = "fix-attempt-landed"

# The kind that composes no receipt at all (DRE-3389). A progress act says the
# ordinary work is still moving — the ⏳ heartbeat the build agent already
# posts, the review run, the gate's re-check — so there is no body for the one
# writer to compose and no tag for anything to suppress on.
_PROGRESS = "progress"


def _tree(tmp_path: Path, *, workflow: str = "", script: str = "") -> str:
    """A miniature repo: one workflow, one script. The guard reads a root, so
    a scenario is a directory rather than an edit to the real tree."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (tmp_path / "scripts").mkdir(parents=True, exist_ok=True)
    if workflow:
        (tmp_path / ".github" / "workflows" / "thing.yml").write_text(
            workflow, encoding="utf-8")
    if script:
        (tmp_path / "scripts" / "thing.py").write_text(script, encoding="utf-8")
    return str(tmp_path)


def _without_docstrings(source: str) -> str:
    """A module's lines with every line of a bare string statement — a
    docstring, or a string standing alone as prose — emptied. Coarser than the
    guard's own reading, which blanks by column, so the two are not one
    implementation checked against itself."""
    lines = source.split("\n")
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            for index in range(node.lineno - 1, node.end_lineno):
                lines[index] = ""
    return "\n".join(lines)


def _doc(unconverted=()) -> dict:
    doc = json.loads(CONFIG.read_text(encoding="utf-8"))
    doc["unconverted"] = list(unconverted)
    return doc


# --------------------------------------------------------------------------- #
# 1. an unwrapped site is FOUND — in shell and in python                       #
# --------------------------------------------------------------------------- #


class TestAnUnwrappedSiteIsFound:
    def test_a_new_shell_receipt_fails(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          gh pr comment "$PR" --repo "$REPO" --body "🚑 a new recovery, in a hurry"
""")
        found = guard.problems(_doc(), root)
        assert any("thing.yml" in p for p in found), (
            "a receipt added with no trailer is the whole failure this guard "
            "exists for"
        )

    def test_a_new_python_receipt_fails(self, tmp_path):
        root = _tree(tmp_path, script='''
import subprocess


def announce(number, body):
    subprocess.run(["gh", "pr", "comment", str(number), "--body", body])
''')
        assert any("thing.py" in p for p in guard.problems(_doc(), root))

    def test_a_new_post_pr_note_caller_fails(self, tmp_path):
        root = _tree(tmp_path, script='''
def _post_pr_note(number, body):
    pass


def announce(pr):
    _post_pr_note(pr["number"], "🚑 a new recovery, in a hurry")
''')
        found = guard.problems(_doc(), root)
        assert len([p for p in found if "thing.py" in p]) == 1, (
            "the seam's own `gh pr comment` is not a second site — it takes a "
            "body it cannot know the meaning of, and its callers are the sites"
        )

    def test_a_comment_about_a_poster_is_not_a_receipt_site(self, tmp_path):
        """Both files in the corpus talk ABOUT these calls — this guard's own
        CI step does. Reading the documentation as a site makes the guard
        unrunnable, and the first fix anyone reaches for is deleting the
        sentence rather than the finding."""
        root = _tree(tmp_path, workflow="""
# Every `gh pr comment` in this repo composes through the one writer.
jobs:
  x:
    steps:
      - run: |
          # a gh pr comment would go here, but does not
          echo nothing
""")
        assert guard.sites(root) == []

    def test_a_hash_inside_quotes_does_not_hide_a_site(self, tmp_path):
        """The other direction, and the one that would be exploitable: `#` only
        opens a comment when it starts a word outside quotes."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          echo "PR #$PR" && gh pr comment "$PR" --body "🚑 a new recovery"
""")
        assert len(guard.sites(root)) == 1

    def test_a_gh_pr_listing_is_not_a_receipt_site(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          gh pr list --repo "$REPO" --json comments
""")
        assert guard.sites(root) == []


class TestACardCommentIsAReceiptSite:
    """The pathway the `gh` forms cannot see, and the majority of the corpus.

    `linear_ops.cmd_comment` posts to the Linear GraphQL API — no `gh`, no
    `_post_pr_note`, no argv to pattern-match. A guard that misses it reports
    "0 problem(s)" on a `reconcile.py` whose stranded-card receipt has been
    hand-reverted to a raw f-string, which is precisely the regression the
    guard exists to catch.
    """

    def test_an_unwrapped_card_comment_is_found(self, tmp_path):
        root = _tree(tmp_path, script='''
import linear_ops


def announce(ident):
    linear_ops.cmd_comment(ident, "🚑 a new recovery, in a hurry")
''')
        found = guard.problems(_doc(), root)
        assert any("thing.py" in p for p in found), (
            "a card comment is how most of these receipts are posted — a guard "
            "blind to it is false on the day it merges"
        )

    def test_the_module_alias_does_not_hide_a_site(self, tmp_path):
        """Callers spell the import three ways (`linear_ops`, `lops`, and the
        bare name inside linear_ops itself). It is the same write each time."""
        root = _tree(tmp_path, script='''
import linear_ops as lops


def announce(ident):
    lops.cmd_comment(ident, "🚑 one")


def announce_again(ident):
    cmd_comment(ident, "🚑 two")
''')
        assert len(guard.sites(root)) == 2

    def test_the_posters_own_body_is_not_a_second_site(self, tmp_path):
        """`cmd_comment` is a seam: it takes a body it cannot know the meaning
        of. Its callers are the sites, so its definition is not scanned."""
        root = _tree(tmp_path, script='''
def cmd_comment(identifier, body, *flags):
    gql(identifier, body)


def announce(ident):
    cmd_comment(ident, "🚑 a new recovery, in a hurry")
''')
        assert len([s for s in guard.sites(root)]) == 1

    def test_a_composed_card_comment_passes(self, tmp_path):
        root = _tree(tmp_path, script=f'''
import linear_ops
import pipeline_act


def announce(ident):
    linear_ops.cmd_comment(ident, pipeline_act.receipt("{AN_ACT}", "🔧 a body"))
''')
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]

    def test_the_act_flag_composes_a_card_comment(self, tmp_path):
        """`cmd_comment(ident, body, *flags)` takes the same `--act=` the CLI
        seam does — the Python mirror of the shell form."""
        root = _tree(tmp_path, script=f'''
import linear_ops


def announce(ident, body):
    linear_ops.cmd_comment(ident, body, "--act={AN_ACT}")
''')
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]

    def test_an_act_flag_naming_an_undeclared_act_fails(self, tmp_path):
        root = _tree(tmp_path, script='''
import linear_ops


def announce(ident, body):
    linear_ops.cmd_comment(ident, body, "--act=no-such-act")
''')
        assert any("no-such-act" in p for p in guard.problems(_doc(), root))

    def test_reverting_a_converted_card_site_would_fail_ci(self, tmp_path):
        """The critic's reproduction, as a test rather than a hand-run.

        `flag_stranded()` posts `card-stranded` through `cmd_comment`. Take the
        wrapper off and the guard has to say so — the shipped tree stays clean
        only because the wrapper is there."""
        composed = f'''
import linear_ops
import pipeline_act

WATCHDOG_TAG = "card-stranded"


def flag_stranded(ident, reason):
    linear_ops.cmd_comment(ident, pipeline_act.receipt(
        "card-stranded", f"🚨 {{WATCHDOG_TAG}}: {{reason}}"))
'''
        reverted = composed.replace(
            'pipeline_act.receipt(\n        "card-stranded", '
            'f"🚨 {WATCHDOG_TAG}: {reason}"))',
            'f"🚨 {WATCHDOG_TAG}: {reason}")',
        )
        assert reverted != composed, "the revert did not apply"
        assert guard.problems(_doc(), _tree(tmp_path, script=composed)) == []
        assert any("thing.py" in p for p in
                   guard.problems(_doc(), _tree(tmp_path, script=reverted)))


class TestAShellCardCommentIsAReceiptSite:
    """The same write, one layer further out — and the one that survived.

    `TestACardCommentIsAReceiptSite` above closed the PYTHON form. The
    IDENTICAL write reaches the IDENTICAL `cmd_comment()` GraphQL call from
    SHELL, `python3 …/linear_ops.py comment "$CARD" "$BODY"`, and that is how
    most of the workflow side posts: forty-odd calls across seven workflow
    files. A scanner that reads only `gh pr comment` in a `.yml` sees none of
    them.

    This module's own docstring says it exists to catch "a recovery added in a
    hurry". Added in THIS form it was invisible, and "0 problem(s)" meant only
    that the guard was not looking (DRE-2826 review, round 1).
    """

    def test_a_bare_shell_card_comment_is_found(self, tmp_path):
        """The reviewer's reproduction, as a test rather than a hand-run."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \\
            "🚑 a brand new recovery, in a hurry, no trailer at all"
""")
        found = guard.problems(_doc(), root)
        assert any("thing.yml" in p for p in found), (
            "the CLI seam reaches the same GraphQL write the Python form does "
            "— a guard blind to it is blind to most of the workflow side"
        )

    def test_the_act_flag_composes_a_shell_card_comment(self, tmp_path):
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/linear_ops.py comment "$CARD" "$MSG" --act={AN_ACT}
""")
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]

    def test_an_act_flag_built_into_a_variable_composes_it_too(self, tmp_path):
        """`agent-fix.yml` assembles the flag in the branch that owns the act
        and passes it positionally. Reading only the call line would report the
        converted site as unconverted and push someone to declare it."""
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          if [ "$MODE" = "conflict" ]; then
            ACT_FLAG="--act={AN_ACT}"
          fi
          python3 scripts/linear_ops.py comment "$CARD" "$MSG" $ACT_FLAG || true
""")
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]

    def test_a_flag_assigned_AFTER_the_post_does_not_compose_it(self, tmp_path):
        """Same order rule the `--body-file` form already obeys: a variable set
        below the call is not what the call passed."""
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/linear_ops.py comment "$CARD" "$MSG" $ACT_FLAG
          ACT_FLAG="--act={AN_ACT}"
""")
        assert any("thing.yml" in p for p in guard.problems(_doc(), root))

    def test_another_linear_ops_subcommand_is_not_a_receipt_site(self, tmp_path):
        """`linear_ops.py` is the pipeline's whole card CLI — labels, states,
        counts. Only `comment` writes a receipt, and reading the rest as sites
        would demand a trailer on a state transition."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/linear_ops.py add-label "$CARD" needs-human
          python3 scripts/linear_ops.py advance "$CARD" "In Review" "Todo"
          python3 scripts/linear_ops.py count-comments "$CARD" "$KEY"
""")
        assert guard.sites(root) == []

    def test_prose_about_the_cli_is_not_a_receipt_site(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          # python3 scripts/linear_ops.py comment "$CARD" "$MSG" would go here
          echo nothing
""")
        assert guard.sites(root) == []


class TestTheOtherPRCommentMechanismsAreReceiptSites:
    """Two more ways this repo writes a PR comment, neither of them `gh pr
    comment`.

    `scripts/gate_note.py` is the merge gate's post-exactly-once writer
    (DRE-2508) — invoked from shell with a `--body-file`, and the pathway the
    "waiting for human merge" hold takes. Underneath it posts through
    `gh api --method POST …/issues/<pr>/comments`, a third form the literal
    `gh pr comment` match never sees. Both are act-shaped surfaces, so both are
    sites (DRE-2826 review, round 1).
    """

    def test_a_gate_note_post_is_found(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          printf '%s\\n' "⏸️ waiting for a human" > /tmp/note.md
          python3 scripts/gate_note.py --repo "$REPO" --pr "$PR" \\
            --author "$QA_LOGIN" --marker "$MARK" --body-file /tmp/note.md
""")
        assert any("thing.yml" in p for p in guard.problems(_doc(), root))

    def test_a_gate_note_post_composed_through_the_receipt_cli_passes(self, tmp_path):
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/pipeline_act.py receipt {AN_ACT} \\
            --body "⏸️ waiting for a human" --out /tmp/note.md
          python3 scripts/gate_note.py --repo "$REPO" --pr "$PR" \\
            --author "$QA_LOGIN" --marker "$MARK" --body-file /tmp/note.md
""")
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]

    def test_naming_the_script_in_a_path_list_is_not_an_invocation(self, tmp_path):
        """`harness.yml` lists it as a trigger path. A guard that reads a
        `paths:` entry as a receipt site is a guard nobody keeps."""
        root = _tree(tmp_path, workflow="""
on:
  pull_request:
    paths:
      - "scripts/gate_note.py"
""")
        assert guard.sites(root) == []

    def test_a_gh_api_comment_post_is_found(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          gh api --method POST \\
            "repos/$REPO/issues/$PR/comments" \\
            -f body="🚑 a brand new recovery, in a hurry"
""")
        assert any("thing.yml" in p for p in guard.problems(_doc(), root))

    def test_a_gh_api_post_to_another_endpoint_is_not_a_site(self, tmp_path):
        """`promote-channel.yml` POSTs a git ref. Only the comments endpoint
        writes a receipt."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          gh api --method POST \\
            "repos/$REPO/git/refs" \\
            -f ref="refs/tags/stable" -f sha="$CANDIDATE"
""")
        assert guard.sites(root) == []

    def test_a_create_comment_caller_is_found(self, tmp_path):
        root = _tree(tmp_path, script='''
def create_comment(body):
    pass


def announce(api):
    api.create_comment("🚑 a brand new recovery, in a hurry")
''')
        found = guard.problems(_doc(), root)
        assert len([p for p in found if "thing.py" in p]) == 1, (
            "the writer's own `gh api` call is not a second site — it takes a "
            "body it cannot know the meaning of, exactly as `_post_pr_note` does"
        )

    def test_a_composed_create_comment_passes(self, tmp_path):
        """Its body is its FIRST argument, not its second. Reading the poster
        arity wrong would report a composed call as raw and push the next
        author to declare a site that is already fine."""
        root = _tree(tmp_path, script=f'''
import pipeline_act


def announce(api):
    api.create_comment(pipeline_act.receipt("{AN_ACT}", "⏸️ a body"))
''')
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]


# --------------------------------------------------------------------------- #
# 2. a composed site is NOT found                                              #
# --------------------------------------------------------------------------- #


class TestAComposedSiteIsAccepted:
    def test_shell_composed_through_the_receipt_cli_passes(self, tmp_path):
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/pipeline_act.py receipt {AN_ACT} \\
            --body "🔧 a body" --out /tmp/act.md
          gh pr comment "$PR" --repo "$REPO" --body-file /tmp/act.md
""")
        assert guard.problems(_doc(), root) == []
        assert [s.composed_as for s in guard.sites(root)] == [AN_ACT]

    def test_shell_reading_a_file_nothing_composed_fails(self, tmp_path):
        """`--body-file` is not itself proof. The file has to be the one the
        writer produced, or the guard passes on any temp path at all."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          gh pr comment "$PR" --repo "$REPO" --body-file /tmp/somebody-elses.md
""")
        assert any("thing.yml" in p for p in guard.problems(_doc(), root))

    def test_shell_composing_AFTER_the_post_fails(self, tmp_path):
        """Order matters: a file written after the post is last run's file."""
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          gh pr comment "$PR" --repo "$REPO" --body-file /tmp/act.md
          python3 scripts/pipeline_act.py receipt {AN_ACT} \\
            --body "🔧 a body" --out /tmp/act.md
""")
        assert any("thing.yml" in p for p in guard.problems(_doc(), root))

    def test_python_composed_inline_passes(self, tmp_path):
        root = _tree(tmp_path, script=f'''
import subprocess

import pipeline_act


def announce(number):
    subprocess.run(["gh", "pr", "comment", str(number), "--body",
                    pipeline_act.receipt("{AN_ACT}", "🔧 a body")])
''')
        assert guard.problems(_doc(), root) == []

    def test_python_composed_through_a_local_passes(self, tmp_path):
        root = _tree(tmp_path, script=f'''
import subprocess

import pipeline_act


def announce(number):
    body = pipeline_act.receipt("{AN_ACT}", "🔧 a body")
    subprocess.run(["gh", "pr", "comment", str(number), "--body", body])
''')
        assert guard.problems(_doc(), root) == []

    def test_composing_an_act_the_registry_does_not_declare_fails(self, tmp_path):
        root = _tree(tmp_path, script='''
import subprocess

import pipeline_act


def announce(number):
    subprocess.run(["gh", "pr", "comment", str(number), "--body",
                    pipeline_act.receipt("no-such-act", "🔧 a body")])
''')
        assert any("no-such-act" in p for p in guard.problems(_doc(), root))

    def test_an_act_flag_naming_an_undeclared_act_fails(self, tmp_path):
        """A typo in `--act=` on a workflow line does not fail a test — it
        fails a live run, at the write, after the work is done."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/linear_ops.py comment "$CARD" "$MSG" --act=no-such-act
""")
        assert any("no-such-act" in p for p in guard.problems(_doc(), root))

    def test_an_act_flag_BUILT_into_a_variable_is_read_too(self, tmp_path):
        """A branch that chooses between an act and no act assembles the flag
        a few lines above the call — `agent-fix.yml` does exactly this. Reading
        only the call line leaves that name unchecked, and it dies at the write
        in a live run just the same."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          ACT_FLAG=""
          if [ "$MODE" = "conflict" ]; then
            ACT_FLAG="--act=no-such-act"
          fi
          python3 scripts/linear_ops.py comment "$CARD" "$MSG" $ACT_FLAG
""")
        assert any("no-such-act" in p for p in guard.problems(_doc(), root))

    def test_prose_about_the_flag_is_not_read_as_one(self, tmp_path):
        """The other direction. Both files in the corpus talk about `--act=`;
        the assignment form is anchored so a comment cannot match it."""
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          # pass --act=no-such-act here once the registry declares it
          echo nothing
""")
        assert guard.problems(_doc(), root) == []


# --------------------------------------------------------------------------- #
# 3. the excuse block cannot become a mute button                              #
# --------------------------------------------------------------------------- #


UNWRAPPED_WORKFLOW = """
jobs:
  x:
    steps:
      - run: |
          gh pr comment "$PR" --repo "$REPO" --body "🚑 a deliberate non-act"
"""


class TestTheDeclarationIsCheckedTooo:
    def test_a_declared_site_produces_no_finding(self, tmp_path):
        root = _tree(tmp_path, workflow=UNWRAPPED_WORKFLOW)
        doc = _doc([{
            "file": ".github/workflows/thing.yml",
            "anchor": "🚑 a deliberate non-act",
            "why": "it is a judgement about the work, not something the "
                   "pipeline did on its own",
        }])
        assert guard.problems(doc, root) == []

    def test_a_declaration_matching_no_site_fails(self, tmp_path):
        """The rot case. The site was moved or reworded and the excuse outlived
        it — from then on the block describes a tree nobody has."""
        root = _tree(tmp_path, workflow=UNWRAPPED_WORKFLOW)
        doc = _doc([{
            "file": ".github/workflows/thing.yml",
            "anchor": "wording this file has never carried",
            "why": "a reason",
        }])
        assert any("matches 0 receipt site" in p for p in guard.problems(doc, root))

    def test_a_declaration_matching_two_sites_fails(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          gh pr comment "$PR" --repo "$REPO" --body "🚑 one"
          gh pr comment "$PR" --repo "$REPO" --body "🚑 two"
""")
        doc = _doc([{
            "file": ".github/workflows/thing.yml",
            "anchor": "gh pr comment",
            "why": "a reason",
        }])
        assert any("matches 2 receipt site" in p for p in guard.problems(doc, root))

    def test_a_step_tells_apart_two_identical_postings(self, tmp_path):
        """The coordinate a lookback window cannot supply.

        `plan.yml` runs the plan critic three times and posts its note the same
        way each time — byte-identical for ten lines back, because the lines
        above are the same `--note-file` flags. What tells them apart is the
        STEP, so a declaration may name one and then only has to be unique
        inside it.
        """
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - name: First critic — round 1 decision
        run: |
          python3 scripts/linear_ops.py comment "$EPIC" "$(cat /tmp/note.md)"
      - name: Second critic — decision
        run: |
          python3 scripts/linear_ops.py comment "$EPIC" "$(cat /tmp/note.md)"
""")
        assert [s.step for s in guard.sites(root)] == [
            "First critic — round 1 decision", "Second critic — decision"]
        stepless = _doc([{
            "file": ".github/workflows/thing.yml",
            "anchor": "/tmp/note.md",
            "why": "a reason",
        }])
        assert any("matches 2 receipt site" in p
                   for p in guard.problems(stepless, root)), (
            "without the step the anchor covers both — the anti-mute rule, "
            "working exactly as it should"
        )
        both = _doc([
            {"file": ".github/workflows/thing.yml", "step": step,
             "anchor": "/tmp/note.md", "why": "a reason"}
            for step in ("First critic — round 1 decision",
                         "Second critic — decision")
        ])
        assert guard.problems(both, root) == []

    def test_a_step_that_names_no_step_matches_nothing(self, tmp_path):
        """A step is checked as hard as an anchor: renaming the step rots the
        declaration, and the rot is a finding rather than a silent pass."""
        root = _tree(tmp_path, workflow=UNWRAPPED_WORKFLOW)
        doc = _doc([{
            "file": ".github/workflows/thing.yml",
            "step": "a step this file has never had",
            "anchor": "🚑 a deliberate non-act",
            "why": "a reason",
        }])
        assert any("matches 0 receipt site" in p for p in guard.problems(doc, root))

    def test_a_declaration_without_a_reason_fails(self, tmp_path):
        root = _tree(tmp_path, workflow=UNWRAPPED_WORKFLOW)
        doc = _doc([{
            "file": ".github/workflows/thing.yml",
            "anchor": "🚑 a deliberate non-act",
            "why": "  ",
        }])
        assert any("no reason" in p for p in guard.problems(doc, root))

    def test_a_declaration_over_a_site_that_now_composes_fails(self, tmp_path):
        """The other half of the anti-mute rule. Once a site is wrapped its
        excuse has to go, or the block keeps a row that would silently cover
        the site if it ever regressed."""
        root = _tree(tmp_path, workflow=f"""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/pipeline_act.py receipt {AN_ACT} \\
            --body "🚑 a deliberate non-act" --out /tmp/act.md
          gh pr comment "$PR" --repo "$REPO" --body-file /tmp/act.md
""")
        doc = _doc([{
            "file": ".github/workflows/thing.yml",
            "anchor": "--body-file /tmp/act.md",
            "why": "a reason",
        }])
        assert any("now hides a site that is fine" in p
                   for p in guard.problems(doc, root))


# --------------------------------------------------------------------------- #
# 3b. what ends a pending act's exemption — code, and the whole name           #
# --------------------------------------------------------------------------- #

# A posting file: one raw `gh pr comment`, so the guard counts the file as one
# that writes comments and reads its text for the exemption.
_A_POSTER = '''
import subprocess


def announce(number, body):
    subprocess.run(["gh", "pr", "comment", str(number), "--body", body])
'''


class TestAPendingActIsEndedByCodeNotProse:
    """`pending_acts` exempts an act while no posting file spells it. A
    docstring is prose and posts nothing: one in a posting module once ended
    `self-answer`'s exemption with no poster anywhere, and left a declared act
    that nothing composes (DRE-10079, after DRE-10165's
    `scripts/infra_question.py` landed on `main`)."""

    def test_a_docstring_does_not_end_the_exemption(self, tmp_path):
        root = _tree(tmp_path, script='"""A module about the self-answer."""\n'
                     + _A_POSTER.replace(
                         "def announce(number, body):\n",
                         "def announce(number, body):\n"
                         '    """Never the self-answer-taken receipt."""\n'))
        assert "self-answer" in guard.pending_acts(_doc(), root)

    def test_a_bare_string_statement_does_not_end_the_exemption(self, tmp_path):
        root = _tree(tmp_path, script=_A_POSTER + '\n"the self-answer, as prose"\n')
        assert "self-answer" in guard.pending_acts(_doc(), root)

    def test_the_docstring_of_a_poster_in_the_shipped_tree_does_not_end_it(self):
        """The case that broke: `scripts/infra_question.py` posts comments and
        its docstring names DRE-9959's self-answer. Nothing posts the act."""
        source = (ROOT / "scripts" / "infra_question.py").read_text(encoding="utf-8")
        assert "self-answer" in source
        assert "scripts/infra_question.py" in {s.path for s in guard.sites()}
        # DRE-10082 landed the act's poster, so the shipped tree no longer
        # exempts it; the file's own prose still spells nothing.
        assert not guard._spells("self-answer", guard._without_prose(source))

    def test_a_comment_still_ends_the_exemption(self, tmp_path):
        """A `#` comment counts. `reconcile.py` posts `epic-queue-started` and
        `epic-start-redispatched` through `epic_cap`'s constants, and the
        comment beside each posting call is where that file spells them;
        reading comments as prose would exempt two acts that are posted."""
        root = _tree(tmp_path, script="# posts the self-answer\n" + _A_POSTER)
        assert "self-answer" not in guard.pending_acts(_doc(), root)

    def test_the_two_acts_posted_through_constants_are_not_exempt(self):
        pending = guard.pending_acts()
        assert "epic-queue-started" not in pending
        assert "epic-start-redispatched" not in pending

    def test_a_string_in_code_ends_the_exemption(self, tmp_path):
        root = _tree(tmp_path, script='ACT = "self-answer"\n' + _A_POSTER)
        assert "self-answer" not in guard.pending_acts(_doc(), root)

    def test_the_tag_in_code_ends_the_exemption(self, tmp_path):
        root = _tree(tmp_path, script='TRAILER = "tag: self-answer-taken"\n'
                     + _A_POSTER)
        assert "self-answer" not in guard.pending_acts(_doc(), root)

    def test_an_f_string_part_ends_the_exemption(self, tmp_path):
        root = _tree(tmp_path, script='LABEL = f"{1}: self-answer"\n' + _A_POSTER)
        assert "self-answer" not in guard.pending_acts(_doc(), root)

    def test_a_longer_act_name_does_not_end_the_shorter_ones(self, tmp_path):
        """`mandate-intake` is a prefix of `mandate-intake-replay`. The poster
        of the replay spells only its own name, and ends only its own
        exemption."""
        root = _tree(tmp_path, script='ACT = "mandate-intake-replay"\n' + _A_POSTER)
        pending = guard.pending_acts(_doc(), root)
        assert "mandate-intake-replay" not in pending
        assert "mandate-intake" in pending

    def test_a_shell_poster_that_spells_the_name_ends_it(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/pipeline_act.py receipt self-answer "x" --out /tmp/a.md
          gh pr comment "$PR" --body-file /tmp/a.md
""")
        assert "self-answer" not in guard.pending_acts(_doc(), root)

    def test_a_shell_line_whose_name_is_a_longer_ones_prefix_keeps_it(self, tmp_path):
        root = _tree(tmp_path, workflow="""
jobs:
  x:
    steps:
      - run: |
          python3 scripts/pipeline_act.py receipt mandate-cancel-tally "x" --out /tmp/a.md
          gh pr comment "$PR" --body-file /tmp/a.md
""")
        pending = guard.pending_acts(_doc(), root)
        assert "mandate-cancel-tally" not in pending
        assert "mandate-cancel" in pending


# --------------------------------------------------------------------------- #
# 4. the shipped tree, and the wiring                                          #
# --------------------------------------------------------------------------- #


class TestTheShippedTree:
    def test_the_shipped_tree_is_clean(self):
        assert guard.problems() == []

    def test_the_check_exits_zero(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_act_receipts.py")],
            capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        assert r.returncode == 0, r.stdout + r.stderr

    def test_every_declared_act_emitted_from_the_corpus_has_a_composed_site(self):
        """The registry says where each act is emitted; the guard says which
        sites compose. An act declared as emitted from a poster call that no
        site composes would pass both checks separately and neither together."""
        composed = {s.composed_as for s in guard.sites() if s.composed_as}
        for name in pipeline_act.acts():
            emits = pipeline_act.record(name)["emits"]
            text = (ROOT / emits["file"]).read_text(encoding="utf-8")
            anchor_line = next(
                (line for line in text.splitlines() if emits["anchor"] in line), ""
            )
            if "gh pr comment" in anchor_line:
                assert name in composed, f"{name} is posted raw"

    def test_every_declared_act_composes_somewhere_the_guard_can_see(self):
        """The other half of the same loop, and the one the `gh`-only corpus
        could not close. An act the registry declares has to be composed by
        something this guard reads — a poster site, or the `--act=` seam the
        two workflow-side acts reach the writer through. Without it a declared
        act could be posted raw from a pathway nobody scans, which is exactly
        how a hand-reverted `flag_stranded()` left every check green.

        A `progress` act (DRE-3389) is the exception, and the test below is the
        other half of stating it: it posts NOTHING. The ⏳ heartbeat already
        exists and is written by the build agent, and the review run and the
        gate's re-check are read by the console off GitHub — so there is no
        body for this writer to compose.

        A site that composes a COMPUTED act — `receipt(<a name it was
        handed>, …)` — composes for the acts its own file is declared to emit,
        and only those. That is the hygiene core (DRE-5368): it holds the table
        of its twelve acts and posts every one through one seam, while WHICH
        act a pass takes is a lane module's decision."""
        composed = {s.composed_as for s in guard.sites() if s.composed_as}
        computed = {s.path for s in guard.sites() if s.composed_as == "<computed>"}
        flagged = {act for _, _, act in guard.shell_act_flags()}
        pending = guard.pending_acts()
        for name in pipeline_act.acts():
            if pipeline_act.kind(name) == _PROGRESS or name in pending:
                continue
            emitter = pipeline_act.record(name)["emits"]["file"]
            assert name in composed or name in flagged or emitter in computed, (
                f"{name} is declared but nothing the guard can see composes it"
            )

    def test_a_pending_act_is_one_no_poster_has_heard_of(self):
        """The second exemption above, stated as the claim it actually is.

        An act whose pure decision module has landed and whose wiring is a
        sibling card has no poster yet, so there is nothing to compose. That is
        only safe while nothing that posts even NAMES it — otherwise it could
        be going out raw from a pathway this test is meant to catch — so the
        set is derived from that condition rather than written down, and it
        closes by itself when the wiring lands (DRE-3433).

        "Names it" means the file's text less its Python docstrings, and the
        act's whole name — never the front of a longer act's name. A
        docstring posts nothing (DRE-10079)."""
        posting = {s.path for s in guard.sites()}
        assert posting, "the guard found no receipt sites at all"
        for name in guard.pending_acts():
            tag = pipeline_act.tag(name)
            for path in posting:
                text = (ROOT / path).read_text(encoding="utf-8")
                if path.endswith(".py"):
                    text = _without_docstrings(text)
                for word in (name, tag):
                    assert not re.search(
                        rf"(?<![\w-]){re.escape(word)}(?![\w-])", text), (
                        f"{name} is exempt because nothing that posts has "
                        f"heard of it, and {path} spells {word}"
                    )

    def test_a_progress_act_composes_nothing(self):
        """The exemption above, stated as the claim it actually is rather than
        left as a hole. A progress act's tag is not an idempotency key — a
        heartbeat repeats five times a build — so putting a trailer on one
        would hand a repeating comment a key that `tag in body` suppresses on.
        This card posts nothing new, and this is what says so next year.

        A progress act that declares `adopted: true` is the one exception: its
        tag IS a live key, counted before posting so a retry posts nothing
        twice (DRE-4717's `roll-up-activated`), so composing it is the point.
        Every heartbeat still declares `adopted: false` and is still caught."""
        composed = {s.composed_as for s in guard.sites() if s.composed_as}
        flagged = {act for _, _, act in guard.shell_act_flags()}
        progress = [n for n in pipeline_act.acts()
                    if pipeline_act.kind(n) == _PROGRESS
                    and not pipeline_act.record(n).get("adopted")]
        assert progress, "the registry declares no progress act at all"
        for name in progress:
            assert name not in composed and name not in flagged, (
                f"{name} composes a receipt — a progress act announces nothing "
                "new, and its tag is not a key anything may suppress on"
            )

    def test_ci_runs_the_guard(self):
        """A guard nothing runs is a file. The card's whole claim is that this
        FAILS CI."""
        ci = (ROOT / ".github" / "workflows" / "tests.yml").read_text("utf-8")
        assert "check_act_receipts.py" in ci

    def test_the_list_command_reports_every_site(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_act_receipts.py"), "list"],
            capture_output=True, text=True, cwd=str(ROOT), check=False,
        )
        assert r.returncode == 0, r.stderr
        assert len(json.loads(r.stdout)) == len(guard.sites())


class TestTheUnconvertedBlockIsHonest:
    def test_every_shipped_declaration_names_a_real_site_and_a_reason(self):
        declared = guard.declarations()
        assert declared, (
            "the block is the record of what this card did NOT convert — an "
            "empty one would mean every receipt site composes, and the count "
            "in the PR body says otherwise"
        )
        found = guard.sites()
        for declaration in declared:
            hits = [s for s in found if guard._matches(declaration, s)]
            assert len(hits) == 1, declaration
            assert declaration["why"].strip()
            assert declaration["kind"] in (
                "not-an-act", "undeclared-act", "seam")

    def test_no_declaration_covers_a_declared_act(self):
        """An act with a registry row is converted by this card, full stop. A
        row in both blocks would let a declared act post no trailer."""
        anchors = {(d["file"], d["anchor"]) for d in guard.declarations()}
        for name in pipeline_act.acts():
            emits = pipeline_act.record(name)["emits"]
            for path, anchor in anchors:
                if path == emits["file"]:
                    assert anchor != emits["anchor"], name


class TestTheSweepsAskIsDeclared:
    """DRE-6459: `scripts/blocker_ask.py` posts the sweep's question for a
    blocker it cannot act on. A question is not an act — the resolver's receipt
    posted after it is — so the site is declared `not-an-act`, anchored on the
    poster call's own source text."""

    FILE = "scripts/blocker_ask.py"
    ANCHOR = 'cmd_comment(card["identifier"], ask)'

    def _row(self):
        return next(d for d in guard.declarations()
                    if d["file"] == self.FILE and d["anchor"] == self.ANCHOR)

    def test_the_row_is_declared_not_an_act_with_its_reason(self):
        row = self._row()
        assert row["kind"] == "not-an-act"
        assert row["means"].strip() and row["why"].strip()

    def test_the_row_matches_exactly_one_site(self):
        row = self._row()
        hits = [s for s in guard.sites() if guard._matches(row, s)]
        assert len(hits) == 1, hits
        assert hits[0].path == self.FILE
        assert hits[0].composed_as is None

    def test_removing_the_row_makes_the_guard_name_the_module(self):
        doc = pipeline_act.load()
        assert guard.problems(doc) == []
        without = json.loads(json.dumps(doc))
        without["unconverted"] = [
            d for d in without["unconverted"]
            if not (d["file"] == self.FILE and d["anchor"] == self.ANCHOR)]
        assert len(without["unconverted"]) == len(doc["unconverted"]) - 1
        found = guard.problems(without)
        assert len(found) == 1, found
        assert found[0].startswith(f"{self.FILE}:"), found
        assert "is not composed through" in found[0]

    def test_an_anchor_on_the_comments_words_matches_no_site(self):
        # The guard tests the anchor against the call and the lines above it,
        # never the comment the call posts.
        doc = pipeline_act.load()
        moved = json.loads(json.dumps(doc))
        for d in moved["unconverted"]:
            if d["file"] == self.FILE and d["anchor"] == self.ANCHOR:
                d["anchor"] = "The build agent stopped on this card"
        found = guard.problems(moved)
        assert any("matches 0 receipt site(s)" in p for p in found), found
        assert any(p.startswith(f"{self.FILE}:") for p in found), found
