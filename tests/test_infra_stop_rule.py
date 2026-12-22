"""RED-first tests: the rule for which infrastructure changes wait for a person (DRE-10147).

The CEO's rule of 2026-12-11: "Anything we can roll back, it shouldn't wait."
A CloudFormation change set that only adds or modifies resources in place
proceeds unattended; one that removes a resource, or replaces one, stops for
him. The rule is data, once, in `config/infra-stop-rule.json`, and
`scripts/infra_stop_rule.py` is the one reader of it.

WHAT THESE TESTS PIN.

  * The rule file holds `stop_actions`, `stop_replacements` and `holds_data`,
    and the module reads its stop conditions from it: a rule handed in with
    no stop actions lets a `Remove` through, and the module's source names no
    replacement value that stops.
  * Every fixture in `tests/fixtures/infra_stop_rule/` classifies as the card
    says, in the shape `aws cloudformation describe-change-set` prints.
  * It fails closed: an unparseable file, an empty directory, no change sets
    and an `Action` it does not know are each a stop, with the reason named.
  * Nested stacks: every change set given is read, a delete inside a nested
    stack stops naming that stack, and a nested-stack `Modify` whose own
    change set was not given (or names none) stops as `nested change set not
    read`.
  * `fingerprint` and `recommend`, and the CLI's one `infra-change:` line with
    exit 0 for proceed and 3 for stop.

Run: cd bureau-pipeline && python3 -m pytest tests/test_infra_stop_rule.py -v
"""
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import infra_stop_rule  # noqa: E402

RULE = ROOT / "config" / "infra-stop-rule.json"
SCRIPT = ROOT / "scripts" / "infra_stop_rule.py"
DOC = ROOT / "docs" / "infra-stop-rule.md"
FIX = ROOT / "tests" / "fixtures" / "infra_stop_rule"

PARENT = "portico-app"
NESTED = "portico-app-DataStack-1Q2W3E4R5T6Y"
NOT_READ = "nested change set not read"

HOLDS_DATA_FLOOR = (
    "AWS::RDS::DBInstance", "AWS::RDS::DBCluster", "AWS::DynamoDB::Table",
    "AWS::S3::Bucket", "AWS::Cognito::UserPool", "AWS::SQS::Queue",
    "AWS::EFS::FileSystem", "AWS::Logs::LogGroup",
    "AWS::SecretsManager::Secret", "AWS::KMS::Key",
)


def load(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def load_dir(name: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((FIX / name).glob("*.json"))]


def parent_and_nested(name: str) -> tuple[dict, dict]:
    return (json.loads((FIX / name / "parent.json").read_text()),
            json.loads((FIX / name / "nested.json").read_text()))


def stop_keys(verdict) -> set[tuple[str, str, str, str]]:
    return {(s.stack, s.logical_id, s.type, s.why) for s in verdict.stops}


def run_cli(*paths: Path | str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "classify", *map(str, paths)],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT),
    )


# --- the rule file, and that the module reads it ----------------------------

def test_rule_file_holds_the_three_keys_and_a_readme():
    rule = json.loads(RULE.read_text())
    assert rule["stop_actions"] == ["Remove"]
    assert rule["stop_replacements"] == ["True", "Conditional"]
    assert set(HOLDS_DATA_FLOOR) <= set(rule["holds_data"])
    assert isinstance(rule["_readme"], str) and rule["_readme"].strip()


def test_module_reads_the_rule_from_that_file():
    assert infra_stop_rule.RULE_PATH.resolve() == RULE.resolve()
    rule = infra_stop_rule.load_rule()
    assert list(rule.stop_actions) == ["Remove"]
    assert list(rule.stop_replacements) == ["True", "Conditional"]
    assert set(HOLDS_DATA_FLOOR) <= set(rule.holds_data)


def test_no_stop_condition_is_written_in_the_module():
    """The module names CloudFormation's vocabulary once and no stop value.

    `Conditional` and `True` may appear only in the `KNOWN_REPLACEMENTS`
    vocabulary (what the reader can read), never compared against a change;
    no data-holding type appears at all. The two rule-swap tests below are the
    behavioral half of this criterion.
    """
    import ast
    tree = ast.parse(SCRIPT.read_text())
    vocab = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "KNOWN_REPLACEMENTS"
                     for t in n.targets)]
    assert len(vocab) == 1
    allowed = {id(n) for n in ast.walk(vocab[0].value)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value in ("True", "Conditional"):
            assert id(node) in allowed, (
                f"{node.value!r} at line {node.lineno} is a stop value written in code")
    source = SCRIPT.read_text()
    for rtype in HOLDS_DATA_FLOOR:
        assert rtype not in source, f"{rtype} is a holds_data entry written in code"


def test_a_rule_with_no_stop_conditions_lets_a_remove_through():
    """Behavior follows the rule handed in, not a copy in the code."""
    permissive = infra_stop_rule.Rule(stop_actions=(), stop_replacements=(),
                                      holds_data=())
    verdict = infra_stop_rule.classify([load("remove-and-replace.json")],
                                       rule=permissive)
    assert verdict.proceed is True
    assert verdict.stops == []


def test_a_rule_that_stops_on_modify_stops_an_in_place_change():
    strict = infra_stop_rule.Rule(stop_actions=("Remove", "Modify"),
                                  stop_replacements=(), holds_data=())
    verdict = infra_stop_rule.classify([load("add-and-modify.json")], rule=strict)
    assert verdict.proceed is False
    assert {s.logical_id for s in verdict.stops} == {"WorkerPolicy", "ApiFunction"}


# --- proceed ----------------------------------------------------------------

def test_add_and_modify_in_place_proceeds_iam_included():
    verdict = infra_stop_rule.classify([load("add-and-modify.json")])
    assert verdict.proceed is True
    assert verdict.stops == []
    types = {c.type for c in verdict.changes}
    assert {"AWS::IAM::Role", "AWS::IAM::Policy"} <= types
    assert len(verdict.changes) == 4


# --- stop: removed and replaced ---------------------------------------------

def test_remove_and_replace_stop_naming_each_resource():
    verdict = infra_stop_rule.classify([load("remove-and-replace.json")])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (PARENT, "LegacyAlarm", "AWS::CloudWatch::Alarm", "removed"),
        (PARENT, "SessionsTable", "AWS::DynamoDB::Table", "replaced"),
    }
    by_id = {s.logical_id: s for s in verdict.stops}
    assert by_id["LegacyAlarm"].action == "Remove"
    assert by_id["SessionsTable"].action == "Modify"
    assert by_id["SessionsTable"].replacement == "True"
    assert len(verdict.changes) == 3


