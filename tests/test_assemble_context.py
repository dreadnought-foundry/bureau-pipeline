"""assemble_context.py — the per-role standards injection (DRE-1646).

The build agents run headless and cannot load Skills, so the standards/*.md
layer reaches them only because the workflows inject it. These tests pin the
two halves of that contract:

  1. The PURE mapping/assembler — which standards a role gets, in what order,
     comms-always, brief-last — tested with a stub reader (no files).
  2. The REAL files — every standard/brief the mapping names actually exists in
     the repo, so a run-time `assemble` can never reference a missing file.
  3. PROPAGATION — assemble() reflects the live file contents, so a `@main`
     edit to a standard changes the assembled context with no code change.

The workflow-wiring half (each agent reads agent-context.md, each workflow has
an Assemble step) lives in test_assemble_context_wiring.py.
"""

import os
import unittest

import sys

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "scripts")
sys.path.insert(0, SCRIPTS)
import assemble_context as ac  # noqa: E402

REPO = os.path.join(os.path.dirname(__file__), "..")


class MappingTest(unittest.TestCase):
    def test_comms_is_first_for_every_role(self):
        for role in ac.ROLE_STANDARDS:
            self.assertEqual(
                ac.standards_for(role)[0],
                "comms.md",
                f"{role} must read comms.md first",
            )

    def test_untrusted_content_is_second_for_every_role(self):
        # Every agent reads card/comment/PR text, so every role gets the
        # untrusted-content standard (DRE-1989), right after comms.
        for role in ac.ROLE_STANDARDS:
            self.assertEqual(
                ac.standards_for(role)[1],
                "untrusted-content.md",
                f"{role} must read untrusted-content.md second",
            )

    def test_card_spec_per_role_mapping(self):
        # The exact per-role set from DRE-1646 (comms + untrusted-content are
        # added to all; the lists below are the role-specific additions,
        # order-significant). vendor-boundaries.md (DRE-2105) goes to every
        # role that plans, builds, or reviews work touching an external
        # trigger/event/command — planner/engineer/frontend/devops/critic.
        # console-honesty.md (DRE-2107) goes to the roles that build or
        # review console surfaces rendering pipeline state —
        # engineer/frontend/critic. plan-artifact.md (DRE-2720) goes to the
        # roles that handle the epic's CEO-facing artifact — the planner
        # writes it, the code critic judges one, and both plan critics read
        # the artifact the CEO green-lights (DRE-2721) — and to nobody else.
        # verdict-evidence.md (DRE-3005) goes to the critic
        # alone, for the mirror reason: it is the only role that writes a
        # verdict, and a verdict asserting what a command did carries the run.
        # design-system.md (DRE-3938) goes to the two roles that produce and
        # gate design work — the frontend build agent and the critic whose
        # checklist says whether a design is really done. whats-new.md
        # (DRE-5510) goes, last, to every role that writes or judges a pull
        # request body — the four build roles, the critic, and the fix agent
        # that adds a missing line when the critic sends a pull request back.
        # sign-in.md (DRE-10359) goes to the nine roles that plan, build, fix
        # or judge sign-in — just before whats-new.md where a role carries
        # it, and last where it does not. release-stage.md (DRE-10716) goes
        # to the seven roles that plan, build, review or fix — immediately
        # after sign-in.md and before whats-new.md, and last for the planner.
        expected = {
            "engineer": ["comms.md", "untrusted-content.md", "engineering.md", "architecture.md", "card-quality.md", "vendor-boundaries.md", "console-honesty.md", "design-system.md", "sign-in.md", "release-stage.md", "whats-new.md"],
            "frontend": ["comms.md", "untrusted-content.md", "engineering.md", "architecture.md", "card-quality.md", "design.md", "design-system.md", "vendor-boundaries.md", "console-honesty.md", "sign-in.md", "release-stage.md", "whats-new.md"],
            "devops": ["comms.md", "untrusted-content.md", "engineering.md", "architecture.md", "card-quality.md", "vendor-boundaries.md", "sign-in.md", "release-stage.md", "whats-new.md"],
            "database-architect": ["comms.md", "untrusted-content.md", "engineering.md", "architecture.md", "card-quality.md", "vendor-boundaries.md", "release-stage.md", "whats-new.md"],
            "planner": ["comms.md", "untrusted-content.md", "card-quality.md", "engineering.md", "vendor-boundaries.md", "design-parity.md", "plan-artifact.md", "sign-in.md", "release-stage.md"],
            "critic": ["comms.md", "untrusted-content.md", "engineering.md", "architecture.md", "vendor-boundaries.md", "console-honesty.md", "design-parity.md", "design-system.md", "plan-artifact.md", "verdict-evidence.md", "sign-in.md", "release-stage.md", "whats-new.md"],
            "verifier": ["comms.md", "untrusted-content.md", "design.md", "design-parity.md", "sign-in.md"],
            # The two plan critics (DRE-2721). Different questions, so
            # different context: the pre stage judges the SHAPE of a plan that
            # is still moving and is deliberately NOT given the engineering
            # floor or the system shape; the post stage reads the frozen text
            # as an agent would and gets everything the build roles are held
            # to, plus the vendor premortem that catches a false claim.
            "plan-critic-pre": ["comms.md", "untrusted-content.md", "card-quality.md", "design-parity.md", "plan-artifact.md", "plan-critic.md", "sign-in.md"],
            "plan-critic-post": ["comms.md", "untrusted-content.md", "card-quality.md", "engineering.md", "architecture.md", "vendor-boundaries.md", "plan-artifact.md", "plan-critic.md", "sign-in.md"],
            "fix": ["comms.md", "untrusted-content.md", "engineering.md", "design-system.md", "sign-in.md", "release-stage.md", "whats-new.md"],
            "medic": ["comms.md", "untrusted-content.md", "engineering.md"],
            # The proof runner (DRE-5921) writes a record against a proof
            # card's criteria (card-quality) to the engineering floor.
            "proof": ["comms.md", "untrusted-content.md", "card-quality.md", "engineering.md"],
        }
        self.assertEqual(set(expected), set(ac.ROLE_STANDARDS))
        for role, want in expected.items():
            self.assertEqual(ac.standards_for(role), want, f"role {role}")

    def test_vendor_boundaries_reaches_the_boundary_roles_only(self):
        # DRE-2105: the vendor-behavior premortem checklist must reach every
        # role that authors or gates boundary-touching work. verifier/fix/
        # medic run INSIDE an already-designed flow and don't design new
        # vendor interactions — keeping their context lean is deliberate.
        for role in ("planner", "engineer", "frontend", "devops", "critic", "database-architect"):
            self.assertIn(
                "vendor-boundaries.md", ac.standards_for(role),
                f"{role} must receive the vendor-boundaries standard",
            )
        for role in ("verifier", "fix", "medic"):
            self.assertNotIn(
                "vendor-boundaries.md", ac.standards_for(role),
                f"{role} must not carry the vendor-boundaries standard",
            )

    def test_whats_new_reaches_the_pr_body_roles_only(self):
        # DRE-5510: the What's New line lives in the pull request body, so the
        # standard must reach every role that writes one or judges one. The
        # fix agent reads no brief, so this rail entry is how it learns the
        # grammar it writes when the critic sends a pull request back. The
        # planner, verifier, medic and both plan critics never write or judge
        # a pull request body — keeping their context lean is deliberate.
        # Appended LAST so no existing entry's position moves.
        for role in ("engineer", "frontend", "devops", "database-architect",
                     "critic", "fix"):
            self.assertEqual(
                ac.standards_for(role)[-1], "whats-new.md",
                f"{role} must receive the whats-new standard as its last entry",
            )
        for role in ("planner", "verifier", "medic", "plan-critic-pre",
                     "plan-critic-post"):
            self.assertNotIn(
                "whats-new.md", ac.standards_for(role),
                f"{role} must not carry the whats-new standard",
            )

    def test_console_honesty_reaches_the_console_roles_only(self):
        # DRE-2107: badges derive from what actually happened — the standard
        # must reach every role that builds or reviews console surfaces
        # rendering pipeline state. devops/planner/verifier/fix/medic don't
        # author console state elements — keeping their context lean is
        # deliberate.
        for role in ("engineer", "frontend", "critic"):
            self.assertIn(
                "console-honesty.md", ac.standards_for(role),
                f"{role} must receive the console-honesty standard",
            )
        for role in ("devops", "planner", "verifier", "fix", "medic", "database-architect"):
            self.assertNotIn(
                "console-honesty.md", ac.standards_for(role),
                f"{role} must not carry the console-honesty standard",
            )

    def test_design_system_reaches_the_design_roles_only(self):
        # DRE-3938: one `design/` standard and one design critic, fleet-wide.
        # It must reach the role that PRODUCES design work and the role whose
        # checklist gates it done. DRE-8720 adds the other two UI-building
        # roles: engineer and fix both write UI code, and its shared-parts
        # section is the rule their briefs' parts catalog points at.
        # devops/database-architect author infra, the planner's design
        # obligation is design-parity.md, and the medic works inside an
        # already-reviewed diff — keeping their context lean is deliberate.
        # (The verifier is left out on purpose: it proves a shipped surface
        # against the design ref, which is design.md + design-parity.md, not
        # the folder-and-lock contract.)
        for role in ("frontend", "critic", "engineer", "fix"):
            self.assertIn(
                "design-system.md", ac.standards_for(role),
                f"{role} must receive the design-system standard",
            )
        for role in ("engineer", "fix"):
            # Immediately before sign-in.md (DRE-10359), then
            # release-stage.md (DRE-10716), then whats-new.md, which stays last.
            self.assertEqual(ac.standards_for(role)[-4:],
                             ["design-system.md", "sign-in.md", "release-stage.md",
                              "whats-new.md"],
                             role)
        for role in ("devops", "planner", "verifier", "medic",
                     "database-architect"):
            self.assertNotIn(
                "design-system.md", ac.standards_for(role),
                f"{role} must not carry the design-system standard",
            )

    def test_frontend_alone_gets_design(self):
        # design.md is the frontend/verifier signal — engineer/devops must not
        # carry it (it would be noise for backend/infra work).
        self.assertIn("design.md", ac.standards_for("frontend"))
        self.assertNotIn("design.md", ac.standards_for("engineer"))
        self.assertNotIn("design.md", ac.standards_for("devops"))

    def test_unknown_role_raises(self):
        with self.assertRaises(KeyError):
            ac.standards_for("nope")

    def test_context_paths_brief_last_and_only_when_present(self):
        # engineer has a brief → it is the LAST path; the fixer has none → no
        # brief. (The critic gained one in DRE-3084; the brief-less roles are
        # read off the map rather than remembered, so this stays true for
        # whichever they are.)
        eng = ac.context_paths("engineer", root="R")
        self.assertTrue(eng[-1].endswith(os.path.join("briefs", "engineer.md")))
        self.assertTrue(all(os.sep + "standards" + os.sep in p for p in eng[:-1]))
        briefless = [r for r, b in ac.ROLE_BRIEF.items() if b is None]
        self.assertTrue(briefless, "no brief-less role left to prove the branch")
        for role in briefless:
            paths = ac.context_paths(role, root="R")
            self.assertFalse(any("briefs" in p for p in paths), role)


