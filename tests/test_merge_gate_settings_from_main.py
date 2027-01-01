"""The merge step always reads a project's merge settings from its default branch (DRE-14193).

`merge-gate.yml` starts on four kinds of event. In each of them the project's
own folder, which holds `.github/bureau/merge-recheck.json`, is the project's
default branch.
"""

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "merge-gate.yml"
DEFAULT_BRANCH = "${{ github.event.repository.default_branch }}"
DECIDES = "Evaluate and merge"


def checkouts(steps):
    """`(position, with)` for every checkout step, in order."""
    return [(at, step.get("with") or {}) for at, step in enumerate(steps)
            if str(step.get("uses", "")).startswith("actions/checkout@")]


def project_checkouts(steps):
    """The checkouts of the project itself: those that name no repository."""
    return [(at, given) for at, given in checkouts(steps)
            if "repository" not in given]


class TestSettingsComeFromTheDefaultBranch(unittest.TestCase):
    def setUp(self):
        self.jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]

    def test_the_deciding_job_has_one_checkout_of_the_project_before_it_decides(self):
        steps = self.jobs["evaluate"]["steps"]
        decides = [at for at, step in enumerate(steps) if step.get("name") == DECIDES]
        self.assertEqual(len(decides), 1)
        own = project_checkouts(steps)
        self.assertEqual(len(own), 1)
        self.assertLess(own[0][0], decides[0])
        self.assertNotIn("path", own[0][1], "the settings are read from the job's own folder")

    def test_every_checkout_of_the_project_names_the_default_branch(self):
        for job, body in self.jobs.items():
            for at, given in project_checkouts(body.get("steps") or []):
                with self.subTest(job=job, step=at):
                    self.assertEqual(given.get("ref"), DEFAULT_BRANCH)

    def test_the_shared_scripts_still_come_from_the_channel(self):
        shared = [given for _, given in checkouts(self.jobs["evaluate"]["steps"])
                  if "repository" in given]
        self.assertEqual([given["path"] for given in shared], [".bureau-pipeline"])
        self.assertEqual(shared[0]["ref"], "${{ inputs.pipeline_ref || 'main' }}")


if __name__ == "__main__":
    unittest.main()