def test_conditional_replacement_stops():
    verdict = infra_stop_rule.classify([load("conditional.json")])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (PARENT, "AppSecurityGroup", "AWS::EC2::SecurityGroup", "replaced"),
    }
    assert verdict.stops[0].replacement == "Conditional"


# --- fail closed -------------------------------------------------------------

def test_unknown_action_stops_with_the_action_named():
    verdict = infra_stop_rule.classify([load("unknown-action.json")])
    assert verdict.proceed is False
    [stop] = verdict.stops
    assert (stop.stack, stop.logical_id, stop.type) == (
        PARENT, "ArchiveBucket", "AWS::S3::Bucket")
    assert "unknown action" in stop.why and "Import" in stop.why
    assert stop.fail_closed is True


def test_no_change_sets_is_a_stop():
    verdict = infra_stop_rule.classify([])
    assert verdict.proceed is False
    [stop] = verdict.stops
    assert stop.why == "no change sets"
    assert stop.fail_closed is True


def test_unparseable_file_is_a_stop_naming_the_file(tmp_path):
    bad = tmp_path / "broken.json"
    bad.write_text("{ this is not json")
    verdict = infra_stop_rule.classify(infra_stop_rule.read_paths([bad]))
    assert verdict.proceed is False
    [stop] = verdict.stops
    assert stop.stack == str(bad)
    assert stop.why.startswith("unparseable file")
    assert stop.fail_closed is True


def test_json_that_is_not_a_change_set_is_a_stop(tmp_path):
    odd = tmp_path / "odd.json"
    odd.write_text(json.dumps({"Stacks": []}))
    verdict = infra_stop_rule.classify(infra_stop_rule.read_paths([odd]))
    assert verdict.proceed is False
    assert verdict.stops[0].why.startswith("unparseable file")


def test_a_change_with_no_resource_change_is_a_stop():
    cs = load("add-and-modify.json")
    cs["Changes"].append({"Type": "Resource"})
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    assert any(s.fail_closed for s in verdict.stops)


def test_a_truncated_change_set_is_a_stop():
    """A `NextToken` means the change set's pages were not all read."""
    cs = load("add-and-modify.json")
    cs["NextToken"] = "eyJwYWdlIjoyfQ=="
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    assert any("NextToken" in s.why for s in verdict.stops)


def test_an_unknown_replacement_value_is_a_stop():
    cs = load("add-and-modify.json")
    cs["Changes"][1]["ResourceChange"]["Replacement"] = "Maybe"
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    [stop] = verdict.stops
    assert stop.logical_id == "WorkerPolicy"
    assert "unknown replacement" in stop.why
    assert stop.fail_closed is True


def test_empty_directory_is_a_stop(tmp_path):
    verdict = infra_stop_rule.classify(infra_stop_rule.read_paths([tmp_path]))
    assert verdict.proceed is False
    assert verdict.stops[0].why == "no change sets"


def test_a_missing_path_is_a_stop(tmp_path):
    verdict = infra_stop_rule.classify(
        infra_stop_rule.read_paths([tmp_path / "absent.json"]))
    assert verdict.proceed is False
    assert verdict.stops[0].fail_closed is True


# --- nested stacks -----------------------------------------------------------

def test_nested_unread_stops_naming_parent_and_nested_logical_id():
    verdict = infra_stop_rule.classify([load("nested-unread.json")])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (PARENT, "DataStack", "AWS::CloudFormation::Stack", NOT_READ)}


def test_nested_remove_stops_naming_the_nested_stack_and_resource():
    verdict = infra_stop_rule.classify(load_dir("nested-remove"))
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (NESTED, "JobQueue", "AWS::SQS::Queue", "removed")}
    # every change in both change sets was read
    assert {c.stack for c in verdict.changes} == {PARENT, NESTED}
    assert len(verdict.changes) == 3


def test_nested_remove_is_found_in_either_order():
    verdict = infra_stop_rule.classify(load_dir("nested-remove")[::-1])
    assert stop_keys(verdict) == {
        (NESTED, "JobQueue", "AWS::SQS::Queue", "removed")}


def test_nested_modify_proceeds():
    verdict = infra_stop_rule.classify(load_dir("nested-modify"))
    assert verdict.proceed is True
    assert verdict.stops == []
    assert len(verdict.changes) == 3


def test_nested_modify_with_no_change_set_id_stops():
    parent, nested = parent_and_nested("nested-modify")
    del parent["Changes"][0]["ResourceChange"]["ChangeSetId"]
    verdict = infra_stop_rule.classify([parent, nested])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (PARENT, "DataStack", "AWS::CloudFormation::Stack", NOT_READ)}


def test_nested_change_set_given_alone_does_not_satisfy_another_id():
    parent, nested = parent_and_nested("nested-modify")
    nested["ChangeSetId"] = nested["ChangeSetId"].replace("7c2e1f90", "00000000")
    verdict = infra_stop_rule.classify([parent, nested])
    assert verdict.proceed is False
    assert (PARENT, "DataStack", "AWS::CloudFormation::Stack", NOT_READ) in stop_keys(verdict)