class AssembleTest(unittest.TestCase):
    def test_assemble_is_ordered_and_includes_all_sections(self):
        seen = []

        def stub(path):
            seen.append(path)
            return f"BODY OF {os.path.basename(path)}"

        blob = ac.assemble("engineer", stub)
        # comms first, brief last, in the mapping order.
        expected = [
            "comms.md", "untrusted-content.md", "engineering.md",
            "architecture.md", "card-quality.md", "vendor-boundaries.md",
            "console-honesty.md", "design-system.md", "sign-in.md", "release-stage.md",
            "whats-new.md", "engineer.md",
        ]
        self.assertEqual([os.path.basename(p) for p in seen], expected)
        for name in expected:
            self.assertIn(f"BODY OF {name}", blob)
        # Sections are fenced + labeled so the agent can tell them apart.
        self.assertIn("===== BEGIN standards/comms.md =====", blob)
        self.assertIn("===== BEGIN briefs/engineer.md =====", blob)

    def test_assemble_reflects_live_contents(self):
        # PROPAGATION: assemble() reads through the reader, so changing what a
        # standard returns changes the blob — proving a `@main` standards edit
        # propagates to the assembled context with no code change.
        def stub(path):
            if path.endswith("comms.md"):
                return "SENTINEL-PROPAGATION-LINE"
            return "x"

        blob = ac.assemble("critic", stub)
        self.assertIn("SENTINEL-PROPAGATION-LINE", blob)


