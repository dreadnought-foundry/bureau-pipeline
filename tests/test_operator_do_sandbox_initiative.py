"""A machine step marks a demo or proof initiative sandbox, or retires it (DRE-10355).

`operator_do.py linear sandbox-initiative-mark "<initiative>"` and
`linear sandbox-initiative-retire "<initiative>"` are what the two
`linear-admin` ops of `config/operator-do.json` render to. Each finds the one
non-archived initiative named exactly that and the existing `sandbox`
initiative label, sends one `initiativeUpdate` that adds the label beside the
initiative's own (retire also sets status `Canceled`), reads the initiative
back and exits 0 only when the read-back shows it. Nothing is archived,
deleted or created. Linear is stubbed throughout: no test reaches it.

Run: cd bureau-pipeline && python3 -m pytest tests/test_operator_do_sandbox_initiative.py -v
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import linear_ops  # noqa: E402
import operator_do  # noqa: E402

MODULE_PATH = ROOT / "scripts" / "operator_do.py"
LINEAR_SECRET = "lin_api_thisIsTheTestsOwnLinearKey0001"
DESK = "Demo · Desk"
SANDBOX = {"id": "lbl-sandbox", "name": "sandbox"}
DEMO_LABEL = {"id": "lbl-demo", "name": "demo"}
COMMANDS = ("sandbox-initiative-mark", "sandbox-initiative-retire")


@pytest.fixture(autouse=True)
def _sealed(monkeypatch):
    """No test reads the runner's own key, and none reaches Linear unstubbed."""
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)

    def no_linear(*args, **kwargs):
        raise AssertionError("a test reached Linear without stubbing the read")
    monkeypatch.setattr(linear_ops, "gql", no_linear)


def _initiative(iid="i-1", name=DESK, status="Active", labels=(DEMO_LABEL,), archived=None):
    return {"id": iid, "name": name, "status": status, "archivedAt": archived,
            "labels": {"nodes": [dict(label) for label in labels]}}


class StubLinear:
    """`linear_ops.gql` answering the lookup, the one update and the read-back."""

    def __init__(self, initiatives, labels=(SANDBOX,), refuse=None, success=True,
                 drop_on_read_back=False):
        self.initiatives = {i["id"]: i for i in initiatives}
        self.listed = list(initiatives)
        self.labels = [dict(label) for label in labels]
        self.refuse = refuse
        self.success = success
        self.drop_on_read_back = drop_on_read_back
        self.calls = []

    def __call__(self, query, variables=None, **kwargs):
        variables = variables or {}
        self.calls.append((query, variables))
        if query.lstrip().startswith("mutation"):
            assert "initiativeUpdate" in query
            if self.refuse:
                raise linear_ops.LinearError(self.refuse)
            if not self.success:
                return {"initiativeUpdate": {"success": False}}
            row = self.initiatives[variables["id"]]
            said = variables["input"]
            if "labelIds" in said:
                known = {label["id"]: label for label in
                         self.labels + [n for i in self.listed for n in i["labels"]["nodes"]]}
                row["labels"]["nodes"] = [known[lid] for lid in said["labelIds"]]
            if "status" in said:
                row["status"] = said["status"]
            return {"initiativeUpdate": {"success": True}}
        if "initiatives(" in query:
            return {"initiatives": {"nodes": self.listed},
                    "initiativeLabels": {"nodes": self.labels}}
        if "initiative(" in query:
            row = self.initiatives[variables["id"]]
            back = {**row, "labels": {"nodes": list(row["labels"]["nodes"])}}
            if self.drop_on_read_back:
                back["labels"] = {"nodes": []}
            return {"initiative": back}
        raise AssertionError(f"an unexpected Linear request: {query}")

    def mutations(self):
        return [c for c in self.calls if c[0].lstrip().startswith("mutation")]

    def reads(self):
        return [c for c in self.calls if not c[0].lstrip().startswith("mutation")]