def test_removing_a_nested_stack_stops_like_any_resource():
    parent = load("nested-unread.json")
    rc = parent["Changes"][0]["ResourceChange"]
    rc["Action"] = "Remove"
    rc.pop("Replacement")
    rc.pop("ChangeSetId")
    verdict = infra_stop_rule.classify([parent])
    assert stop_keys(verdict) == {
        (PARENT, "DataStack", "AWS::CloudFormation::Stack", "removed")}


def test_adding_a_nested_stack_proceeds():
    parent = load("nested-unread.json")
    rc = parent["Changes"][0]["ResourceChange"]
    rc["Action"] = "Add"
    for key in ("Replacement", "ChangeSetId", "PhysicalResourceId"):
        rc.pop(key)
    verdict = infra_stop_rule.classify([parent])
    assert verdict.proceed is True


# --- fingerprint -------------------------------------------------------------

def test_fingerprint_is_order_independent():
    stops = infra_stop_rule.classify([load("remove-and-replace.json")]).stops
    assert len(stops) == 2
    assert infra_stop_rule.fingerprint(stops) == infra_stop_rule.fingerprint(stops[::-1])
    assert re.fullmatch(r"[0-9a-f]{64}", infra_stop_rule.fingerprint(stops))


def test_fingerprint_is_the_same_across_two_commits():
    first = load("remove-and-replace.json")
    second = copy.deepcopy(first)
    second["ChangeSetName"] = "deploy-91be04d"
    second["ChangeSetId"] = second["ChangeSetId"].replace("deploy-7f3c2a1", "deploy-91be04d")
    second["Description"] = "portico release 91be04d"
    second["CreationTime"] = "2026-12-12T09:15:40.000000+00:00"
    a = infra_stop_rule.classify([first]).stops
    b = infra_stop_rule.classify([second]).stops
    assert infra_stop_rule.fingerprint(a) == infra_stop_rule.fingerprint(b)


def test_fingerprint_differs_when_a_stop_is_added():
    cs = load("remove-and-replace.json")
    before = infra_stop_rule.classify([cs]).stops
    more = copy.deepcopy(cs)
    more["Changes"].append(copy.deepcopy(more["Changes"][1]))
    more["Changes"][-1]["ResourceChange"]["LogicalResourceId"] = "OtherAlarm"
    after = infra_stop_rule.classify([more]).stops
    assert len(after) == len(before) + 1
    assert infra_stop_rule.fingerprint(after) != infra_stop_rule.fingerprint(before)


# --- recommend ---------------------------------------------------------------

def test_recommend_holds_when_a_stopping_type_holds_data():
    stops = infra_stop_rule.classify([load("remove-and-replace.json")]).stops
    assert infra_stop_rule.recommend(stops) == "hold"  # AWS::DynamoDB::Table


def test_recommend_deploys_when_no_stopping_type_holds_data():
    stops = infra_stop_rule.classify([load("conditional.json")]).stops
    assert infra_stop_rule.recommend(stops) == "deploy"  # AWS::EC2::SecurityGroup
    alarm_only = [s for s in infra_stop_rule.classify(
        [load("remove-and-replace.json")]).stops if s.logical_id == "LegacyAlarm"]
    assert infra_stop_rule.recommend(alarm_only) == "deploy"


def test_recommend_holds_on_a_nested_delete_of_a_data_type():
    stops = infra_stop_rule.classify(load_dir("nested-remove")).stops
    assert infra_stop_rule.recommend(stops) == "hold"  # AWS::SQS::Queue


@pytest.mark.parametrize("make", [
    lambda tmp: infra_stop_rule.classify([load("nested-unread.json")]).stops,
    lambda tmp: infra_stop_rule.classify([load("unknown-action.json")]).stops,
    lambda tmp: infra_stop_rule.classify([]).stops,
], ids=["nested-unread", "unknown-action", "no-change-sets"])
def test_recommend_holds_on_every_fail_closed_stop(make, tmp_path):
    assert infra_stop_rule.recommend(make(tmp_path)) == "hold"


def test_recommend_holds_on_an_unparseable_file(tmp_path):
    bad = tmp_path / "broken.json"
    bad.write_text("not json")
    stops = infra_stop_rule.classify(infra_stop_rule.read_paths([bad])).stops
    assert infra_stop_rule.recommend(stops) == "hold"


def test_recommend_reads_holds_data_from_the_rule():
    stops = infra_stop_rule.classify([load("conditional.json")]).stops
    rule = infra_stop_rule.Rule(stop_actions=("Remove",),
                                stop_replacements=(),
                                holds_data=("AWS::EC2::SecurityGroup",))
    assert infra_stop_rule.recommend(stops, rule=rule) == "hold"


# --- CLI ---------------------------------------------------------------------

LINE = re.compile(r"^infra-change: (proceed|stop) — ")


def _one_line(proc: subprocess.CompletedProcess) -> str:
    lines = proc.stdout.splitlines()
    assert len(lines) == 1, proc.stdout + proc.stderr
    assert LINE.match(lines[0]), lines[0]
    return lines[0]


def test_cli_add_and_modify_proceeds():
    proc = run_cli(FIX / "add-and-modify.json")
    assert proc.returncode == 0, proc.stderr
    assert _one_line(proc) == "infra-change: proceed — 4 changes (2 added, 2 modified)"


def test_cli_remove_and_replace_stops():
    proc = run_cli(FIX / "remove-and-replace.json")
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc) == (
        "infra-change: stop — 2 would delete: "
        "portico-app/LegacyAlarm (AWS::CloudWatch::Alarm, removed), "
        "portico-app/SessionsTable (AWS::DynamoDB::Table, replaced)")


def test_cli_conditional_stops():
    proc = run_cli(FIX / "conditional.json")
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc) == (
        "infra-change: stop — 1 would delete: "
        "portico-app/AppSecurityGroup (AWS::EC2::SecurityGroup, replaced)")


def test_cli_unknown_action_stops():
    proc = run_cli(FIX / "unknown-action.json")
    assert proc.returncode == 3, proc.stderr
    line = _one_line(proc)
    assert line.startswith("infra-change: stop — 1 would delete: "
                           "portico-app/ArchiveBucket (AWS::S3::Bucket, unknown action")
    assert "Import" in line