class RealFilesTest(unittest.TestCase):
    """Every file the mapping names must exist in the repo for the run-time
    `assemble` to read — a typo'd standard name would otherwise 404 only in CI."""

    def test_every_standard_file_exists(self):
        for role in ac.ROLE_STANDARDS:
            for path in ac.context_paths(role, root=REPO):
                self.assertTrue(
                    os.path.isfile(path), f"{role} references missing file {path}"
                )

    def test_assemble_against_real_repo_includes_standards_and_brief(self):
        # End-to-end over the real files: the frontend blob carries the design
        # standard's heading AND the frontend brief's heading.
        paths = ac.context_paths("frontend", root=REPO)
        by_label = {"/".join(p.split(os.sep)[-2:]): p for p in paths}

        def read(rel):
            label = "/".join(rel.split(os.sep)[-2:])
            with open(by_label[label], encoding="utf-8") as f:
                return f.read()

        blob = ac.assemble("frontend", read)
        self.assertIn("Design standard", blob)  # standards/design.md H1
        self.assertIn("Frontend", blob)          # briefs/frontend.md content

    def test_brief_paths_match_agents_yaml(self):
        # The helper's brief map must agree with agents.yaml's briefPath, the
        # console's source of truth — drift would point an agent at the wrong brief.
        import yaml

        reg = yaml.safe_load(open(os.path.join(REPO, "agents.yaml")))
        by_name = {a["name"]: a for a in reg["agents"]}
        # agents.yaml names the fixer "fixer"; the helper role key is "fix".
        alias = {"fix": "fixer"}
        for role, brief in ac.ROLE_BRIEF.items():
            entry = by_name.get(alias.get(role, role))
            if entry is None:
                continue  # roles without an agents.yaml entry are fine
            yaml_brief = entry.get("briefPath")
            if brief is None:
                self.assertIn(yaml_brief, (None, "null"), f"{role} brief mismatch")
            else:
                self.assertTrue(
                    (yaml_brief or "").endswith(brief),
                    f"{role}: helper brief {brief!r} vs agents.yaml {yaml_brief!r}",
                )

    def test_every_rostered_agent_with_a_brief_is_wired(self):
        # The REVERSE of the check above, and the hole database-architect fell
        # through: that test walks ROLE_BRIEF -> agents.yaml, so an agent
        # rostered in agents.yaml with a briefPath but MISSING from the helper
        # maps was invisible to it. assemble_context would then raise KeyError
        # the moment a route sent that role through -- a latent break that only
        # surfaces when someone wires the dispatch. Walk roster -> helper too.
        import yaml

        reg = yaml.safe_load(open(os.path.join(REPO, "agents.yaml")))
        alias = {"fixer": "fix"}
        for entry in reg["agents"]:
            if not entry.get("briefPath"):
                continue  # brief-less roles (critic/medic) are standards-only
            role = alias.get(entry["name"], entry["name"])
            self.assertIn(
                role, ac.ROLE_BRIEF,
                f"agents.yaml rosters {entry['name']!r} with a brief but "
                f"ROLE_BRIEF has no {role!r} key -- assemble_context would KeyError",
            )
            self.assertIn(
                role, ac.ROLE_STANDARDS,
                f"agents.yaml rosters {entry['name']!r} but ROLE_STANDARDS has "
                f"no {role!r} key -- standards_for() would KeyError",
            )

    def test_cli_assemble_engineer_carries_the_whats_new_standard(self):
        # DRE-5510, end to end through the CLI the workflows call: the
        # engineer's assembled context fences the What's New standard in.
        import subprocess

        run = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "assemble_context.py"),
             "assemble", "engineer", "--root", REPO],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("===== BEGIN standards/whats-new.md =====", run.stdout)
        self.assertIn("What's New standard", run.stdout)


def _read_repo(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as f:
        return f.read()


class ProofRoleTest(unittest.TestCase):
    """DRE-5921: the proof runner is a role the assembler knows, so the
    workflow that dispatches it can `assemble proof` and get its brief last."""

    def _cli(self, *args):
        import subprocess

        return subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "assemble_context.py"), *args],
            capture_output=True, text=True, check=True,
        ).stdout

    def test_roles_lists_proof(self):
        self.assertIn("proof", self._cli("roles").split())

    def test_standards_are_comms_untrusted_card_quality_engineering(self):
        self.assertEqual(
            ac.standards_for("proof"),
            ["comms.md", "untrusted-content.md", "card-quality.md", "engineering.md"],
        )

    def test_context_paths_end_with_the_proof_brief(self):
        paths = ac.context_paths("proof", root="R")
        self.assertEqual(paths[-1], os.path.join("R", "briefs", "proof.md"))

    def test_cli_assemble_proof_ends_in_the_brief(self):
        blob = self._cli("assemble", "proof", "--root", REPO)
        sections = [line for line in blob.splitlines()
                    if line.startswith("===== BEGIN ")]
        self.assertEqual(sections[-1], "===== BEGIN briefs/proof.md =====")
        self.assertTrue(blob.rstrip("\n").endswith("===== END briefs/proof.md ====="))
        self.assertIn("# Proof runner", blob)


