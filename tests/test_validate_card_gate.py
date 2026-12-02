"""Start-lane card-validation gate — the cmd_gate behavior (DRE-1405).

The cases the gate must get right (linear_ops is stubbed so no network). Since
the fix-first extension the gate REPAIRS what it can rather than bouncing — the
fine-grained repair/proceed/bounce cases live in test_validate_card_autofix.py.
These pin the surviving invariants:
  - clean card        → no bounce, bounced=false, untouched
  - missing repo, NOT inferable → comment + Planning, bounced=true
  - already past the start lanes → untouched, bounced=false (gate validates
                         the promotion into a start lane only; never drags
                         work backward)
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import door_reads  # noqa: E402,F401 — bound to the real linear_ops before a fake stands in (DRE-9311)
import validate_card  # noqa: E402


class FakeLinear:
    """Stub of the linear_ops module surface cmd_gate touches."""

    def __init__(self, state, description, labels, title="A card",
                 children=0, project=None):
        self._state = state
        self._description = description
        self._labels = list(labels)
        self._title = title
        self._children = children
        self._project = project
        self.comments: list[tuple[str, str]] = []
        self.states: list[tuple[str, str]] = []
        self.added_labels: list[tuple[str, str]] = []
        self.descriptions: list[tuple[str, str]] = []

    def get_issue(self, identifier):
        return {"id": "x", "identifier": identifier, "state": {"name": self._state}}

    def gql(self, query, variables=None):
        card = {
            "title": self._title,
            "description": self._description,
            "labels": {"nodes": [{"name": n} for n in self._labels]},
            "children": {"nodes": [{"id": i} for i in range(self._children)]},
            "project": ({"name": self._project} if self._project else None),
        }
        if "numbers" in (variables or {}):
            # The gate's card read is the read door's Linear copy (DRE-9311):
            # the card's node, carrying its identifier, in `issues.nodes`.
            return {"issues": {"nodes": [
                {"identifier": f"DRE-{variables['numbers'][0]}", **card}]}}
        return {"issue": card}

    def cmd_comment(self, identifier, body):
        self.comments.append((identifier, body))

    def cmd_state(self, identifier, state):
        self.states.append((identifier, state))

    def add_label(self, identifier, label):
        self.added_labels.append((identifier, label))
        self._labels.append(label)

    def set_description(self, identifier, body):
        self.descriptions.append((identifier, body))
        self._description = body


class GateBehaviorTest(unittest.TestCase):
    def _run(self, fake) -> bool:
        # cmd_gate does `import linear_ops` lazily; inject the fake.
        emitted = {}
        with mock.patch.dict(sys.modules, {"linear_ops": fake}), mock.patch.object(
            validate_card, "_emit", lambda b: emitted.__setitem__("bounced", b)
        ):
            validate_card.cmd_gate("DRE-999")
        return emitted["bounced"]

    def test_clean_card_proceeds(self):
        fake = FakeLinear("In Progress", "**Repo:** atlas", ["agent:engineer"])
        self.assertFalse(self._run(fake))
        self.assertEqual(fake.comments, [])
        self.assertEqual(fake.states, [])

    def test_missing_repo_not_inferable_bounces(self):
        # No **Repo:** line, no repo:/initiative: label, no project → the one
        # case the fix-first gate still bounces (can't guess a repo).
        fake = FakeLinear("In Progress", "no repo line", ["agent:engineer"], project=None)
        self.assertTrue(self._run(fake))
        self.assertEqual(fake.states, [("DRE-999", "Planning")])
        self.assertIn("Repo:", fake.comments[0][1])
        self.assertIn("Returned to Planning", fake.comments[0][1])
        self.assertNotIn("move to Todo again", fake.comments[0][1])

    def test_missing_agent_label_is_auto_fixed_not_bounced(self):
        # Behavior change (fix-first): a card with a resolvable repo but no agent
        # label is REPAIRED (engineer inferred) and proceeds — no longer bounced.
        fake = FakeLinear("In Progress", "**Repo:** atlas", [], title="Fix it")
        self.assertFalse(self._run(fake))
        self.assertIn(("DRE-999", "agent:engineer"), fake.added_labels)
        self.assertEqual(fake.states, [])

    def test_already_in_review_untouched(self):
        # A card already past the start lanes is NEVER bounced, even if
        # malformed. In Progress is a start lane since DRE-7110 and is gated
        # (tests/test_validate_card_start_lanes.py).
        fake = FakeLinear("In Review", "no repo, no labels", [])
        self.assertFalse(self._run(fake))
        self.assertEqual(fake.comments, [])
        self.assertEqual(fake.states, [])

    def test_in_qa_untouched(self):
        fake = FakeLinear("In QA", "", [])
        self.assertFalse(self._run(fake))
        self.assertEqual(fake.states, [])

    def test_planner_triage_clean_proceeds(self):
        # agent:planner epics enter via Triage (the planner-triage path).
        fake = FakeLinear("Triage", "**Repo:** atlas", ["agent:planner"])
        self.assertFalse(self._run(fake))
        self.assertEqual(fake.states, [])

    def test_triage_uninferable_repo_bounces(self):
        # Triage planner card, no repo and nothing to infer one from → bounce.
        fake = FakeLinear("Triage", "no repo", ["agent:planner"], project=None)
        self.assertTrue(self._run(fake))
        self.assertEqual(fake.states, [("DRE-999", "Planning")])


if __name__ == "__main__":
    unittest.main()