def test_cli_nested_unread_stops():
    proc = run_cli(FIX / "nested-unread.json")
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc) == (
        "infra-change: stop — 1 would delete: "
        "portico-app/DataStack (AWS::CloudFormation::Stack, nested change set not read)")


def test_cli_nested_remove_directory_stops():
    proc = run_cli(FIX / "nested-remove")
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc) == (
        "infra-change: stop — 1 would delete: "
        f"{NESTED}/JobQueue (AWS::SQS::Queue, removed)")


def test_cli_nested_modify_directory_proceeds():
    proc = run_cli(FIX / "nested-modify")
    assert proc.returncode == 0, proc.stderr
    assert _one_line(proc) == "infra-change: proceed — 3 changes (1 added, 2 modified)"


def test_cli_parent_and_nested_files_named_separately_proceed():
    proc = run_cli(FIX / "nested-modify" / "parent.json",
                   FIX / "nested-modify" / "nested.json")
    assert proc.returncode == 0, proc.stderr


def test_cli_empty_directory_stops(tmp_path):
    proc = run_cli(tmp_path)
    assert proc.returncode == 3, proc.stderr
    assert "no change sets" in _one_line(proc)


def test_cli_unparseable_file_stops(tmp_path):
    bad = tmp_path / "broken.json"
    bad.write_text("{")
    proc = run_cli(bad)
    assert proc.returncode == 3, proc.stderr
    assert "unparseable file" in _one_line(proc)


def test_cli_no_paths_stops():
    proc = run_cli()
    assert proc.returncode == 3, proc.stderr
    assert "no change sets" in _one_line(proc)


# --- the doc -----------------------------------------------------------------

def test_doc_states_the_rule_its_source_nested_stacks_and_one_copy():
    text = DOC.read_text()
    assert "Anything we can roll back, it shouldn't wait." in text
    assert "2026-12-11" in text
    assert "config/infra-stop-rule.json" in text
    lowered = text.lower()
    assert "nested stack" in lowered
    assert "nested change set not read" in lowered
    assert "only copy" in lowered


# --- review findings, attempt 1 ----------------------------------------------
# A change set CloudFormation has not finished computing has no changes to
# read; reading it as proceed would let a delete through unseen. The same
# change set handed in twice is one set of stopping resources, not two.

def _not_ready(status: str | None, execution: str | None) -> dict:
    cs = load("add-and-modify.json")
    cs["Changes"] = []
    for key, value in (("Status", status), ("ExecutionStatus", execution)):
        if value is None:
            cs.pop(key, None)
        else:
            cs[key] = value
    return cs


@pytest.mark.parametrize("status, execution", [
    ("CREATE_IN_PROGRESS", "UNAVAILABLE"),
    ("CREATE_PENDING", "UNAVAILABLE"),
    ("FAILED", "UNAVAILABLE"),
], ids=["in-progress", "pending", "failed"])
def test_a_change_set_not_ready_is_a_fail_closed_stop(status, execution):
    verdict = infra_stop_rule.classify([_not_ready(status, execution)])
    assert verdict.proceed is False
    assert all(s.fail_closed for s in verdict.stops)
    assert any("not ready" in s.why and status in s.why for s in verdict.stops)
    assert infra_stop_rule.recommend(verdict.stops) == "hold"


def test_a_change_set_with_changes_but_not_available_still_stops():
    cs = load("add-and-modify.json")
    cs["ExecutionStatus"] = "EXECUTE_COMPLETE"
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    assert any("not ready" in s.why and "EXECUTE_COMPLETE" in s.why
               for s in verdict.stops)


@pytest.mark.parametrize("missing", ["Status", "ExecutionStatus"])
def test_a_change_set_with_no_status_is_a_stop(missing):
    cs = load("add-and-modify.json")
    del cs[missing]
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    assert any(s.fail_closed and "not ready" in s.why for s in verdict.stops)


def test_a_ready_change_set_with_no_changes_is_a_stop():
    """CloudFormation never makes an available change set with no changes."""
    verdict = infra_stop_rule.classify([_not_ready("CREATE_COMPLETE", "AVAILABLE")])
    assert verdict.proceed is False
    [stop] = verdict.stops
    assert stop.why == "no changes read"
    assert stop.fail_closed is True
    assert infra_stop_rule.recommend(verdict.stops) == "hold"


def test_cli_a_change_set_not_ready_exits_3(tmp_path):
    path = tmp_path / "in-progress.json"
    path.write_text(json.dumps(_not_ready("CREATE_IN_PROGRESS", "UNAVAILABLE")))
    proc = run_cli(path)
    assert proc.returncode == 3, proc.stderr
    assert "not ready" in _one_line(proc)


def test_readiness_is_module_vocabulary_not_a_rule_key():
    assert infra_stop_rule.READY_STATUS == "CREATE_COMPLETE"
    assert infra_stop_rule.READY_EXECUTION == "AVAILABLE"
    rule = json.loads(RULE.read_text())
    assert set(rule) == {"_readme", *infra_stop_rule.RULE_KEYS}


def test_the_same_change_set_twice_counts_once():
    cs = load("remove-and-replace.json")
    once = infra_stop_rule.classify([cs])
    twice = infra_stop_rule.classify([cs, copy.deepcopy(cs)])
    assert twice.stops == once.stops
    assert twice.changes == once.changes
    assert infra_stop_rule.fingerprint(twice.stops) == infra_stop_rule.fingerprint(once.stops)


def test_two_different_change_sets_under_one_id_is_a_stop():
    """Dropping the second would hide whatever it holds; refuse instead."""
    first = load("add-and-modify.json")
    second = load("remove-and-replace.json")
    second["ChangeSetId"] = first["ChangeSetId"]
    verdict = infra_stop_rule.classify([first, second])
    assert verdict.proceed is False
    assert any(s.fail_closed and "same ChangeSetId" in s.why for s in verdict.stops)


