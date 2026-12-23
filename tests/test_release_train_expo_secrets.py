"""The train hands a surface script an Expo token and an EAS project ID (DRE-10342).

A surface that publishes a phone app's over-the-air update needs an Expo
credential in its script's environment, and the release job held none. GitHub
fails a reusable-workflow call at validation when the caller passes a secret
the called workflow does not declare, so no caller could pass one.

The fix this file pins, and nothing more:

* `EXPO_TOKEN` and `EAS_PROJECT_ID` are declared under
  `on.workflow_call.secrets`, both optional — a stub that passes neither hands
  the train empty strings and runs exactly as before.
* Both reach the `env:` of the step named `Run the surface`, whose
  environment `script_env()` hands whole to the surface script, and no other
  step, job or `with:` — the plan job, the mints, the checkouts never see them.
* The five secrets declared before keep their names and `required` values,
  and `RELEASE_ROLE_ARN` stays the one required secret.
* `standards/release-train.md` names the two, says they reach the surface
  script's environment only, and says a stub maps them only for a surface
  that publishes a phone app. Its copy-as-it-stands stub block stays as is.

What it cannot show: that Expo accepts the token. The surface script owns the
Expo calls; the train only passes the values through.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
STANDARD = ROOT / "standards" / "release-train.md"

EXPO = ("EXPO_TOKEN", "EAS_PROJECT_ID")
# The four Slack release webhooks, declared later by their own cards
# (DRE-11823, DRE-12618, tests/test_release_slack.py).
SLACK = ("SLACK_RELEASES_MOBILE_WEBHOOK", "SLACK_RELEASES_WEB_WEBHOOK",
         "SLACK_RELEASES_PACKAGE_WEBHOOK", "SLACK_RELEASES_TEMPLATE_WEBHOOK")
RUN_THE_SURFACE = "Run the surface"

# The five secrets declared before DRE-10342, with their `required` values.
BEFORE = {
    "RELEASE_ROLE_ARN": True,
    "LINEAR_RELEASE_KEY": False,
    "LINEAR_API_KEY": False,
    "BUREAU_APP_ID": False,
    "BUREAU_APP_PRIVATE_KEY": False,
}


def _doc():
    return yaml.safe_load(WORKFLOW.read_text())


def _on(doc):
    # YAML 1.1 parses the bare key `on` as boolean True.
    on = doc.get("on", doc.get(True))
    return on if isinstance(on, dict) else {}


def _declared():
    return _on(_doc())["workflow_call"]["secrets"]


def _all_steps():
    for job_name, job in _doc()["jobs"].items():
        for step in job.get("steps", []) or []:
            yield job_name, step


def _mentions(value, name):
    return re.search(rf"\b{name}\b", yaml.safe_dump(value)) is not None


def _surface_step():
    found = [s for _, s in _all_steps() if s.get("name") == RUN_THE_SURFACE]
    assert len(found) == 1, f"expected one step named {RUN_THE_SURFACE!r}"
    return found[0]


# ---------------------------------------------------------------------------
# The declaration
# ---------------------------------------------------------------------------


def test_both_expo_secrets_are_declared_optional():
    declared = _declared()
    for name in EXPO:
        assert name in declared, f"{name} is not a workflow_call secret"
        assert (declared[name] or {}).get("required") is False, (
            f"{name} must be declared `required: false`"
        )


def test_the_five_earlier_secrets_keep_their_names_and_required_values():
    declared = _declared()
    for name, required in BEFORE.items():
        assert name in declared, f"{name} is no longer declared"
        assert bool((declared[name] or {}).get("required", False)) is required, (
            f"{name} changed its `required` value"
        )


def test_release_role_arn_is_still_the_only_required_secret():
    required = sorted(
        name for name, spec in _declared().items()
        if (spec or {}).get("required") is True
    )
    assert required == ["RELEASE_ROLE_ARN"]


def test_exactly_eleven_secrets_are_declared():
    assert set(_declared()) == set(BEFORE) | set(EXPO) | set(SLACK)


# ---------------------------------------------------------------------------
# Where the values go
# ---------------------------------------------------------------------------


def test_the_surface_step_env_carries_both_from_the_secrets_context():
    env = _surface_step().get("env") or {}
    for name in EXPO:
        assert env.get(name) == "${{ secrets.%s }}" % name, (
            f"`{RUN_THE_SURFACE}` must map {name} from the secrets context"
        )


def test_the_surface_step_hands_them_through_env_only_never_its_run_line():
    step = _surface_step()
    for name in EXPO:
        assert not _mentions(step.get("run", ""), name), (
            f"{name} must reach the script through env, never the shell line"
        )
        assert not _mentions(step.get("with", {}), name)


def test_no_other_step_sees_either_secret():
    for job_name, step in _all_steps():
        if step.get("name") == RUN_THE_SURFACE:
            continue
        for key in ("env", "with", "run", "if"):
            for name in EXPO:
                assert not _mentions(step.get(key, ""), name), (
                    f"{job_name} step {step.get('name') or step.get('uses')!r} "
                    f"names {name} in its {key}:"
                )


def test_no_job_or_workflow_level_env_carries_either_secret():
    doc = _doc()
    for name in EXPO:
        assert not _mentions(doc.get("env", {}), name)
        for job_name, job in doc["jobs"].items():
            for key in ("env", "with", "secrets", "outputs", "if"):
                assert not _mentions(job.get(key, {}), name), (
                    f"job {job_name} names {name} in its {key}:"
                )


def test_each_secret_is_read_from_the_secrets_context_exactly_once():
    text = WORKFLOW.read_text()
    for name in EXPO:
        reads = re.findall(rf"secrets\.{name}\b", text)
        assert len(reads) == 1, (
            f"secrets.{name} is read {len(reads)} times; only "
            f"`{RUN_THE_SURFACE}` may read it"
        )


# ---------------------------------------------------------------------------
# The standard
# ---------------------------------------------------------------------------


def _standard():
    return STANDARD.read_text()


def _expo_paragraph():
    paragraphs = re.split(r"\n\s*\n", _standard())
    found = [p for p in paragraphs if "`EXPO_TOKEN`" in p and "`EAS_PROJECT_ID`" in p]
    assert found, "standards/release-train.md never names the two Expo secrets"
    return " ".join(found[0].split())


def test_the_standard_names_both_expo_secrets_as_optional():
    assert "optional" in _expo_paragraph().lower()


def test_the_standard_says_they_reach_the_surface_script_environment_only():
    text = _expo_paragraph().lower()
    assert "surface script's environment" in text
    assert "only" in text


def test_the_standard_says_a_stub_maps_them_only_for_a_phone_app_surface():
    text = _expo_paragraph().lower()
    assert "phone app" in text
    assert "stub" in text


def test_the_standard_places_the_paragraph_after_the_linear_keys():
    _expo_paragraph()
    text = _standard()
    assert text.index("`EXPO_TOKEN`") > text.index("The two Linear keys are optional")


def test_the_standards_copy_as_it_stands_stub_passes_neither():
    text = _standard()
    stub = re.search(
        r"```yaml\n(?:(?!```).)*release-train\.yml@stable(?:(?!```).)*```",
        text,
        re.S,
    )
    assert stub, "the standard's stub block is missing"
    for name in EXPO:
        assert name not in stub.group(0), (
            f"the copy-as-it-stands stub must not map {name}"
        )