def _run(monkeypatch, stub, command, name=DESK, key=True):
    if key:
        monkeypatch.setenv("LINEAR_API_KEY", LINEAR_SECRET)
    monkeypatch.setattr(linear_ops, "gql", stub)
    return operator_do.main(["linear", command, name])


# --- the write ----------------------------------------------------------------


def test_retire_adds_the_label_beside_the_initiatives_own_and_sets_canceled(monkeypatch,
                                                                            capsys):
    stub = StubLinear([_initiative()])
    assert _run(monkeypatch, stub, "sandbox-initiative-retire") == 0
    (query, variables), = stub.mutations()
    assert "initiativeUpdate" in query
    assert variables == {"id": "i-1", "input": {"labelIds": ["lbl-demo", "lbl-sandbox"],
                                                 "status": "Canceled"}}
    assert len(stub.reads()) == 2  # the lookup and the read-back
    assert stub.reads()[0][1]["name"] == DESK
    last = capsys.readouterr().out.splitlines()[-1]
    assert DESK in last and "Canceled" in last and "sandbox" in last and "demo" in last


def test_mark_adds_only_the_label_and_leaves_the_status_as_it_was(monkeypatch, capsys):
    stub = StubLinear([_initiative(name="Sandbox: Initiatives proof", status="Planned")])
    assert _run(monkeypatch, stub, "sandbox-initiative-mark",
                name="Sandbox: Initiatives proof") == 0
    (_query, variables), = stub.mutations()
    assert variables == {"id": "i-1", "input": {"labelIds": ["lbl-demo", "lbl-sandbox"]}}
    assert stub.initiatives["i-1"]["status"] == "Planned"
    last = capsys.readouterr().out.splitlines()[-1]
    assert "Planned" in last and "sandbox" in last


def test_retire_on_a_labeled_initiative_sets_only_the_status(monkeypatch):
    stub = StubLinear([_initiative(labels=(SANDBOX,))])
    assert _run(monkeypatch, stub, "sandbox-initiative-retire") == 0
    (_query, variables), = stub.mutations()
    assert variables == {"id": "i-1", "input": {"status": "Canceled"}}


# --- what it refuses, sending nothing -----------------------------------------


@pytest.mark.parametrize("command", COMMANDS)
def test_no_initiative_named_exactly_sends_nothing(monkeypatch, capsys, command):
    near = [_initiative(name=DESK.upper()), _initiative(iid="i-2", name=f"{DESK} 2"),
            _initiative(iid="i-3", archived="2026-12-01T00:00:00.000Z")]
    stub = StubLinear(near)
    assert _run(monkeypatch, stub, command) == 1
    assert stub.mutations() == []
    assert "no initiative" in capsys.readouterr().out


@pytest.mark.parametrize("command", COMMANDS)
def test_two_initiatives_named_exactly_sends_nothing(monkeypatch, capsys, command):
    stub = StubLinear([_initiative(), _initiative(iid="i-2")])
    assert _run(monkeypatch, stub, command) == 1
    assert stub.mutations() == []
    assert "2 initiatives" in capsys.readouterr().out


@pytest.mark.parametrize("labels", [(), ({"id": "lbl-x", "name": "Sandbox"},),
                                    ({"id": "lbl-y", "name": "sandbox-old"},)])
@pytest.mark.parametrize("command", COMMANDS)
def test_a_workspace_with_no_sandbox_initiative_label_sends_nothing(monkeypatch, capsys,
                                                                     command, labels):
    stub = StubLinear([_initiative()], labels=labels)
    assert _run(monkeypatch, stub, command) == 1
    assert stub.mutations() == []
    out = capsys.readouterr().out
    assert "no initiative label named exactly 'sandbox'" in out
    assert "none is created" in out


@pytest.mark.parametrize("command", COMMANDS)
def test_two_sandbox_labels_send_nothing(monkeypatch, command):
    stub = StubLinear([_initiative()], labels=(SANDBOX, {"id": "lbl-2", "name": "sandbox"}))
    assert _run(monkeypatch, stub, command) == 1
    assert stub.mutations() == []