def test_fingerprint_ignores_a_repeated_stop():
    stops = infra_stop_rule.classify([load("remove-and-replace.json")]).stops
    assert infra_stop_rule.fingerprint(stops + stops) == infra_stop_rule.fingerprint(stops)


def test_cli_a_directory_and_a_file_inside_it_count_once(tmp_path):
    (tmp_path / "remove-and-replace.json").write_text(
        (FIX / "remove-and-replace.json").read_text())
    proc = run_cli(tmp_path, tmp_path / "remove-and-replace.json")
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc).startswith("infra-change: stop — 2 would delete: ")


def test_a_nested_modify_naming_its_own_change_set_is_not_read():
    """A change set cannot stand in for the nested one it points at."""
    parent = load("nested-unread.json")
    parent["Changes"][0]["ResourceChange"]["ChangeSetId"] = parent["ChangeSetId"]
    verdict = infra_stop_rule.classify([parent])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (PARENT, "DataStack", "AWS::CloudFormation::Stack", NOT_READ)}


def test_in_place_is_not_promised_as_a_dead_constant():
    assert not hasattr(infra_stop_rule, "IN_PLACE")


def test_holds_data_carries_the_other_stateful_types():
    rule = json.loads(RULE.read_text())
    assert {"AWS::SSM::Parameter", "AWS::EC2::Volume",
            "AWS::ElastiCache::ReplicationGroup", "AWS::ElastiCache::CacheCluster",
            "AWS::OpenSearchService::Domain", "AWS::Redshift::Cluster",
            } <= set(rule["holds_data"])


def test_doc_names_every_fail_closed_reason():
    lowered = DOC.read_text().lower()
    for phrase in ("not ready", "no changes read", "nexttoken",
                   "replacement", "same changesetid"):
        assert phrase in lowered, phrase


# --- review findings, attempt 2 ----------------------------------------------
# An empty list of changes is a read problem per change set, not only when
# every change set given is empty: an inner stack's list handed over empty has
# not been read, and must not satisfy the parent's `Modify` of that stack.

def _nested_remove_with_nested_emptied() -> list[dict]:
    parent, nested = parent_and_nested("nested-remove")
    nested["Changes"] = []
    return [parent, nested]


def test_a_nested_change_set_handed_over_empty_stops():
    verdict = infra_stop_rule.classify(_nested_remove_with_nested_emptied())
    assert verdict.proceed is False
    assert verdict.stops and all(s.fail_closed for s in verdict.stops)
    assert infra_stop_rule.recommend(verdict.stops) == "hold"
    keys = stop_keys(verdict)
    assert (PARENT, "DataStack", "AWS::CloudFormation::Stack", NOT_READ) in keys
    assert (NESTED, "", "", "no changes read") in keys


def test_cli_a_nested_change_set_handed_over_empty_exits_3(tmp_path):
    for cs in _nested_remove_with_nested_emptied():
        name = "nested.json" if cs["StackName"] == NESTED else "parent.json"
        (tmp_path / name).write_text(json.dumps(cs))
    proc = run_cli(tmp_path)
    assert proc.returncode == 3, proc.stderr
    line = _one_line(proc)
    assert NOT_READ in line and "no changes read" in line


def test_an_empty_change_set_beside_a_full_one_stops():
    full = load("add-and-modify.json")
    empty = load("conditional.json")
    empty["ChangeSetId"] = empty["ChangeSetId"].replace("deploy-7f3c2a1", "deploy-empty")
    empty["Changes"] = []
    verdict = infra_stop_rule.classify([full, empty])
    assert verdict.proceed is False
    [stop] = verdict.stops
    assert (stop.stack, stop.why, stop.fail_closed) == (PARENT, "no changes read", True)


def test_the_same_change_set_with_no_id_twice_counts_once():
    cs = load("remove-and-replace.json")
    del cs["ChangeSetId"]
    once = infra_stop_rule.classify([cs])
    twice = infra_stop_rule.classify([cs, copy.deepcopy(cs)])
    assert twice.stops == once.stops
    assert twice.changes == once.changes


def test_a_change_set_not_ready_has_its_changes_left_unread():
    cs = load("remove-and-replace.json")
    cs["ExecutionStatus"] = "UNAVAILABLE"
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    assert verdict.changes == []
    [stop] = verdict.stops
    assert "not ready" in stop.why and stop.fail_closed is True


def test_a_nested_change_set_pointing_at_another_parent_is_not_read():
    parent, nested = parent_and_nested("nested-modify")
    nested["ParentChangeSetId"] = nested["ParentChangeSetId"].replace(
        "4b1d9c2e", "00000000")
    verdict = infra_stop_rule.classify([parent, nested])
    assert verdict.proceed is False
    assert (PARENT, "DataStack", "AWS::CloudFormation::Stack", NOT_READ) in stop_keys(verdict)


def test_the_doc_and_docstring_say_an_empty_list_stops_on_its_own():
    for text in (DOC.read_text(), infra_stop_rule.__doc__):
        assert "between them" not in text


# --- task-definition replacements are routine (DRE-10948) --------------------
# The CEO's decision of 2026-12-15: a new ECS task-definition revision is a
# replacement CloudFormation reports on every release, holds no data, and is
# rolled back by deploying the previous revision, so it deploys on its own.
# A removed task definition, and any replaced type in `holds_data`, still stop.

TASKDEF = "AWS::ECS::TaskDefinition"
CDK_METADATA = "AWS::CDK::Metadata"
WAF_ASSOC = "AWS::WAFv2::WebACLAssociation"
DELTASOLV = "deltasolv-app"


def _rc(logical: str, rtype: str, action: str = "Modify",
        replacement: str | None = "True") -> dict:
    rc = {"Action": action, "LogicalResourceId": logical, "ResourceType": rtype,
          "PhysicalResourceId": f"arn:aws:physical/{logical}"}
    if action == "Modify":
        rc["Replacement"] = replacement
    return {"Type": "Resource", "ResourceChange": rc}


