"""RED-first: the sweep reads every owner's open pull requests on a read-only
token of that owner's own (DRE-11319).

The fast path out of Intake leaves a card for the person building it when an
open pull request anywhere in `config/repo-map.json` already names it. An App
installation token sees one owner, and the `Sweep` step's tokens see only the
caller's repository (`GH_READ_TOKEN`) or the caller's organization
(`GH_SIBLING_READ_TOKEN`) — and its `GH_TOKEN` is the sweep's WRITE token. So
the sweep job mints one read-only token per owner, `continue-on-error`, exactly
as `groomer.yml` does for its merged-pull-request reads (DRE-5746), and hands
each to the `Sweep` step under `groom_context.token_env(owner,
base="GH_OPEN_PR_TOKEN")`.

The names come from the ONE function the groomer's do: with the default
`base` nothing moves (`GH_TOKEN` for the pipeline's own owner, so
tests/test_groomer_wiring.py passes untouched); with any other `base`, every
owner — the pipeline's own included — is `<base>_<OWNER>`, so the new names
never clash with `GH_TOKEN`.

An owner onboarded into the map with no mint here turns this red, as it does
for the groomer.

Run: cd bureau-pipeline && python3 -m pytest tests/test_reconcile_open_pr_tokens.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import groom_context  # noqa: E402
import release_train  # noqa: E402

BASE = "GH_OPEN_PR_TOKEN"
SWEEP_STEP = "Sweep"
ACTION = "actions/create-github-app-token@"
READ_ONLY = {"permission-contents": "read", "permission-pull-requests": "read"}


def _doc() -> dict:
    return yaml.safe_load((WORKFLOWS / "reconcile.yml").read_text())


def _steps(doc: dict) -> list:
    return doc["jobs"]["sweep"]["steps"]


def _sweep(doc: dict) -> dict:
    found = [s for s in _steps(doc) if s.get("name") == SWEEP_STEP]
    assert len(found) == 1, f"reconcile.yml's sweep job has {len(found)} Sweep steps"
    return found[0]


def _expression(value) -> str:
    text = str(value or "").strip()
    if text.startswith("${{") and text.endswith("}}"):
        return text[3:-2].strip()
    return text


def fleet_owners() -> list:
    return release_train.fleet_owners(release_train.fleet_roster())


def _owner_mints(doc: dict, owner: str) -> list:
    """The sweep job's read-only mints for `owner` — `owner:` set to it
    literally. The sibling reader's `owner:` is an expression, never a name."""
    return [s for s in _steps(doc)
            if str(s.get("uses") or "").startswith(ACTION)
            and (s.get("with") or {}).get("owner") == owner]


def open_pr_wiring_gaps(doc: dict, owners) -> list:
    """Each owner the sweep job does not mint a read-only token for, or whose
    token the `Sweep` step does not carry under
    `groom_context.token_env(owner, base="GH_OPEN_PR_TOKEN")`."""
    env = _sweep(doc).get("env") or {}
    gaps = []
    for owner in owners:
        mints = _owner_mints(doc, owner)
        if len(mints) != 1 or not mints[0].get("id"):
            gaps.append(f"{owner}: {len(mints)} mint step(s) with an id")
            continue
        name = groom_context.token_env(owner, base=BASE)
        want = f"steps.{mints[0]['id']}.outputs.token"
        if _expression(env.get(name)) != want:
            gaps.append(f"{owner}: the Sweep step's {name} is not {want}")
    return gaps


# --------------------------------------------------------------------------
# the names — one rule, no clash with GH_TOKEN
# --------------------------------------------------------------------------
def test_the_default_base_keeps_every_groomer_name():
    assert groom_context.token_env("dreadnought-foundry") == "GH_TOKEN"
    assert groom_context.token_env("EveryBite") == "GH_TOKEN_EVERYBITE"
    assert groom_context.token_env("DeltaSolv") == "GH_TOKEN_DELTASOLV"


def test_any_other_base_names_every_owner_the_pipelines_own_included():
    assert (groom_context.token_env("dreadnought-foundry", base=BASE)
            == "GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY")
    assert groom_context.token_env("EveryBite", base=BASE) == "GH_OPEN_PR_TOKEN_EVERYBITE"
    assert groom_context.token_env("DeltaSolv", base=BASE) == "GH_OPEN_PR_TOKEN_DELTASOLV"


def test_owner_token_reads_the_name_its_base_gives(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "the-write-token")
    monkeypatch.delenv("GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY", raising=False)
    assert groom_context.owner_token("dreadnought-foundry", base=BASE) == ""
    monkeypatch.setenv("GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY", "read-only")
    assert groom_context.owner_token("dreadnought-foundry", base=BASE) == "read-only"
    assert groom_context.owner_token("dreadnought-foundry") == "the-write-token"