class ProofBriefTest(unittest.TestCase):
    """DRE-5921: briefs/proof.md carries the contract its siblings build to —
    the workflow (proof-task.yml), the sweep that dispatches it, the run-state
    reader and the return of the CEO's answer read these exact strings."""

    def setUp(self):
        self.text = _read_repo("briefs", "proof.md")
        self.flat = " ".join(self.text.split())

    def test_the_identities_and_what_each_may_do(self):
        for name in ("GH_READ_TOKEN", "GH_TOKEN", "LINEAR_API_KEY"):
            self.assertIn(f"`{name}`", self.text, name)
        self.assertIn("GH_TOKEN=$GH_READ_TOKEN gh api", self.text)
        self.assertIn("aws: none", self.text)
        self.assertIn("## Identities", self.text)
        # DRE-6043: a hosted sign-in is admitted where the product's own
        # script keeps the ration off the machine, and that ration's counter
        # is the run's one live write. The retired "no card yet" is gone.
        self.assertIn("kept somewhere other than the machine", self.flat)
        self.assertIn("hosted sign-in ration:", self.flat)
        self.assertIn("one live write", self.flat)
        self.assertNotIn("no card yet", self.flat)

    def _section(self, heading):
        return " ".join(self.text.split(f"\n## {heading}", 1)[1]
                        .split("\n## ", 1)[0].split())

    def test_a_local_screen_row_is_observed_in_a_browser(self):
        """DRE-6027: the workflow stands the declared local run up, so the
        brief says how a `Local screen:` row is observed and recorded."""
        half = self._section("The two halves of an on-screen step")
        for needle in ("proof local run:", "## How this was recorded",
                       ".github/bureau/proof-local.json",
                       "python3 .bureau-pipeline/scripts/proof_session.py login",
                       "screenshot --page <key> --out <png> --signed-in",
                       "proof-screenshot: no login file at <path> — run "
                       "proof_session.py login first",
                       '"$PROOF_PYTHON" <script>', "playwright.sync_api",
                       "docs/evidence/DRE-<n>/", "<page key>.png",
                       "Met. <what was seen> — local run of <sha7> (<tag>), "
                       "page <key>, screenshot <png>",
                       "Not observed. no local run declared",
                       "Not observed. the local run did not start: <note>",
                       "Not observed. needs a browser on a local run of the "
                       "released commit",
                       "<method> <origin and path> <status>",
                       "no query string, fragment, header or body",
                       "never committed"):
            self.assertIn(needle, half, needle)
        # `login` once, then the signed-in screenshot — never the other order.
        self.assertLess(half.index("proof_session.py login"),
                        half.index("--signed-in"))
        self.assertIn("Neither half is ever marked `Met.` on the strength of "
                      "the other", half)
        self.assertNotIn("Nothing hands a dispatched run a browser yet", self.flat)

    def test_the_browser_route_is_the_products_script_not_the_run_typing(self):
        """DRE-6027 beside DRE-6043: exactly two sign-in routes, each the
        product's own script, and the login file is read by two commands."""
        identities = self._section("Identities")
        for needle in ("never a person's account, never the CEO's account, "
                       "never a sign-in typed into a web page by the run itself",
                       "the browser route is not the run typing a sign-in",
                       "declared `login.command`",
                       "proof-reader.ts mcp-token",
                       "proof-browser-login.ts",
                       "proof-login: <identity> — <the last line of the "
                       "command's standard output",
                       "last line of the command's standard output",
                       "proof-login: refused —",
                       "$PROOF_LOGIN_FILE",
                       "never opens, prints, copies or quotes",
                       "never puts a password in the record, the pull request "
                       "or a comment"):
            self.assertIn(needle, identities, needle)
        self.assertEqual(1, self.text.count("never by any other route"))
        self.assertIn("only through the product's own scripts", identities)

    def test_both_scripts_reserves_are_the_one_live_write(self):
        touch = self._section("What you may touch")
        self.assertIn("one live write", touch)
        self.assertIn("declared `login.command`", touch)
        self.assertIn("proof_session.py login", touch)

    def test_the_linear_reads_and_their_request_cap(self):
        """DRE-6143: the run reads any card, never writes one, and counts
        every Linear request its own invocations make against one cap."""
        for needle in ("PROOF_LINEAR_REQUESTS", "linear-calls:", "process:",
                       "linear requests: <N> of <PROOF_LINEAR_REQUESTS>",
                       "Not observed. the Linear request cap of "
                       "<PROOF_LINEAR_REQUESTS> was reached",
                       "linear_ops.py description", "state-of", "dump-comments",
                       "children-json", "children-detail", "find-open",
                       "spoken_thread.py thread"):
            self.assertIn(needle, self.flat, needle)

    def test_the_github_read_token_reaches_the_organization(self):
        """DRE-6143: every repo the App's installation covers in the caller's
        organization, variables where the installation grants them, and
        never a repo in another organization."""
        for needle in ("variables: read", "gh variable get", "`403`",
                       "atlas", "deltasolv", "other organizations",
                       "proof identity: github read"):
            self.assertIn(needle, self.flat, needle)
        self.assertNotIn("contents, actions, pull requests, metadata", self.flat)

    def test_the_branch_title_and_first_line(self):
        for needle in ("agent/DRE-<n>-proof-record", "PROOF record: <card title>",
                       "Proof record for DRE-<n>"):
            self.assertIn(needle, self.text, needle)

    def test_the_result_vocabulary(self):
        for needle in ("`Met.`", "`Not met.`", "`Not observed.`",
                       "Not observed. needs the CEO's press: <the press>",
                       'Met. by the CEO\'s press, his words at <PT>: "',
                       "Dropped by the CEO at <PT>",
                       "Not observed. needs a browser on a local run of the "
                       "released commit",
                       "**Status: PASS | PARTIAL | FAIL.**",
                       "| Criterion | Result |"):
            self.assertIn(needle, self.text, needle)
        # DRE-7773: the card closes on its approved, all-met record, so the
        # run writes no closing row for the CEO.
        self.assertNotIn("Open: the CEO's step", self.flat)

    def test_the_escalation_resume_and_answer(self):
        for needle in ("/tmp/agent-escalation.txt", "spoken_thread.py",
                       "re-run after the CEO's answer", "second dispatch",
                       "merges the default branch", "any dispatch"):
            self.assertIn(needle, self.flat, needle)

    def test_the_heartbeats(self):
        for line in ("⏳ 1/5 read", "⏳ 2/5 observing", "⏳ 3/5 record written",
                     "⏳ 4/5 local checks", "⏳ 5/5 record pushed"):
            self.assertIn(line, self.text, line)

    def test_it_emits_no_verdict_marker(self):
        # The brief names the rule; it never spells a marker an agent could
        # copy into a record (standards/untrusted-content.md).
        for marker in ("VERDICT:", "QA Critic", "QA Verifier"):
            self.assertNotIn(marker, self.text, marker)