def _change_set(*items: dict, stack: str = DELTASOLV, name: str = "deploy-a1b2c3d") -> dict:
    return {
        "StackName": stack, "ChangeSetName": name,
        "ChangeSetId": f"arn:aws:cloudformation:us-west-2:111111111111:changeSet/{name}/1",
        "Status": "CREATE_COMPLETE", "ExecutionStatus": "AVAILABLE",
        "Changes": list(items),
    }


def _dre_10944() -> dict:
    """DRE-10944's change set, rebuilt from the four replaced resources that
    card names: two task definitions and two WAF web ACL associations. No copy
    of the original is in the repository; the in-place changes beside them are
    what a release carries."""
    return _change_set(
        _rc("ApiTaskDefinition", TASKDEF),
        _rc("WorkerTaskDefinition", TASKDEF),
        _rc("ApiWebAclAssociation", WAF_ASSOC),
        _rc("ConsoleWebAclAssociation", WAF_ASSOC),
        _rc("ApiService", "AWS::ECS::Service", replacement="False"),
        _rc("WorkerService", "AWS::ECS::Service", replacement="False"),
    )


def test_rule_file_lists_task_definitions_and_cdk_metadata_as_routine_and_nothing_else():
    rule = json.loads(RULE.read_text())
    assert rule["routine_replacements"] == [TASKDEF, CDK_METADATA]
    readme = rule["_readme"]
    assert "routine_replacements" in readme
    assert "2026-12-15" in readme
    assert "the CEO" in readme


def test_the_rule_file_names_no_person():
    """bureau-pipeline is public: the file says "the CEO", never a name."""
    text = RULE.read_text().lower()
    for name in ("sid", "conklin"):
        assert not re.search(rf"\b{name}\b", text), name


def test_module_reads_routine_replacements_from_the_file():
    assert "routine_replacements" in infra_stop_rule.RULE_KEYS
    assert infra_stop_rule.load_rule().routine_replacements == (TASKDEF, CDK_METADATA)
    for rtype in (TASKDEF, CDK_METADATA):
        assert rtype not in SCRIPT.read_text(), f"a routine type written in code: {rtype}"


@pytest.mark.parametrize("replacement", ["True", "Conditional"])
def test_a_change_set_whose_only_stops_were_task_definitions_proceeds(replacement):
    cs = _change_set(_rc("ApiTaskDefinition", TASKDEF, replacement=replacement),
                     _rc("WorkerTaskDefinition", TASKDEF, replacement=replacement),
                     _rc("ApiService", "AWS::ECS::Service", replacement="False"))
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is True
    assert verdict.stops == []
    assert len(verdict.changes) == 3


def test_cli_a_change_set_of_replaced_task_definitions_proceeds(tmp_path):
    path = tmp_path / "release.json"
    path.write_text(json.dumps(_change_set(_rc("ApiTaskDefinition", TASKDEF),
                                           _rc("WorkerTaskDefinition", TASKDEF))))
    proc = run_cli(path)
    assert proc.returncode == 0, proc.stderr
    assert _one_line(proc) == "infra-change: proceed — 2 changes (0 added, 2 modified)"


def test_the_routine_list_follows_the_rule_handed_in():
    """With no routine list, a replaced task definition stops as it did."""
    rule = infra_stop_rule.load_rule()
    without = infra_stop_rule.Rule(stop_actions=rule.stop_actions,
                                   stop_replacements=rule.stop_replacements,
                                   holds_data=rule.holds_data,
                                   routine_replacements=())
    verdict = infra_stop_rule.classify([_change_set(_rc("ApiTaskDefinition", TASKDEF))],
                                       rule=without)
    assert stop_keys(verdict) == {(DELTASOLV, "ApiTaskDefinition", TASKDEF, "replaced")}


def test_dre_10944_replayed_stops_naming_only_its_two_waf_associations():
    verdict = infra_stop_rule.classify([_dre_10944()])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (DELTASOLV, "ApiWebAclAssociation", WAF_ASSOC, "replaced"),
        (DELTASOLV, "ConsoleWebAclAssociation", WAF_ASSOC, "replaced"),
    }
    assert len(verdict.changes) == 6
    assert infra_stop_rule.recommend(verdict.stops) == "deploy"


def test_cli_dre_10944_replayed_names_only_the_waf_associations(tmp_path):
    path = tmp_path / "dre-10944.json"
    path.write_text(json.dumps(_dre_10944()))
    proc = run_cli(path)
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc) == (
        "infra-change: stop — 2 would delete: "
        f"{DELTASOLV}/ApiWebAclAssociation ({WAF_ASSOC}, replaced), "
        f"{DELTASOLV}/ConsoleWebAclAssociation ({WAF_ASSOC}, replaced)")


def test_a_removed_task_definition_still_stops():
    cs = _change_set(_rc("ApiTaskDefinition", TASKDEF),
                     _rc("LegacyTaskDefinition", TASKDEF, action="Remove"))
    verdict = infra_stop_rule.classify([cs])
    assert TASKDEF in infra_stop_rule.load_rule().routine_replacements
    assert verdict.proceed is False
    assert stop_keys(verdict) == {(DELTASOLV, "LegacyTaskDefinition", TASKDEF, "removed")}


def test_a_replaced_data_type_still_stops_with_hold_under_the_routine_list():
    rule = infra_stop_rule.load_rule()
    assert rule.routine_replacements, "the routine list is in force"
    assert rule.holds_data
    for rtype in rule.holds_data:
        cs = _change_set(_rc("ApiTaskDefinition", TASKDEF), _rc("Store", rtype))
        verdict = infra_stop_rule.classify([cs], rule=rule)
        assert stop_keys(verdict) == {(DELTASOLV, "Store", rtype, "replaced")}, rtype
        assert infra_stop_rule.recommend(verdict.stops, rule=rule) == "hold", rtype


