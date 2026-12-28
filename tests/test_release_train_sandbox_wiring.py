"""The plan job mints a read-only token for the caller's sandbox (DRE-9832).

DRE-9831 taught `release_train.py plan` to print one `release-train: sandbox`
line, read under `SANDBOX_GH_TOKEN` and never the caller's token, and gave
the workflow a `sandbox-repo` subcommand to say which repository to mint for.
Without a token that line reads `unknown` on every run. This file pins the
wiring that hands the engine the token, and nothing more:

* `Read the caller's sandbox` (`id: sandbox`) runs `sandbox-repo` right after
  the schema step.
* `Mint the sandbox read token` (`id: sandbox_app`) follows it, skipped when
  no sandbox is declared or no App id was passed, never fatal, pinned to the
  `release` job's sha, and scoped to the one sandbox repository with
  `actions: read` and `contents: read` and nothing else.
* `Decide every surface` carries the token as `SANDBOX_GH_TOKEN`, and
  `GH_TOKEN` stays the run's own `github.token`.
* The `release` job never sees the sandbox token, the `plan` job asks for no
  right for it, and `workflow_call` gains no secret.

What it cannot show: that the App's installation covers a given sandbox. That
is read on the caller's first plan run after merge — the line reads the
sandbox, or `unknown` with the mint's failure beside it.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
STANDARD = ROOT / "standards" / "release-train.md"

MINT = "actions/create-github-app-token"
SCHEMA_STEP = "The caller's release.json is well formed"
READ_STEP = "Read the caller's sandbox"
MINT_STEP = "Mint the sandbox read token"
DECIDE_STEP = "Decide every surface"
MINT_IF = "steps.sandbox.outputs.name != '' && env.BUREAU_APP_ID != ''"
SANDBOX_TOKEN = "${{ steps.sandbox_app.outputs.token }}"
SECRETS_BEFORE = {
    "RELEASE_ROLE_ARN", "LINEAR_RELEASE_KEY", "LINEAR_API_KEY",
    "BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY",
}


def _doc():
    return yaml.safe_load(WORKFLOW.read_text())


def _on(doc):
    # YAML 1.1 parses the bare key `on` as boolean True.
    on = doc.get("on", doc.get(True))
    return on if isinstance(on, dict) else {}


def _job(name):
    return _doc()["jobs"][name]


def _names(job):
    return [s.get("name") for s in _job(job)["steps"]]


def _step(job, name):
    (step,) = [s for s in _job(job)["steps"] if s.get("name") == name]
    return step


def _index(job, name):
    return _names(job).index(name)


# --------------------------------------------------------------------------
# The read: which repository is the sandbox.
# --------------------------------------------------------------------------

def test_the_sandbox_is_read_right_after_the_schema_step():
    assert READ_STEP in _names("plan")
    assert _index("plan", READ_STEP) == _index("plan", SCHEMA_STEP) + 1


def test_the_read_runs_the_sandbox_repo_subcommand():
    step = _step("plan", READ_STEP)
    assert step["id"] == "sandbox"
    run = " ".join(step["run"].replace("\\\n", " ").split())
    assert run == ('python3 .bureau-pipeline/scripts/release_train.py '
                   '--repo "$GITHUB_REPOSITORY" sandbox-repo')


def test_the_read_needs_no_token():
    step = _step("plan", READ_STEP)
    assert "env" not in step and "if" not in step


# --------------------------------------------------------------------------
# The mint: after the read, guarded, never fatal, pinned, read-only.
# --------------------------------------------------------------------------

def test_the_mint_comes_after_the_read_and_before_the_decision():
    mint = _index("plan", MINT_STEP)
    assert _index("plan", READ_STEP) < mint < _index("plan", DECIDE_STEP)


def test_the_mint_is_named_and_carries_the_id_the_decision_reads():
    step = _step("plan", MINT_STEP)
    assert step["id"] == "sandbox_app"
    assert str(step["uses"]).startswith(MINT + "@")


def test_the_mint_is_skipped_with_no_sandbox_or_no_app_id():
    step = _step("plan", MINT_STEP)
    assert step["if"] == MINT_IF
    # A project with no sandbox mints nothing: `sandbox-repo` writes an
    # empty `name`, and the guard's first clause is false.
    assert "steps.sandbox.outputs.name != ''" in step["if"]
    assert "env.BUREAU_APP_ID != ''" in step["if"]


def test_a_failed_mint_never_stops_the_train():
    assert _step("plan", MINT_STEP)["continue-on-error"] is True


def test_the_mint_uses_the_release_jobs_pin():
    (release_mint,) = [s for s in _job("release")["steps"]
                       if str(s.get("uses", "")).startswith(MINT + "@")]
    assert _step("plan", MINT_STEP)["uses"] == release_mint["uses"]


def test_the_mint_asks_for_the_sandbox_alone_read_only_and_nothing_else():
    assert _step("plan", MINT_STEP)["with"] == {
        "app-id": "${{ secrets.BUREAU_APP_ID }}",
        "private-key": "${{ secrets.BUREAU_APP_PRIVATE_KEY }}",
        "owner": "${{ github.repository_owner }}",
        "repositories": "${{ steps.sandbox.outputs.name }}",
        "permission-actions": "read",
        "permission-contents": "read",
    }


def test_the_plan_job_mirrors_the_app_id_and_never_the_key():
    env = _job("plan")["env"]
    assert env == {"BUREAU_APP_ID": "${{ secrets.BUREAU_APP_ID }}"}


def test_the_plan_mints_exactly_one_token():
    mints = [s for s in _job("plan")["steps"]
             if str(s.get("uses", "")).startswith(MINT + "@")]
    assert [s["name"] for s in mints] == [MINT_STEP]


# --------------------------------------------------------------------------
# The hand-off: the decision step alone carries the sandbox token.
# --------------------------------------------------------------------------

def test_the_decision_carries_the_sandbox_token():
    env = _step("plan", DECIDE_STEP)["env"]
    assert env["SANDBOX_GH_TOKEN"] == SANDBOX_TOKEN


def test_the_decision_keeps_the_runs_own_token_for_gh():
    env = _step("plan", DECIDE_STEP)["env"]
    assert env["GH_TOKEN"] == "${{ github.token }}"


def test_no_other_plan_step_carries_the_sandbox_token():
    for step in _job("plan")["steps"]:
        if step.get("name") == DECIDE_STEP:
            continue
        assert "SANDBOX_GH_TOKEN" not in yaml.safe_dump(step), step.get("name")
        assert "steps.sandbox_app" not in yaml.safe_dump(step), step.get("name")


def test_the_release_job_never_reads_the_sandbox_token():
    dumped = yaml.safe_dump(_job("release"))
    assert "SANDBOX_GH_TOKEN" not in dumped
    assert "steps.sandbox_app" not in dumped
    assert "sandbox" not in dumped


def test_the_sandbox_token_is_read_in_exactly_one_place():
    assert WORKFLOW.read_text().count("steps.sandbox_app.outputs.token") == 1


# --------------------------------------------------------------------------
# What does not change: no right for the sandbox read, no new secret.
# --------------------------------------------------------------------------

def test_the_sandbox_read_asks_the_caller_for_nothing():
    """Its token is the App's. What `plan` asks of its own caller is held by
    tests/test_release_train_job_rights.py."""
    assert "permissions" not in _job("release")
    step = next(s for s in _job("plan")["steps"] if s.get("id") == "sandbox_app")
    assert "github.token" not in str(step)


def test_workflow_call_declares_no_new_secret():
    # The sandbox read added no secret. The two Expo pass-throughs came later,
    # by their own card (DRE-10342, tests/test_release_train_expo_secrets.py),
    # and so did the four Slack release webhooks (DRE-11823, DRE-12618,
    # tests/test_release_slack.py).
    secrets = _on(_doc())["workflow_call"]["secrets"]
    assert set(secrets) - {"EXPO_TOKEN", "EAS_PROJECT_ID",
                           "SLACK_RELEASES_MOBILE_WEBHOOK",
                           "SLACK_RELEASES_WEB_WEBHOOK",
                           "SLACK_RELEASES_PACKAGE_WEBHOOK",
                           "SLACK_RELEASES_TEMPLATE_WEBHOOK"} == SECRETS_BEFORE


# --------------------------------------------------------------------------
# The standard says what the sandbox check is and is not.
# --------------------------------------------------------------------------

def _section(heading):
    text = STANDARD.read_text()
    assert f"\n{heading}\n" in text, heading
    body = text.split(f"\n{heading}\n", 1)[1]
    return body.split("\n## ", 1)[0]


def test_the_standard_carries_the_sandbox_section_after_the_brake():
    text = STANDARD.read_text()
    assert "\n## The sandbox beside production\n" in text
    assert (text.index("\n## The fleet-wide brake\n")
            < text.index("\n## The sandbox beside production\n"))
    headings = [l for l in text.splitlines() if l.startswith("## ")]
    brake = headings.index("## The fleet-wide brake")
    assert headings[brake + 1] == "## The sandbox beside production"


def test_the_sandbox_section_names_the_key_the_clause_and_every_state():
    body = _section("## The sandbox beside production")
    assert "`sandbox`" in body
    assert "beside production, never a hold" in body
    for state in ("green", "red", "pending", "absent", "unknown"):
        assert f"`{state}`" in body, state
    assert "release-train: sandbox" in body
    assert "SANDBOX_GH_TOKEN" in body


def test_the_sandbox_section_says_the_line_changes_no_release():
    body = " ".join(_section("## The sandbox beside production").split())
    assert "changes no release" in body
    assert "no exit code" in body
    assert "no deployment record" in body
    assert "DRE-9793" in body
    assert "no sandbox sees no change" in body


def test_the_stub_section_says_the_pair_also_reads_the_sandbox():
    body = " ".join(_section("## The stub, in every repo").split())
    assert "also lets the train read the sandbox" in body