def _bullets(text):
    """Split markdown into top-level blocks: each `- ` bullet with its
    continuation lines, and each plain paragraph."""
    blocks, cur = [], []
    for line in text.splitlines():
        if line.startswith("- ") or not line.strip() or line.startswith("#"):
            if cur:
                blocks.append(" ".join(cur))
            cur = [line.strip()] if line.strip() and not line.startswith("#") else []
        else:
            cur.append(line.strip())
    if cur:
        blocks.append(" ".join(cur))
    return blocks


class WhatsNewBriefsTest(unittest.TestCase):
    """DRE-5510: the two briefs that carry a pull-request-body recipe name the
    `What's new:` line in it, point at the standard rather than restating its
    grammar, and tell the builder how a held pull request is answered."""

    BRIEFS = ("engineer.md", "devops.md")

    def _recipe(self, brief):
        hits = [b for b in _bullets(_read_repo("briefs", brief))
                if b.startswith("- **One PR per card**")]
        self.assertEqual(len(hits), 1, f"{brief}: one 'One PR per card' bullet")
        return hits[0]

    def test_the_pr_body_recipe_names_the_line_and_points_at_the_standard(self):
        for brief in self.BRIEFS:
            recipe = self._recipe(brief)
            self.assertIn("What's new:", recipe, brief)
            self.assertIn("standards/whats-new.md", recipe, brief)

    def test_the_briefs_do_not_restate_the_grammar(self):
        # The standards README rule: state a rule once, have the briefs point
        # to it. The kinds and audiences are the grammar's vocabulary.
        for brief in self.BRIEFS:
            text = _read_repo("briefs", brief)
            for word in ("<kind>", "<audience>", "moderators", "admins",
                         "`improved`", "(open:"):
                self.assertNotIn(word, text, f"{brief} restates {word!r}")

    def test_a_held_pull_request_is_answered_in_the_body_plus_an_empty_commit(self):
        # Operator pre-review, 2026-10-01: a merge-gate hold or a critic
        # finding about the line is answered in the pull request body, then
        # one empty commit on the same branch — never a diff change — and the
        # brief points at the standard for why (the critic reviews only a new
        # head).
        for brief in self.BRIEFS:
            blocks = [b for b in _bullets(_read_repo("briefs", brief))
                      if "gh pr edit" in b]
            self.assertEqual(len(blocks), 1, f"{brief}: one held-PR answer")
            block = blocks[0]
            for needle in ("What's new:", "hold", "critic", "--body-file",
                           "empty commit", "same branch", "never",
                           "standards/whats-new.md"):
                self.assertIn(needle, block, f"{brief}: held-PR answer lacks {needle!r}")


class WhatsNewReadmeTest(unittest.TestCase):
    """DRE-5510: standards/README.md says who receives what, and that table
    must agree with ROLE_STANDARDS — the What's New rows included."""

    def _per_role_table(self):
        rows = {}
        text = _read_repo("standards", "README.md")
        section = text.split("The per-role mapping:", 1)[1].split("\n## ", 1)[0]
        for line in section.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 2 or cells[0] in ("Role", "---"):
                continue
            for role in cells[0].split(" / "):
                rows[role.strip()] = [s.strip() + ".md"
                                      for s in cells[1].split(",")]
        return rows

    def test_the_per_role_table_matches_role_standards(self):
        self.assertEqual(self._per_role_table(), ac.ROLE_STANDARDS)

    def test_the_standards_table_lists_whats_new_as_injected(self):
        rows = [line for line in _read_repo("standards", "README.md").splitlines()
                if line.startswith("| `whats-new.md` |")]
        self.assertEqual(len(rows), 1)
        self.assertNotIn("not injected", rows[0])


# The nine roles that plan, build, fix, judge or verify sign-in
# (DRE-10359), and the three that do not. The verifier drives sign-in live,
# and the departures it must not fail a correct pull request over are
# recorded only in the standard, so it carries it too.
SIGN_IN_ROLES = ("planner", "plan-critic-pre", "plan-critic-post", "engineer",
                 "frontend", "devops", "critic", "fix", "verifier")
NO_SIGN_IN_ROLES = ("medic", "proof", "database-architect")
SIGN_IN_FENCE = "===== BEGIN standards/sign-in.md ====="