def _rule_file(tmp_path, **changes) -> Path:
    data = json.loads(RULE.read_text())
    data.update(changes)
    path = tmp_path / "infra-stop-rule.json"
    path.write_text(json.dumps(data))
    return path


def test_a_type_both_routine_and_holding_data_fails_to_load_by_name(tmp_path):
    path = _rule_file(tmp_path, routine_replacements=[TASKDEF, "AWS::S3::Bucket"])
    with pytest.raises(infra_stop_rule.RuleError) as raised:
        infra_stop_rule.load_rule(path)
    assert "AWS::S3::Bucket" in str(raised.value)
    assert TASKDEF not in str(raised.value)


def test_a_rule_built_with_a_type_both_routine_and_holding_data_is_refused():
    with pytest.raises(infra_stop_rule.RuleError, match="AWS::S3::Bucket"):
        infra_stop_rule.Rule(stop_actions=("Remove",), stop_replacements=("True",),
                             holds_data=("AWS::S3::Bucket",),
                             routine_replacements=("AWS::S3::Bucket",))


def test_a_rule_file_with_no_routine_list_fails_to_load(tmp_path):
    data = json.loads(RULE.read_text())
    data.pop("routine_replacements", None)
    path = tmp_path / "infra-stop-rule.json"
    path.write_text(json.dumps(data))
    with pytest.raises(infra_stop_rule.RuleError, match="routine_replacements"):
        infra_stop_rule.load_rule(path)


def test_doc_says_task_definition_replacements_are_routine():
    text = DOC.read_text()
    lowered = text.lower()
    assert "routine_replacements" in text
    assert "2026-12-15" in text
    assert "task definition" in lowered
    assert "removing a task definition still stops" in lowered


# --- routine replacements inside a nested stack, and what the proceed says ----

def _nested_pair(*items: dict) -> list[dict]:
    """A parent whose one change is an inner stack, and that inner stack's own
    change set holding `items`."""
    inner = _change_set(*items, stack=f"{DELTASOLV}-AppStack-X", name="inner-a1b2c3d")
    stack = _rc("AppStack", "AWS::CloudFormation::Stack", replacement="False")
    stack["ResourceChange"]["ChangeSetId"] = inner["ChangeSetId"]
    parent = _change_set(stack)
    inner["ParentChangeSetId"] = parent["ChangeSetId"]
    return [parent, inner]


def test_a_routine_replacement_inside_a_nested_stack_proceeds_and_is_named():
    verdict = infra_stop_rule.classify(_nested_pair(_rc("ApiTaskDefinition", TASKDEF)))
    assert verdict.proceed is True
    assert verdict.stops == []
    assert [(c.stack, c.logical_id, c.type) for c in verdict.routine] == [
        (f"{DELTASOLV}-AppStack-X", "ApiTaskDefinition", TASKDEF)]


def test_a_removed_task_definition_inside_a_nested_stack_still_stops():
    verdict = infra_stop_rule.classify(
        _nested_pair(_rc("ApiTaskDefinition", TASKDEF, action="Remove", replacement=None)))
    assert verdict.proceed is False
    assert stop_keys(verdict) == {
        (f"{DELTASOLV}-AppStack-X", "ApiTaskDefinition", TASKDEF, "removed")}
    assert verdict.routine == []


def test_an_unread_nested_stack_still_stops_beside_a_routine_replacement():
    parent, _ = _nested_pair(_rc("ApiTaskDefinition", TASKDEF))
    parent["Changes"].append(_rc("ApiTaskDefinition", TASKDEF))
    verdict = infra_stop_rule.classify([parent])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {(DELTASOLV, "AppStack", "AWS::CloudFormation::Stack",
                                   NOT_READ)}


def test_the_proceed_clause_says_nothing_replaced_only_when_nothing_was():
    plain = infra_stop_rule.classify([_change_set(
        _rc("ApiService", "AWS::ECS::Service", replacement="False"))])
    assert plain.routine == []
    assert infra_stop_rule.proceed_clause(plain) == "none deletes or replaces anything"
    routine = infra_stop_rule.classify([_change_set(
        _rc("ApiTaskDefinition", TASKDEF), _rc("WorkerTaskDefinition", TASKDEF,
                                               replacement="Conditional"))])
    assert infra_stop_rule.proceed_clause(routine) == (
        "none deletes anything, 2 routine replacements allowed: "
        f"{DELTASOLV}/ApiTaskDefinition ({TASKDEF}), "
        f"{DELTASOLV}/WorkerTaskDefinition ({TASKDEF})")


def test_a_replacement_that_stops_is_never_counted_routine():
    verdict = infra_stop_rule.classify([_dre_10944()])
    assert {c.logical_id for c in verdict.routine} == {
        "ApiTaskDefinition", "WorkerTaskDefinition"}


def test_the_doc_s_nested_section_carves_out_the_task_definition():
    nested = DOC.read_text().split("## Nested stacks", 1)[1].split("\n## ", 1)[0]
    assert "task definition" in nested
    assert "Removing" in nested or "removed" in nested


# --- CDK's own metadata record is routine too (DRE-11244) --------------------
# The CEO's decision of 2026-12-17 ("yes on 11244"): `AWS::CDK::Metadata` is
# the record CDK keeps of which construct types a stack uses. It holds no
# data, nothing reads it at run time, and it changes whenever a stack gains a
# new kind of resource, so replacing it deploys on its own. DRE-11243 is the
# stop it caused: DeltaSolv's deploy of 2026-12-16 waited on
# `deltasolv/CDKMetadata`, `Modify`, `Replacement` `Conditional`, beside
# adds and in-place modifies. A Remove of it, and any other replaced or
# removed resource beside it, still stop.