def test_owner_tokens_passes_its_base_through(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "the-write-token")
    monkeypatch.delenv("GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY", raising=False)
    monkeypatch.setenv("GH_OPEN_PR_TOKEN_DELTASOLV", "ds")
    asked = []

    def run(args, token=None):
        asked.append(token)
        return '{"total_count": 1, "repositories": [{"full_name": "DeltaSolv/deltasolv"}]}'

    tokens, blind = groom_context.owner_tokens(
        run, ["dreadnought-foundry", "DeltaSolv"], base=BASE)
    assert tokens == {"DeltaSolv": "ds"}
    assert "GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY" in blind["dreadnought-foundry"]
    assert asked == ["ds"], "the write token was asked for its reach"


def test_a_blind_owners_reason_names_the_step_that_hands_its_token(monkeypatch):
    """The DEGRADED line points an operator at the step to look at: the
    Groom step by default, the step the caller names otherwise."""
    monkeypatch.delenv("GH_OPEN_PR_TOKEN_DELTASOLV", raising=False)
    monkeypatch.delenv("GH_TOKEN_DELTASOLV", raising=False)
    _tokens, blind = groom_context.owner_tokens(
        lambda args, token=None: "{}", ["DeltaSolv"], base=BASE, step="Sweep step")
    assert "the Sweep step hands DeltaSolv's" in blind["DeltaSolv"], blind
    _tokens, blind = groom_context.owner_tokens(
        lambda args, token=None: "{}", ["DeltaSolv"])
    assert "the Groom step hands DeltaSolv's" in blind["DeltaSolv"], blind


def test_the_sweeps_read_names_the_sweep_step(monkeypatch):
    import reconcile
    monkeypatch.delenv("GH_OPEN_PR_TOKEN_DELTASOLV", raising=False)
    monkeypatch.setattr(groom_context, "fleet_owners", lambda: ["DeltaSolv"])
    # The class itself: conftest stubs the factory for every other suite.
    reader = reconcile.OpenPrReader()
    assert reader.held("DRE-1") is None
    assert "the Sweep step hands DeltaSolv's" in reader.unread["DeltaSolv"]


# --------------------------------------------------------------------------
# the workflow — one read-only mint per owner, each on the Sweep step
# --------------------------------------------------------------------------
def test_every_owner_in_the_map_has_a_mint_and_a_sweep_env_name():
    assert open_pr_wiring_gaps(_doc(), fleet_owners()) == []


def test_a_fourth_owner_with_no_mint_is_a_gap():
    gaps = open_pr_wiring_gaps(_doc(), [*fleet_owners(), "NewCo"])
    assert gaps
    assert all("NewCo" in gap for gap in gaps), gaps


def test_a_sweep_step_missing_one_owners_name_is_a_gap():
    doc = _doc()
    owner = fleet_owners()[0]
    del _sweep(doc)["env"][groom_context.token_env(owner, base=BASE)]
    gaps = open_pr_wiring_gaps(doc, fleet_owners())
    assert len(gaps) == 1 and owner in gaps[0], gaps


def test_each_mint_is_read_only_from_the_app_secrets_and_cannot_fail_the_sweep():
    doc = _doc()
    for owner in fleet_owners():
        (mint,) = _owner_mints(doc, owner)
        given = mint.get("with") or {}
        assert _expression(given.get("app-id")) == "secrets.BUREAU_APP_ID"
        assert _expression(given.get("private-key")) == "secrets.BUREAU_APP_PRIVATE_KEY"
        perms = {k: v for k, v in given.items() if k.startswith("permission-")}
        assert perms == READ_ONLY, f"{owner}'s token is not read-only"
        assert mint.get("continue-on-error") is True, mint.get("name")


def test_every_mint_comes_before_the_sweep_step():
    doc = _doc()
    steps = _steps(doc)
    for owner in fleet_owners():
        (mint,) = _owner_mints(doc, owner)
        assert steps.index(mint) < steps.index(_sweep(doc))


def test_the_sweeps_gh_token_is_still_its_write_token():
    env = _sweep(_doc()).get("env") or {}
    assert _expression(env.get("GH_TOKEN")) == "steps.app.outputs.token"


def test_the_open_pr_tokens_reach_no_step_but_the_sweep():
    doc = _doc()
    ids = {mint["id"] for owner in fleet_owners() for mint in _owner_mints(doc, owner)}
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if step.get("name") == SWEEP_STEP:
                continue
            for variable, value in (step.get("env") or {}).items():
                assert not any(f"steps.{i}." in str(value) for i in ids), (
                    step.get("name"), variable)
    env = _sweep(doc).get("env") or {}
    for variable in ("GH_TOKEN", "GH_READ_TOKEN", "GH_SIBLING_READ_TOKEN"):
        assert not any(f"steps.{i}." in str(env.get(variable)) for i in ids), variable


def test_the_sweep_reads_the_same_base_the_workflow_names():
    import reconcile
    assert reconcile.OPEN_PR_TOKEN_BASE == BASE