@pytest.mark.parametrize("command", COMMANDS)
def test_without_a_linear_key_nothing_is_sent(monkeypatch, capsys, command):
    stub = StubLinear([_initiative()])
    assert _run(monkeypatch, stub, command, key=False) == 1
    assert stub.calls == []
    assert "no LINEAR_API_KEY" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["Forge", "DeltaSolv MVP", "demo · Desk"])
@pytest.mark.parametrize("command", COMMANDS)
def test_a_name_off_the_fixture_prefixes_sends_nothing(monkeypatch, capsys, command, name):
    stub = StubLinear([_initiative(name=name)])
    assert _run(monkeypatch, stub, command, name=name) == 1
    assert stub.calls == []
    assert "does not open" in capsys.readouterr().out


# --- Linear refusing, and the read-back ---------------------------------------


@pytest.mark.parametrize("command", COMMANDS)
def test_a_write_linear_refuses_exits_1_with_its_message_and_changes_nothing(monkeypatch,
                                                                             capsys, command):
    message = "Linear API returned 400: 'You do not have permission to update this initiative'"
    stub = StubLinear([_initiative()], refuse=message)
    assert _run(monkeypatch, stub, command) == 1
    assert message in capsys.readouterr().out
    assert stub.initiatives["i-1"]["status"] == "Active"
    assert stub.initiatives["i-1"]["labels"]["nodes"] == [DEMO_LABEL]
    assert len(stub.reads()) == 1  # the lookup, and no read-back


def test_an_update_answered_without_success_exits_1(monkeypatch, capsys):
    stub = StubLinear([_initiative()], success=False)
    assert _run(monkeypatch, stub, "sandbox-initiative-retire") == 1
    assert "refused by Linear" in capsys.readouterr().out


@pytest.mark.parametrize("command", COMMANDS)
def test_a_read_back_without_the_label_exits_1(monkeypatch, capsys, command):
    stub = StubLinear([_initiative()], drop_on_read_back=True)
    assert _run(monkeypatch, stub, command) == 1
    assert len(stub.mutations()) == 1
    assert "read back" in capsys.readouterr().out.splitlines()[-1]


# --- idempotent ---------------------------------------------------------------


@pytest.mark.parametrize("command,status", [("sandbox-initiative-mark", "Active"),
                                            ("sandbox-initiative-mark", "Canceled"),
                                            ("sandbox-initiative-retire", "Canceled")])
def test_an_initiative_already_in_the_wanted_state_sends_no_update(monkeypatch, capsys,
                                                                   command, status):
    stub = StubLinear([_initiative(status=status, labels=(DEMO_LABEL, SANDBOX))])
    assert _run(monkeypatch, stub, command) == 0
    assert stub.mutations() == []
    assert "already" in capsys.readouterr().out


def test_a_second_retire_sends_no_update(monkeypatch):
    stub = StubLinear([_initiative()])
    assert _run(monkeypatch, stub, "sandbox-initiative-retire") == 0
    assert _run(monkeypatch, stub, "sandbox-initiative-retire") == 0
    assert len(stub.mutations()) == 1


# --- nothing archived, deleted or created --------------------------------------


@pytest.mark.parametrize("command", COMMANDS)
def test_the_only_mutation_sent_is_the_initiative_update(monkeypatch, command):
    stub = StubLinear([_initiative()])
    assert _run(monkeypatch, stub, command) == 0
    (query, _variables), = stub.mutations()
    assert "initiativeUpdate(" in query
    for word in ("archive", "delete", "trash", "Create"):
        assert word.lower() not in query.lower(), word
    assert "trashed" not in str(_variables)


def test_no_mutation_in_the_module_archives_deletes_or_creates_an_initiative_or_a_label():
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    mutations = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                 and isinstance(n.value, str) and n.value.lstrip().startswith("mutation")]
    assert any("initiativeUpdate" in m for m in mutations)
    for text in mutations:
        lowered = text.lower()
        for word in ("initiativearchive", "initiativedelete", "initiativelabelcreate",
                     "trashed", "archive"):
            assert word not in lowered, (word, text)