def _dre_11243(replacement: str = "Conditional", *extra: dict) -> dict:
    """DRE-11243's change set, rebuilt from what that card names: adds and
    in-place modifies, plus the one replaced `CDKMetadata`. No copy of the
    original is in the repository."""
    return _change_set(
        _rc("ApiQueue", "AWS::SQS::Queue", action="Add"),
        _rc("ApiAlarm", "AWS::CloudWatch::Alarm", action="Add"),
        _rc("ApiService", "AWS::ECS::Service", replacement="False"),
        _rc("ApiRole", "AWS::IAM::Role", replacement="False"),
        _rc("CDKMetadata", CDK_METADATA, replacement=replacement),
        *extra,
        stack="deltasolv")


def _without_cdk_metadata() -> "infra_stop_rule.Rule":
    """The rule as it stood before DRE-11244: the task definition alone."""
    rule = infra_stop_rule.load_rule()
    return infra_stop_rule.Rule(
        stop_actions=rule.stop_actions, stop_replacements=rule.stop_replacements,
        holds_data=rule.holds_data,
        routine_replacements=tuple(t for t in rule.routine_replacements
                                   if t != CDK_METADATA))


@pytest.mark.parametrize("replacement", ["Conditional", "True"])
def test_dre_11243_replayed_stopped_before_the_change(replacement):
    verdict = infra_stop_rule.classify([_dre_11243(replacement)],
                                       rule=_without_cdk_metadata())
    assert verdict.proceed is False
    assert stop_keys(verdict) == {("deltasolv", "CDKMetadata", CDK_METADATA, "replaced")}


@pytest.mark.parametrize("replacement", ["Conditional", "True"])
def test_dre_11243_replayed_proceeds_after_the_change(replacement):
    verdict = infra_stop_rule.classify([_dre_11243(replacement)])
    assert verdict.proceed is True
    assert verdict.stops == []
    assert len(verdict.changes) == 5
    assert [(c.stack, c.logical_id, c.type) for c in verdict.routine] == [
        ("deltasolv", "CDKMetadata", CDK_METADATA)]


@pytest.mark.parametrize("replacement", ["Conditional", "True"])
def test_the_proceed_names_the_cdk_metadata_replacement_as_routine(replacement):
    verdict = infra_stop_rule.classify([_dre_11243(replacement)])
    assert infra_stop_rule.proceed_clause(verdict) == (
        "none deletes anything, 1 routine replacement allowed: "
        f"deltasolv/CDKMetadata ({CDK_METADATA})")


def test_cli_dre_11243_replayed_proceeds(tmp_path):
    path = tmp_path / "dre-11243.json"
    path.write_text(json.dumps(_dre_11243()))
    proc = run_cli(path)
    assert proc.returncode == 0, proc.stderr
    assert _one_line(proc) == "infra-change: proceed — 5 changes (2 added, 3 modified)"


@pytest.mark.parametrize("other", [
    _rc("ApiWebAclAssociation", WAF_ASSOC),
    _rc("ApiWebAclAssociation", WAF_ASSOC, replacement="Conditional"),
    _rc("ApiWebAclAssociation", WAF_ASSOC, action="Remove"),
    _rc("SessionsTable", "AWS::DynamoDB::Table"),
    _rc("SessionsTable", "AWS::DynamoDB::Table", action="Remove"),
], ids=["waf-replaced", "waf-conditional", "waf-removed", "table-replaced",
        "table-removed"])
def test_another_replaced_or_removed_resource_beside_it_stops_naming_only_that(other):
    verdict = infra_stop_rule.classify([_dre_11243("Conditional", other)])
    assert verdict.proceed is False
    rc = other["ResourceChange"]
    why = "removed" if rc["Action"] == "Remove" else "replaced"
    assert stop_keys(verdict) == {
        ("deltasolv", rc["LogicalResourceId"], rc["ResourceType"], why)}


def test_cli_another_replacement_beside_it_names_only_that(tmp_path):
    path = tmp_path / "release.json"
    path.write_text(json.dumps(_dre_11243("True", _rc("ApiWebAclAssociation", WAF_ASSOC))))
    proc = run_cli(path)
    assert proc.returncode == 3, proc.stderr
    assert _one_line(proc) == (
        "infra-change: stop — 1 would delete: "
        f"deltasolv/ApiWebAclAssociation ({WAF_ASSOC}, replaced)")


def test_a_removed_cdk_metadata_record_still_stops():
    assert CDK_METADATA in infra_stop_rule.load_rule().routine_replacements
    cs = _change_set(_rc("ApiService", "AWS::ECS::Service", replacement="False"),
                     _rc("CDKMetadata", CDK_METADATA, action="Remove"),
                     stack="deltasolv")
    verdict = infra_stop_rule.classify([cs])
    assert verdict.proceed is False
    assert stop_keys(verdict) == {("deltasolv", "CDKMetadata", CDK_METADATA, "removed")}
    assert verdict.routine == []


def test_a_replaced_cdk_metadata_record_inside_a_nested_stack_proceeds():
    verdict = infra_stop_rule.classify(_nested_pair(_rc("CDKMetadata", CDK_METADATA,
                                                        replacement="Conditional")))
    assert verdict.proceed is True
    assert [(c.stack, c.logical_id, c.type) for c in verdict.routine] == [
        (f"{DELTASOLV}-AppStack-X", "CDKMetadata", CDK_METADATA)]


def test_cdk_metadata_holds_no_data_by_the_rule():
    assert CDK_METADATA not in infra_stop_rule.load_rule().holds_data


def _exemption_text(text: str) -> None:
    assert CDK_METADATA in text
    assert "2026-12-17" in text
    assert "DRE-11244" in text
    lowered = " ".join(text.lower().split())
    assert "holds no data" in lowered
    assert "nothing reads it at run time" in lowered


def test_the_rule_file_readme_names_the_cdk_metadata_exemption():
    _exemption_text(json.loads(RULE.read_text())["_readme"])


def test_the_doc_names_the_cdk_metadata_exemption():
    text = DOC.read_text()
    _exemption_text(text)
    assert "removing cdk's metadata record still stops" in " ".join(text.lower().split())


def test_the_standard_names_the_cdk_metadata_exemption():
    _exemption_text((ROOT / "standards" / "infra-deploy.md").read_text())