class SignInStandardTest(unittest.TestCase):
    """DRE-10359: the CEO's decisions of 2026-12-12 and 2026-12-13 — every
    app signs people in the same way — are written once, in standards/sign-in.md, and reaches
    every role that plans, builds, fixes or judges sign-in."""

    def test_every_role_is_named_in_exactly_one_list(self):
        self.assertEqual(set(SIGN_IN_ROLES) | set(NO_SIGN_IN_ROLES),
                         set(ac.ROLE_STANDARDS))
        self.assertFalse(set(SIGN_IN_ROLES) & set(NO_SIGN_IN_ROLES))

    def test_the_sign_in_roles_carry_it_and_the_others_do_not(self):
        for role in SIGN_IN_ROLES:
            self.assertIn("sign-in.md", ac.standards_for(role), role)
        for role in NO_SIGN_IN_ROLES:
            self.assertNotIn("sign-in.md", ac.standards_for(role), role)

    def test_it_sits_just_before_whats_new_or_last(self):
        # release-stage.md (DRE-10716) is the one entry allowed between
        # sign-in.md and whats-new.md, or after sign-in.md where a role
        # carries no whats-new.md — and only in a role that carries it.
        for role in SIGN_IN_ROLES:
            got = [s for s in ac.standards_for(role) if s != "release-stage.md"]
            if "whats-new.md" in got:
                self.assertEqual(got[-2:], ["sign-in.md", "whats-new.md"], role)
            else:
                self.assertEqual(got[-1], "sign-in.md", role)

    def test_whats_new_stays_last_for_every_role_that_carries_it(self):
        carriers = [r for r in ac.ROLE_STANDARDS
                    if "whats-new.md" in ac.standards_for(r)]
        self.assertTrue(carriers)
        for role in carriers:
            self.assertEqual(ac.standards_for(role)[-1], "whats-new.md", role)

    def test_cli_assemble_fences_it_in_for_exactly_the_sign_in_roles(self):
        # End to end through the CLI the workflows call, over the real files.
        import subprocess

        for role in SIGN_IN_ROLES + NO_SIGN_IN_ROLES:
            run = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "assemble_context.py"),
                 "assemble", role, "--root", REPO],
                capture_output=True, text=True, check=True,
            )
            if role in SIGN_IN_ROLES:
                self.assertIn(SIGN_IN_FENCE, run.stdout, role)
                self.assertIn("Sign-in standard", run.stdout, role)
            else:
                self.assertNotIn(SIGN_IN_FENCE, run.stdout, role)

    def test_the_standards_index_row_names_every_sign_in_role(self):
        rows = [line for line in _read_repo("standards", "README.md").splitlines()
                if line.startswith("| `sign-in.md` |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("Injected into the nine roles", rows[0])
        for role in SIGN_IN_ROLES:
            self.assertIn(role, rows[0], role)
        for role in NO_SIGN_IN_ROLES:
            self.assertNotIn(role, rows[0], role)


class SignInStandardTextTest(unittest.TestCase):
    """What standards/sign-in.md says (DRE-10359): the six rules, where the
    rule came from, who follows it, and the departures named, not hidden."""

    @classmethod
    def setUpClass(cls):
        cls.text = _read_repo("standards", "sign-in.md")
        # Markdown wraps lines; compare phrases on collapsed whitespace.
        cls.flat = " ".join(cls.text.split())

    def assertSays(self, phrase):
        self.assertIn(" ".join(phrase.split()), self.flat)

    def departures(self):
        # The heading, not the bare phrase: the intro names "Known
        # departures" in its fifth line, and splitting there reads the whole
        # document, rules included, as if it were the departures.
        self.assertIn("## Known departures", self.flat)
        return self.flat.split("## Known departures", 1)[1]

    def rule_two(self):
        rules = self.flat.split("## The rules", 1)[1].split(
            "## Where it came from", 1)[0]
        return rules.split("**Password first.**", 1)[1].split(
            "**Nobody is emailed unless they ask.**", 1)[0]

    def test_the_six_rules_in_order(self):
        heads = ["One sign-in page, Keel's", "Password first",
                 "Nobody is emailed unless they ask",
                 "Tokens never reach page scripts",
                 "Guessing is limited per person",
                 "A person with no password signs in with an emailed code"]
        at = [self.flat.find(h) for h in heads]
        self.assertNotIn(-1, at, dict(zip(heads, at)))
        self.assertEqual(at, sorted(at))

    def test_the_words_the_portico_card_builds_to(self):
        for words in ("Email me a code instead", "Continue with Google",
                      "Forgot password?",
                      "Too many tries. Wait a few minutes and try again",
                      "Email yourself a code to sign in"):
            self.assertSays(words)

    def test_the_ceos_two_signed_answers_word_for_word(self):
        self.assertSays("2026-12-12")
        self.assertSays(
            "Login should be modeled after how we've done it for Portico. "
            "Should be standard across all of our apps now. Make sure to "
            "make a note of that.")
        self.assertSays(
            "We draw our own sign-in page like Portico's, but it asks for the "
            "password first, with an emailed code and Google as the other "
            "ways; nobody is emailed unless they ask, and Portico later "
            "changes to match.")

    def test_the_2026_12_13_amendment_one_keel_sign_in_page(self):
        # The CEO's decision of 2026-12-13: every product signs in through
        # one Keel sign-in page, with passkeys on that page. Rules 1 and 2
        # were first written to the 2026-12-12 answers and said the opposite
        # on both points.
        for words in ("2026-12-13", "docs/specs/keel-sign-in.md", "DRE-10553",
                      "DRE-10566",
                      "We should just make one style for all of them because "
                      "we just need to repeat that pattern again and again "
                      "and that should go in Keel"):
            self.assertSays(words)
        rules = self.flat.split("## The rules", 1)[1].split(
            "## Where it came from", 1)[0]
        rule_one = rules.split("**Password first.**", 1)[0]
        self.assertIn("Every product signs people in through the one Keel "
                      "sign-in page", rule_one)
        self.assertIn("draws none of these screens itself", rule_one)
        self.assertNotIn("Each app draws its own sign-in page", rules)
        rule_two = rules.split("**Password first.**", 1)[1].split(
            "**Nobody is emailed unless they ask.**", 1)[0]
        self.assertIn("A passkey signs in on that same page, tied to the "
                      "product's own web address", rule_two)
        self.assertNotIn("may hand off", rule_two)

    def test_the_departures_the_amendment_leaves_standing(self):
        # Named, not hidden: until Keel's page is built an app's own page and
        # a passkey on the user pool's pages are departures, not the rule.
        section = self.departures()
        self.assertIn("**Rule 1, DeltaSolv and Portico.**", section)
        self.assertIn("**Rule 2, every app.**", section)
        self.assertIn("a passkey signs in only on the user pool's own pages",
                      section)

    def test_the_departures_are_not_also_written_as_rules(self):
        # A departure moved up into the rules would read as the rule.
        rules = self.flat.split("## The rules", 1)[1].split(
            "## Known departures", 1)[0]
        self.assertNotIn("a passkey signs in only on the user pool's own pages",
                         rules)
        self.assertNotIn("**Rule 1, DeltaSolv and Portico.**", rules)
        self.assertTrue(self.departures().startswith(
            " Each is named here so nobody mistakes it for the rule."))

    def test_forgot_password_hands_off_to_the_pool_only_until_keel_builds_it(self):
        # Rule 1 makes every screen about a person's password Keel's, so rule
        # 2 cannot also send "Forgot password?" to the user pool as the rule:
        # the hand-off holds only until Keel's reset screens are built, and
        # it is named as a departure from rule 1.
        rules = self.flat.split("## The rules", 1)[1].split(
            "## Where it came from", 1)[0]
        rule_one = rules.split("**Password first.**", 1)[0]
        self.assertIn("Until Keel's page and its reset screens are built",
                      rule_one)
        rule_two = self.rule_two()
        conditional = ('Until Keel\'s reset screens are built, "Forgot '
                       'password?" opens the user pool\'s own forgot-password '
                       "page directly")
        self.assertIn(conditional, rule_two)
        self.assertEqual(rule_two.count('"Forgot password?" opens'),
                         rule_two.count(conditional))
        self.assertIn('"Forgot password?" leads to Keel\'s own reset screens',
                      rule_two)
        bullet = self.departures().split("**Rule 1, every app.**", 1)[1]
        bullet = bullet.split("- **", 1)[0]
        for words in ("Keel's reset screens are not built",
                      "opens the user pool's own forgot-password page",
                      "the user pool's own sign-in page once",
                      "Both are replaced by Keel's reset screens"):
            self.assertIn(words, bullet)

    def test_the_standards_index_row_says_one_keel_page(self):
        rows = [line for line in _read_repo("standards", "README.md").splitlines()
                if line.startswith("| `sign-in.md` |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("one Keel sign-in page", rows[0])
        self.assertIn("2026-12-13", rows[0])
        self.assertNotIn("its own page", rows[0])

    def test_who_follows_it(self):
        for words in ("DeltaSolv", "DRE-10279", "/auth/sign-in/password",
                      "/auth/sign-in/email-code", "/auth/sign-in/code",
                      "DRE-10358", "DRE-10361"):
            self.assertSays(words)

    def test_the_three_known_departures(self):
        section = self.departures()
        for words in ("localStorage", "ADR-0003",
                      "the user pool's own sign-in page",
                      "emailed-code button calls the user pool from the browser"):
            self.assertIn(words, section)

    def test_rule_two_quotes_where_aws_ends_a_reset(self):
        self.assertSays(
            "After your user submits a valid reset code and new password, "
            "/confirmforgotPassword redirects them to /login to sign in with "
            "their new password")
        self.assertIn("https://docs.aws.amazon.com/cognito/latest/developerguide/"
                      "managed-login-endpoints.html", self.text)

    def test_rule_five_select_challenge(self):
        self.assertSays(
            "If the preferred challenge isn't available, Amazon Cognito "
            "responds with `SELECT_CHALLENGE` and a list of available "
            "challenges")
        self.assertIn("https://docs.aws.amazon.com/cognito/latest/developerguide/"
                      "authentication-flows-selection-sdk.html", self.text)
        self.assertSays('ANSWER: "PASSWORD"')
        self.assertSays("signin_smoke_lib.ts")
        self.assertSays("never answers `SELECT_CHALLENGE` with an emailed code")

    def test_rule_five_emailed_code_answers_every_email_alike(self):
        self.assertSays(
            "Amazon Cognito responds to requests for choice-based "
            "authentication with a random selection from the challenge types "
            "allowed for the user pool")
        self.assertIn("https://docs.aws.amazon.com/cognito/latest/developerguide/"
                      "cognito-user-pool-managing-errors.html", self.text)
        for words in ("TooManyRequestsException", "the same status",
                      "the same body", "the same cookies", "masked address",
                      "no further call", "reads as a wrong code until the "
                      "step expires"):
            self.assertSays(words)

    def test_rule_six_quotes_aws_three_statements_with_links(self):
        self.assertSays("immediately go\\[es\\] into a `CONFIRMED` state")
        self.assertIn("https://docs.aws.amazon.com/cognito/latest/developerguide/"
                      "how-to-create-user-accounts.html", self.text)
        self.assertSays("can't use the ForgotPassword API call and doesn't "
                        "receive the verification code")
        self.assertIn("https://repost.aws/knowledge-center/"
                      "cognito-forgot-password", self.text)
        self.assertSays("verified email address or phone number")
        self.assertIn("https://docs.aws.amazon.com/cognito-user-identity-pools/"
                      "latest/APIReference/API_ForgotPassword.html", self.text)

    def test_rule_six_names_who_forgot_password_cannot_serve(self):
        # The positive claim, not the absence of a phrase nobody writes: the
        # FORCE_CHANGE_PASSWORD case is named with AWS's words, and each
        # app's plan must state which case its people are in. The heading
        # says the answer depends on how the app made them, never that
        # everyone can reset.
        self.assertSays('Whether "Forgot password?" can give them one depends '
                        "on how the app made them, and this standard says only "
                        "what AWS says.")
        self.assertSays("A person in `FORCE_CHANGE_PASSWORD`, made with a "
                        "temporary password, \"can't use the ForgotPassword "
                        "API call")
        self.assertSays("So each app's plan reads how it makes its people and "
                        "states which of these they are.")
        self.assertSays("cannot set a password through \"Forgot password?\" "
                        "until it names another way")

    def test_rule_three_names_both_controls_that_send_mail(self):
        # Rule 2 puts "Forgot password?" on the first screen and it mails a
        # reset code, so rule 3 cannot call the emailed-code button the only
        # control that sends one.
        self.assertNotIn("is the only control that sends one", self.flat)
        self.assertSays('Only "Email me a code instead" and "Forgot password?" '
                        "send one, and both are the person asking.")

    def test_rule_five_decides_the_per_person_limit_once(self):
        # A per-person limit on the emailed-code step is masked as a send;
        # lockout reads as lockout only on the password step, so the two
        # bullets never claim the same answer.
        clause = self.flat.split("answers every email alike", 1)[1]
        clause = clause.split("Lockout reads as lockout", 1)[0]
        self.assertIn("a per-person limit", clause)
        self.assertIn("deliberately indistinguishable from a send", clause)
        self.assertIn("when the step expires", clause)
        self.assertSays("Lockout reads as lockout, on the password step.** "
                        "On the password step, the user pool's lockout and "
                        "throttling answers read")



# The seven roles that plan, build, review or fix (DRE-10716), and the rest.
# The CEO's stage decision of 2026-12-14 changes how a pull request is gated,
# so every role that writes or judges one is handed what each stage means.
RELEASE_STAGE_ROLES = ("planner", "engineer", "frontend", "devops",
                       "database-architect", "critic", "fix")
NO_RELEASE_STAGE_ROLES = ("verifier", "plan-critic-pre", "plan-critic-post",
                          "medic", "proof")
RELEASE_STAGE_FENCE = "===== BEGIN standards/release-stage.md ====="


class ReleaseStageStandardTest(unittest.TestCase):
    """DRE-10716: what `prelaunch` and `live` mean is written once, in
    standards/release-stage.md, and reaches the seven roles named."""

    @classmethod
    def setUpClass(cls):
        cls.text = _read_repo("standards", "release-stage.md")
        cls.flat = " ".join(cls.text.split())

    def test_every_role_is_named_in_exactly_one_list(self):
        self.assertEqual(set(RELEASE_STAGE_ROLES) | set(NO_RELEASE_STAGE_ROLES),
                         set(ac.ROLE_STANDARDS))
        self.assertFalse(set(RELEASE_STAGE_ROLES) & set(NO_RELEASE_STAGE_ROLES))

    def test_the_seven_roles_carry_it_and_the_others_do_not(self):
        for role in RELEASE_STAGE_ROLES:
            self.assertIn("release-stage.md", ac.standards_for(role), role)
            self.assertEqual(ac.standards_for(role).count("release-stage.md"), 1, role)
        for role in NO_RELEASE_STAGE_ROLES:
            self.assertNotIn("release-stage.md", ac.standards_for(role), role)

    def test_it_sits_immediately_before_whats_new_after_sign_in_or_last(self):
        for role in RELEASE_STAGE_ROLES:
            got = ac.standards_for(role)
            at = got.index("release-stage.md")
            if "whats-new.md" in got:
                self.assertEqual(got[at + 1:], ["whats-new.md"], role)
            else:
                self.assertEqual(got[-1], "release-stage.md", role)
            if "sign-in.md" in got:
                self.assertEqual(got[at - 1], "sign-in.md", role)

    def test_every_entry_sign_in_added_is_still_there(self):
        for role in SIGN_IN_ROLES:
            self.assertIn("sign-in.md", ac.standards_for(role), role)
        for role in ("planner", "engineer", "frontend", "devops", "critic", "fix"):
            got = ac.standards_for(role)
            self.assertLess(got.index("sign-in.md"), got.index("release-stage.md"), role)

    def test_cli_assemble_fences_it_in_for_exactly_the_seven_roles(self):
        import subprocess

        for role in RELEASE_STAGE_ROLES + NO_RELEASE_STAGE_ROLES:
            run = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "assemble_context.py"),
                 "assemble", role, "--root", REPO],
                capture_output=True, text=True, check=True,
            )
            if role in RELEASE_STAGE_ROLES:
                self.assertIn(RELEASE_STAGE_FENCE, run.stdout, role)
                self.assertIn("Release-stage standard", run.stdout, role)
            else:
                self.assertNotIn(RELEASE_STAGE_FENCE, run.stdout, role)

    def test_the_standards_index_lists_it_with_its_seven_roles(self):
        rows = [line for line in _read_repo("standards", "README.md").splitlines()
                if line.startswith("| `release-stage.md` |")]
        self.assertEqual(len(rows), 1)
        for role in RELEASE_STAGE_ROLES:
            self.assertIn(role, rows[0], role)
        for role in ("verifier", "medic", "proof", "plan-critic"):
            self.assertNotIn(role, rows[0], role)

    def test_it_states_the_two_stages_the_default_and_the_mark(self):
        for words in ("`prelaunch`", "`live`", "`.github/bureau/release.json`",
                      "`stage_decisions`", "default branch", "live by default"):
            self.assertIn(words, self.flat, words)
        for words in ('`decided_by` is exactly `"CEO"`', "LAST entry",
                      "Everything else reads `live`"):
            self.assertIn(words, self.flat, words)

    def test_it_states_what_prelaunch_changes(self):
        for words in ("green required build", "after the merge",
                      "one follow-up card that blocks nothing",
                      "only the suites a pull request's paths can reach",
                      "cross-checks", "names the merge that broke it and its author",
                      "merges the repair and nothing else",
                      "sends every pull request it held back to the gate",
                      "agents keep building",
                      "never a scheduled or dispatched run",
                      "Red-Main Repair",
                      "two attempts", "paused for a person",
                      "an earlier commit holds nothing",
                      "does not repair"):
            self.assertIn(words, self.flat, words)

    def test_it_states_what_holds_in_both_stages(self):
        for words in ("Tests first", "No secrets in git", "row-level security",
                      "No agent migrates a live database or deploys"):
            self.assertIn(words, self.flat, words)

    def test_it_states_who_changes_the_mark(self):
        for words in ("Only the CEO", "always gated as `live`",
                      "the critic's approval", "`verified`",
                      "signed as his", "epic he approved",
                      "does not judge the decision", "announced by the gate",
                      "today's gate, unchanged"):
            self.assertIn(words, self.flat, words)


if __name__ == "__main__":
    unittest.main()
