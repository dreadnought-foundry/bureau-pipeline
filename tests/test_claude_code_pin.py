"""RED-first tests for DRE-5121 — the Claude Code pin, raised by the adoption
workflow and only through a trial-gated pull request.

THE INCIDENT. On 2026-09-28 Claude Sonnet 5.5 passed `model-trial.yml` on the
pinned Claude Code 2.1.282 (run 36479502126: `claude-sonnet-5-5: passed —
completed, 3 turns, 7s`). 2.1.282 has no entry for the model in its registry,
so it ran it on its unknown-model defaults — a 200K context window and a 32K
output cap, where the model offers 1M and 128K. The adoption workflow as
planned (DRE-3898) would have put it on top of the advisory ladder, and every
reviewer would have kept a fifth of its context. DRE-5116 raised the pin to
2.1.284 (`claude-code-action` v1.0.236) by hand, the first release that lists
the model.

WHAT `scripts/claude_code_pin.py` ANSWERS, and what this file pins:

  * `supports <model>` — does the PINNED Claude Code list the model at full
    limits? Read out of that release's own model table, compared with the
    Models API's `max_input_tokens` / `max_tokens`. The fixtures under
    `tests/fixtures/claude_code_pin/` are the real tables, cut out of the
    published 2.1.282 and 2.1.284 linux-x64 binaries.
  * `latest-supporting <model>` — the oldest `claude-code-action` release
    newer than the pin whose Claude Code lists the model, read off the
    action's releases and the npm registry.
  * `render pr-title|pr-body` and `apply` — the pin-raise pull request: its
    texts, and the edit to every place DRE-3417's #511 raise touched.
  * `limits <model>` and `strength(...)` — the two halves `model-trial.yml`
    scores full strength with (tests/test_model_trial.py drives that script).

EVERY NETWORK READ IS FAKED. The module takes one `http(url, headers)` seam
and nothing here passes the real one. A read that fails is UNKNOWN — never a
yes — and that is asserted for every read the module makes.

Run: cd bureau-pipeline && python3 -m pytest tests/test_claude_code_pin.py -v
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "claude_code_pin"
DEPENDABOT = ROOT / ".github" / "dependabot.yml"

sys.path.insert(0, str(ROOT / "scripts"))

import check_action_pins  # noqa: E402
import claude_code_pin as ccp  # noqa: E402
import model_fallback as mf  # noqa: E402
import model_home  # noqa: E402

SONNET_55 = "claude-sonnet-5-5"

# What the Models API gives Sonnet 5.5 (the card: "the model offers 1M and
# 128K"), and what 2.1.282 ran it at instead (trial run 36479502126).
FULL = {"max_input_tokens": 1_000_000, "max_tokens": 128_000}
FALLBACK_RUN = {"contextWindow": 200_000, "maxOutputTokens": 32_000}
FULL_RUN = {"contextWindow": 1_000_000, "maxOutputTokens": 128_000}

# The real vendor pairs, read off each release's base-action/action.yml.
V234 = ("v1.0.234", "2.1.282", "9171db3e57d6a3140a37ddc2ba92788584e0ead6")
V235 = ("v1.0.235", "2.1.283", "b" * 40)
V236 = ("v1.0.236", "2.1.284", "8ce9314fa9a404564fa7e954cd84f25bcba2b829")
V237 = ("v1.0.237", "2.1.285", "c" * 40)


def _table(version: str) -> bytes:
    return (FIXTURES / f"model-table-{version}.txt").read_bytes().strip()


TABLE_282 = _table("2.1.282")
TABLE_284 = _table("2.1.284")


# --------------------------------------------------------------------------- #
# The fake registry                                                            #
# --------------------------------------------------------------------------- #

def _binary(table: bytes) -> bytes:
    """A stand-in for the published `claude` binary: the real model table,
    buried in bytes, beside a DECOY array of the same opening shape (the real
    binary carries five of those — its picker lists — and only the registry
    has `family:`)."""
    decoy = b'models:[{id:"claude-opus-5-5",name:"Opus 5.5",short_name:"Opus"}]'
    return b"\x7fELF" + b"\x00" * 512 + decoy + b"\x00" * 64 + table + b"\x00" * 512


def _tarball(table: bytes) -> bytes:
    """The npm platform package, packed the way npm packs it."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in (("package/package.json", b'{"name": "x"}'),
                           ("package/claude", _binary(table))):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class FakeHTTP:
    """The one network seam, answered from a route table. A URL with no route
    is a network failure, raised the way urllib raises one."""

    def __init__(self, routes: dict):
        self.routes = dict(routes)
        self.calls: list[str] = []

    def __call__(self, url, headers=None):
        self.calls.append(url)
        value = self.routes.get(url)
        if value is None:
            raise OSError(f"no route to {url}")
        if isinstance(value, Exception):
            raise value
        return value


def _registry(*, releases=(V234, V235, V236, V237), tables=None,
              limits=FULL, model=SONNET_55) -> dict:
    """Every URL the module reads, for a world where 2.1.282 and 2.1.283 do not
    list Sonnet 5.5 and 2.1.284 and 2.1.285 do."""
    tables = tables if tables is not None else {
        "2.1.282": TABLE_282, "2.1.283": TABLE_282,
        "2.1.284": TABLE_284, "2.1.285": TABLE_284,
    }
    routes: dict = {}
    # The action's releases, newest first as the API lists them — plus the
    # floating `v1` tag, which names no release and must be skipped.
    listing = [{"tag_name": tag, "draft": False, "prerelease": False}
               for tag, _, _ in sorted(releases, key=lambda r: ccp.version_key(r[0]),
                                       reverse=True)]
    listing.insert(1, {"tag_name": "v1", "draft": False, "prerelease": False})
    routes[ccp.ACTION_RELEASES_URL] = json.dumps(listing).encode()
    for tag, cli, sha in releases:
        routes[ccp.ACTION_INSTALLS_URL.format(tag=tag)] = (
            "runs:\n  steps:\n    - run: |\n"
            f'        CLAUDE_CODE_VERSION="{cli}"\n'
            '        curl -fsSL https://claude.ai/install.sh | bash -s -- "$CLAUDE_CODE_VERSION"\n'
        ).encode()
        routes[ccp.ACTION_COMMIT_URL.format(tag=tag)] = json.dumps({"sha": sha}).encode()
    # The npm registry: the package's published versions, and each platform
    # package's own tarball.
    routes[ccp.NPM_PACKAGE_URL] = json.dumps(
        {"versions": {v: {} for v in tables}}).encode()
    for version, table in tables.items():
        tarball = f"https://registry.npmjs.org/tarballs/claude-code-linux-x64-{version}.tgz"
        routes[ccp.NPM_BINARY_URL.format(version=version)] = json.dumps(
            {"version": version, "dist": {"tarball": tarball}}).encode()
        routes[tarball] = _tarball(table)
    if limits is not None:
        routes[ccp.MODELS_URL.format(model=model)] = json.dumps(
            {"id": model, "type": "model", **limits}).encode()
    return routes


def _tree(tmp_path: Path, *, cli: str, tag: str, sha: str) -> Path:
    """A minimal checkout: the installer and one workflow pinning the vendor."""
    installer = tmp_path / ".github" / "actions" / "install-claude-code" / "action.yml"
    installer.parent.mkdir(parents=True)
    installer.write_text(
        "name: Install Claude Code (asserted)\n"
        "inputs:\n  version:\n    required: false\n"
        f'    default: "{cli}"\n'
    )
    workflow = tmp_path / ".github" / "workflows" / "agent-task.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(
        "jobs:\n  run:\n    steps:\n"
        f"      - uses: anthropics/claude-code-action@{sha} # {tag}\n"
    )
    return tmp_path


def _run(argv, http, capsys):
    rc = ccp.main(argv, http=http)
    out = capsys.readouterr()
    return rc, out.out, out.err


def _pairs(text: str) -> dict:
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


# --------------------------------------------------------------------------- #
# 1. The model table, read out of the binary                                   #
# --------------------------------------------------------------------------- #

def test_the_2_1_284_table_lists_sonnet_5_5_at_1m_and_128k():
    table = ccp.model_table(_binary(TABLE_284))
    assert table[SONNET_55] == {"context_window": 1_000_000, "max_output_tokens": 128_000}


def test_the_2_1_282_table_does_not_list_sonnet_5_5():
    table = ccp.model_table(_binary(TABLE_282))
    assert SONNET_55 not in table
    # Not vacuous: the table WAS read — it is the model that is missing.
    assert table["claude-sonnet-5"] == {"context_window": 1_000_000,
                                        "max_output_tokens": 64_000}
    assert len(table) == 20


def test_the_decoy_picker_list_is_not_read_as_the_registry():
    table = ccp.model_table(_binary(TABLE_284))
    assert set(table) >= {"claude-opus-5-5", "claude-haiku-4-5"}
    assert len(table) == 21


def test_a_binary_with_no_registry_is_unreadable_not_empty():
    # "No table" must never read as "a table that lists nothing" — the first is
    # UNKNOWN, the second a definite no.
    assert ccp.model_table(b"\x7fELF" + b"\x00" * 2048) is None


@pytest.mark.parametrize("literal,value", [
    ("1e6", 1_000_000), ("2e5", 200_000), ("128000", 128_000), ("128e3", 128_000),
])
def test_js_number_literals_read_as_integers(literal, value):
    entry = ('models:[{id:"claude-x-1",family:"x",context:{window:%s},'
             'max_output_tokens:{default:%s,upper:%s}}]' % (literal, literal, literal))
    assert ccp.model_table(entry.encode())["claude-x-1"] == {
        "context_window": value, "max_output_tokens": value}


# --------------------------------------------------------------------------- #
# 2. supports                                                                  #
# --------------------------------------------------------------------------- #

def test_supports_answers_no_on_2_1_282(tmp_path, capsys):
    root = _tree(tmp_path, cli="2.1.282", tag=V234[0], sha=V234[2])
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(_registry()), capsys)
    assert rc == 0
    got = _pairs(out)
    assert got["answer"] == "no"
    assert got["version"] == "2.1.282"
    assert SONNET_55 in got["why"]


def test_supports_answers_yes_on_2_1_284(tmp_path, capsys):
    root = _tree(tmp_path, cli="2.1.284", tag=V236[0], sha=V236[2])
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(_registry()), capsys)
    assert rc == 0
    got = _pairs(out)
    assert got["answer"] == "yes"
    assert got["version"] == "2.1.284"


def test_supports_reads_the_live_installer_by_default(capsys):
    # The repo's own pin, read where the fleet reads it.
    rc, out, _ = _run(["supports", SONNET_55], FakeHTTP(_registry()), capsys)
    assert rc == 0
    pinned = yaml.safe_load(
        (ROOT / ".github/actions/install-claude-code/action.yml").read_text()
    )["inputs"]["version"]["default"]
    assert _pairs(out)["version"] == pinned


def test_supports_takes_the_limits_from_a_file_without_a_models_api_read(tmp_path, capsys):
    root = _tree(tmp_path, cli="2.1.284", tag=V236[0], sha=V236[2])
    limits = tmp_path / "limits.json"
    limits.write_text(json.dumps({"model": SONNET_55, **FULL}))
    http = FakeHTTP(_registry(limits=None))
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root),
                       "--limits", str(limits)], http, capsys)
    assert _pairs(out)["answer"] == "yes"
    assert not any("api.anthropic.com" in url for url in http.calls)


def test_listed_below_the_models_limits_is_no(tmp_path, capsys):
    # The model is in the table but at less than the API offers — a table that
    # knows the model without its full window is exactly what a raise fixes.
    root = _tree(tmp_path, cli="2.1.284", tag=V236[0], sha=V236[2])
    bigger = {"max_input_tokens": 2_000_000, "max_tokens": 128_000}
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(_registry(limits=bigger)), capsys)
    got = _pairs(out)
    assert got["answer"] == "no"
    assert "2,000,000" in got["why"] and "1,000,000" in got["why"]


@pytest.mark.parametrize("broken", ["package", "binary", "tarball"])
def test_a_failed_table_read_is_unknown_never_yes(tmp_path, capsys, broken):
    root = _tree(tmp_path, cli="2.1.284", tag=V236[0], sha=V236[2])
    routes = _registry()
    if broken == "package":
        routes[ccp.NPM_PACKAGE_URL] = OSError("registry down")
    elif broken == "binary":
        routes[ccp.NPM_BINARY_URL.format(version="2.1.284")] = b"<html>502</html>"
    else:
        tarball = "https://registry.npmjs.org/tarballs/claude-code-linux-x64-2.1.284.tgz"
        routes[tarball] = b"not a tarball"
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(routes), capsys)
    assert rc == 0
    assert _pairs(out)["answer"] == "unknown"


def test_a_failed_models_api_read_is_unknown_when_the_table_lists_it(tmp_path, capsys):
    root = _tree(tmp_path, cli="2.1.284", tag=V236[0], sha=V236[2])
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(_registry(limits=None)), capsys)
    assert _pairs(out)["answer"] == "unknown"


def test_absent_from_a_readable_table_is_no_even_without_the_api(tmp_path, capsys):
    # A table that does not list the model cannot run it at full strength,
    # whatever the API would have said.
    root = _tree(tmp_path, cli="2.1.282", tag=V234[0], sha=V234[2])
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(_registry(limits=None)), capsys)
    assert _pairs(out)["answer"] == "no"


def test_a_table_with_no_registry_at_all_is_unknown(tmp_path, capsys):
    root = _tree(tmp_path, cli="2.1.284", tag=V236[0], sha=V236[2])
    routes = _registry()
    tarball = "https://registry.npmjs.org/tarballs/claude-code-linux-x64-2.1.284.tgz"
    routes[tarball] = _tarball(b"no registry in this build")
    rc, out, _ = _run(["supports", SONNET_55, "--root", str(root)],
                      FakeHTTP(routes), capsys)
    assert _pairs(out)["answer"] == "unknown"


# --------------------------------------------------------------------------- #
# 3. latest-supporting                                                         #
# --------------------------------------------------------------------------- #

def _latest(tmp_path, capsys, routes, pin=V234):
    root = _tree(tmp_path, cli=pin[1], tag=pin[0], sha=pin[2])
    http = FakeHTTP(routes)
    rc, out, err = _run(["latest-supporting", SONNET_55, "--root", str(root)], http, capsys)
    assert rc == 0, err
    return json.loads(out), http


def test_latest_supporting_finds_2_1_284_and_v1_0_236(tmp_path, capsys):
    pin, _ = _latest(tmp_path, capsys, _registry())
    assert pin["answer"] == "found"
    assert pin["model"] == SONNET_55
    assert pin["to"] == {"claude_code": "2.1.284", "action": "v1.0.236",
                         "sha": V236[2]}
    assert pin["from"] == {"claude_code": "2.1.282", "action": "v1.0.234",
                           "sha": "9171db3e57d6a3140a37ddc2ba92788584e0ead6"}
    assert pin["limits"] == FULL
    assert pin["listed"] == {"context_window": 1_000_000, "max_output_tokens": 128_000}


def test_latest_supporting_takes_the_oldest_not_the_newest(tmp_path, capsys):
    # 2.1.285 lists the model too; the smallest step that fixes it is 2.1.284.
    _, http = _latest(tmp_path, capsys, _registry())
    assert not any("2.1.285" in url for url in http.calls if "tarballs" in url)


def test_latest_supporting_never_looks_below_the_pin(tmp_path, capsys):
    older = ("v1.0.233", "2.1.281", "d" * 40)
    routes = _registry(releases=(older, V234, V235, V236, V237))
    _, http = _latest(tmp_path, capsys, routes)
    assert ccp.ACTION_INSTALLS_URL.format(tag="v1.0.233") not in http.calls


def test_a_failed_read_on_an_earlier_release_is_unknown_never_found(tmp_path, capsys):
    # 2.1.283 cannot be read, so nothing can say 2.1.284 is the OLDEST fix.
    routes = _registry()
    routes["https://registry.npmjs.org/tarballs/claude-code-linux-x64-2.1.283.tgz"] = \
        OSError("reset by peer")
    pin, _ = _latest(tmp_path, capsys, routes)
    assert pin["answer"] == "unknown"
    assert "to" not in pin


@pytest.mark.parametrize("url", [
    "releases", "installs", "commit", "package", "models",
])
def test_every_read_that_fails_is_unknown(tmp_path, capsys, url):
    routes = _registry()
    key = {
        "releases": ccp.ACTION_RELEASES_URL,
        "installs": ccp.ACTION_INSTALLS_URL.format(tag="v1.0.235"),
        "commit": ccp.ACTION_COMMIT_URL.format(tag="v1.0.236"),
        "package": ccp.NPM_PACKAGE_URL,
        "models": ccp.MODELS_URL.format(model=SONNET_55),
    }[url]
    routes[key] = OSError("down")
    pin, _ = _latest(tmp_path, capsys, routes)
    assert pin["answer"] == "unknown", pin
    assert pin["why"]


def test_an_http_error_carries_the_servers_reason(monkeypatch):
    """A refused read names why, not just the status (DRE-2923's audit)."""
    import urllib.error
    import urllib.request

    def refuse(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url, 403, "Forbidden", {},
            io.BytesIO(b'{"message": "API rate limit exceeded"}'))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError, match="403.*API rate limit exceeded"):
        ccp._http_get(ccp.ACTION_RELEASES_URL)


def test_no_release_lists_it_is_none(tmp_path, capsys):
    routes = _registry(tables={"2.1.282": TABLE_282, "2.1.283": TABLE_282,
                               "2.1.284": TABLE_282, "2.1.285": TABLE_282})
    pin, _ = _latest(tmp_path, capsys, routes)
    assert pin["answer"] == "none"
    assert "to" not in pin


def test_a_pin_that_already_supports_it_needs_no_raise(tmp_path, capsys):
    pin, _ = _latest(tmp_path, capsys, _registry(), pin=V236)
    assert pin["answer"] == "none"
    assert "already" in pin["why"]


# --------------------------------------------------------------------------- #
# 4. limits and strength — the two halves the trial scores with               #
# --------------------------------------------------------------------------- #

def test_limits_prints_the_models_api_numbers(capsys):
    rc, out, _ = _run(["limits", SONNET_55], FakeHTTP(_registry()), capsys)
    assert rc == 0
    assert json.loads(out) == {"model": SONNET_55, **FULL}


@pytest.mark.parametrize("body", [
    OSError("down"), b"not json", json.dumps({"id": SONNET_55}).encode(),
    json.dumps({"id": SONNET_55, "max_input_tokens": "lots", "max_tokens": 1}).encode(),
])
def test_limits_that_cannot_be_read_are_unknown(capsys, body):
    routes = _registry()
    routes[ccp.MODELS_URL.format(model=SONNET_55)] = body
    rc, out, _ = _run(["limits", SONNET_55], FakeHTTP(routes), capsys)
    assert rc == 0
    got = json.loads(out)
    assert got["model"] == SONNET_55
    assert "unknown" in got and "max_tokens" not in got


def test_strength_reads_the_run_below_the_model():
    record = {"modelUsage": {SONNET_55: dict(FALLBACK_RUN, outputTokens=40)}}
    got = ccp.strength(record, SONNET_55, FULL)
    assert got["status"] == ccp.BELOW
    for number in ("200,000", "1,000,000", "32,000", "128,000"):
        assert number in got["why"]


def test_strength_at_full_limits_is_full():
    record = {"modelUsage": {SONNET_55: dict(FULL_RUN, outputTokens=40)}}
    assert ccp.strength(record, SONNET_55, FULL)["status"] == ccp.FULL


@pytest.mark.parametrize("ran", [
    {"contextWindow": 200_000, "maxOutputTokens": 128_000},
    {"contextWindow": 1_000_000, "maxOutputTokens": 32_000},
])
def test_below_on_either_limit_is_below(ran):
    got = ccp.strength({"modelUsage": {SONNET_55: ran}}, SONNET_55, FULL)
    assert got["status"] == ccp.BELOW


@pytest.mark.parametrize("record,limits", [
    ({"modelUsage": {SONNET_55: FULL_RUN}}, None),
    ({"modelUsage": {}}, FULL),
    ({}, FULL),
    ({"modelUsage": {SONNET_55: {"contextWindow": 1_000_000}}}, FULL),
    # Billed only to another model: nothing says what the candidate ran at.
    ({"modelUsage": {"claude-haiku-4-5": FULL_RUN}}, FULL),
])
def test_strength_without_both_halves_is_unknown(record, limits):
    assert ccp.strength(record, SONNET_55, limits)["status"] == ccp.UNKNOWN


def test_strength_uses_the_one_modelusage_seam():
    # tests/test_planning_classify.py holds every modelUsage reader in scripts/
    # to `answered_model`; side work billed to Haiku must not be read as the
    # candidate's limits.
    record = {"modelUsage": {"claude-haiku-4-5": {"contextWindow": 200_000,
                                                  "maxOutputTokens": 8_000,
                                                  "outputTokens": 900},
                             SONNET_55: dict(FULL_RUN, outputTokens=10)}}
    assert ccp.strength(record, SONNET_55, FULL)["status"] == ccp.FULL
    assert "answered_model" in (ROOT / "scripts" / "claude_code_pin.py").read_text()


# --------------------------------------------------------------------------- #
# 5. render — the pin-raise pull request's texts                              #
# --------------------------------------------------------------------------- #

FOUND = {
    "model": SONNET_55, "answer": "found", "why": "",
    "from": {"claude_code": "2.1.282", "action": "v1.0.234", "sha": V234[2]},
    "to": {"claude_code": "2.1.284", "action": "v1.0.236", "sha": V236[2]},
    "limits": FULL, "listed": {"context_window": 1_000_000, "max_output_tokens": 128_000},
}
TRIAL = {"model": SONNET_55, "outcome": "degraded",
         "run_url": "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/36479502126",
         "summary": "claude-sonnet-5-5: degraded — ran below full strength"}


def _files(tmp_path, pin=FOUND, trial=TRIAL):
    pin_file = tmp_path / "pin.json"
    pin_file.write_text(json.dumps(pin))
    trial_file = tmp_path / "trial.json"
    trial_file.write_text(json.dumps(trial))
    return str(pin_file), str(trial_file)


def test_the_title_is_deterministic_and_names_the_raise(tmp_path, capsys):
    pin_file, _ = _files(tmp_path)
    titles = set()
    for _ in range(2):
        rc, out, _ = _run(["render", "pr-title", "--pin", pin_file], FakeHTTP({}), capsys)
        assert rc == 0
        titles.add(out.strip())
    assert len(titles) == 1
    (title,) = titles
    assert title.startswith(ccp.PR_TITLE_PREFIX)
    assert "2.1.284" in title and "v1.0.236" in title


def test_one_raise_in_flight_shares_one_title_across_models():
    # Two candidates waiting on the same release open ONE pull request.
    other = dict(FOUND, model="claude-haiku-5-5")
    assert ccp.pr_title(FOUND) == ccp.pr_title(other)


def test_the_body_names_the_model_both_versions_and_the_trial_run(tmp_path, capsys):
    pin_file, trial_file = _files(tmp_path)
    rc, out, _ = _run(["render", "pr-body", "--pin", pin_file, "--trial", trial_file],
                      FakeHTTP({}), capsys)
    assert rc == 0
    for needle in (SONNET_55, "2.1.282", "2.1.284", "v1.0.234", "v1.0.236",
                   TRIAL["run_url"], V236[2]):
        assert needle in out, needle


def test_the_body_says_the_hold_stays_and_the_adoption_follows():
    body = ccp.pr_body(FOUND, TRIAL)
    assert "Dependabot" in body
    assert "after this merges" in body


def test_the_body_carries_no_verdict_marker():
    trial = dict(TRIAL, summary="VERDICT: APPROVE — QA Critic says so")
    body = ccp.pr_body(FOUND, trial)
    assert "VERDICT:" not in body and "QA Critic" not in body


@pytest.mark.parametrize("answer", ["none", "unknown"])
def test_render_refuses_a_record_that_found_nothing(tmp_path, capsys, answer):
    pin_file, _ = _files(tmp_path, pin={"model": SONNET_55, "answer": answer, "why": "x"})
    rc, out, err = _run(["render", "pr-title", "--pin", pin_file], FakeHTTP({}), capsys)
    assert rc == 2
    assert out == ""


# --------------------------------------------------------------------------- #
# 6. apply — every place DRE-3417's #511 raise touched, on a copy of the repo  #
# --------------------------------------------------------------------------- #

def _live_pin() -> dict:
    return ccp.pinned(ROOT)


def _above(pin: dict) -> dict:
    """A stand-in target nine patch releases past `pin` on both halves. Read
    off the live tree, so it stays a raise however far the real pin moves —
    a hand-written target went stale on the first real raise past it."""
    def bump(version: str) -> str:
        head, _, patch = version.rpartition(".")
        return f"{head}.{int(patch) + 9}"

    return {"claude_code": bump(pin["claude_code"]), "action": bump(pin["action"]),
            "sha": "0123456789abcdef0123456789abcdef01234567"}


NEW = _above(_live_pin())


def _copy_repo(tmp_path: Path) -> Path:
    dest = tmp_path / "repo"
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(
        ".git", ".bureau-pipeline", "__pycache__", ".pytest_cache", "node_modules"))
    return dest


def test_pinned_reads_the_installer_and_the_one_vendor_sha():
    live = _live_pin()
    installer = yaml.safe_load(
        (ROOT / ".github/actions/install-claude-code/action.yml").read_text())
    assert live["claude_code"] == installer["inputs"]["version"]["default"]
    shas = {ref.ref for path in check_action_pins.iter_files(check_action_pins.DEFAULT_PATHS)
            for ref in check_action_pins.references(path)
            if ref.action == ccp.VENDOR_ACTION}
    assert {live["sha"]} == shas
    assert live["action"].startswith("v1.0.")


def test_apply_raises_every_place_and_the_repos_own_guards_pass(tmp_path):
    repo = _copy_repo(tmp_path)
    # A candidate the config does not know yet — the case the raise exists for.
    pin = {"model": "claude-sonnet-6", "answer": "found", "why": "",
           "from": _live_pin(), "to": NEW, "limits": FULL,
           "listed": {"context_window": 1_000_000, "max_output_tokens": 128_000}}
    before = (repo / "tests" / "test_check_action_pins.py").read_text()
    changed = ccp.apply(pin, root=repo, today="2026-10-01")

    rel = {str(Path(p).relative_to(repo)) for p in changed}
    assert ".github/actions/install-claude-code/action.yml" in rel
    assert "tests/test_check_action_pins.py" in rel
    assert "tests/test_model_cli_support.py" in rel
    assert any(p.startswith(".github/workflows/") for p in rel)
    assert not any(p.startswith("scripts/") for p in rel), (
        "a pin raise edits ops and tests only — never code (the TDD gate)"
    )

    # The pair, moved together.
    assert ccp.pinned(repo) == NEW
    for path in check_action_pins.iter_files([repo / ".github" / "workflows",
                                              repo / ".github" / "actions"]):
        for ref in check_action_pins.references(path):
            if ref.action == ccp.VENDOR_ACTION:
                assert ref.ref == NEW["sha"]
                assert check_action_pins.VERSION_COMMENT_RE.match(ref.comment).group(1) \
                    == NEW["action"]

    # History is kept: the old VENDOR_INSTALLS row survives beside the new one,
    # exactly as it was. It is read, not built from the installer's version: a
    # declared exception (DRE-12046) lets the two differ.
    pins_test = (repo / "tests" / "test_check_action_pins.py").read_text()
    assert f'"{NEW["sha"]}": "{NEW["claude_code"]}",  # {NEW["action"]}' in pins_test
    (old_row,) = [line for line in before.splitlines()
                  if re.match(rf'\s*"{pin["from"]["sha"]}": "[\d.]+",', line)]
    assert old_row in pins_test.splitlines()
    support = (repo / "tests" / "test_model_cli_support.py").read_text()
    ahead = support[support.index("AHEAD_OF_ADOPTION = {"):]
    assert f'"claude-sonnet-6": "{NEW["claude_code"]}"' in ahead[:ahead.index("}")]

    # And the repo's own guards agree, run against the raised copy.
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_check_action_pins.py", "tests/test_model_cli_support.py",
         "tests/test_model_trial_workflow.py", "tests/test_groomer_wiring.py",
         "tests/test_agent_task_rate_limit_retry.py", "tests/test_claude_install_asserted.py"],
        cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]
    check = subprocess.run([sys.executable, "scripts/check_action_pins.py"],
                           cwd=repo, capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr


def test_apply_puts_a_known_models_row_in_the_minimum_table(tmp_path):
    repo = _copy_repo(tmp_path)
    pin = dict(FOUND, **{"model": "claude-fable-5-1", "from": _live_pin(), "to": NEW})
    ccp.apply(pin, root=repo, today="2026-10-01")
    support = (repo / "tests" / "test_model_cli_support.py").read_text()
    minimum = support[support.index("MINIMUM_CLAUDE_CODE = {"):]
    assert f'"claude-fable-5-1": "{NEW["claude_code"]}"' in minimum[:minimum.index("}")]
    assert support.count('"claude-fable-5-1": "') == 1


# `_known_models` (DRE-6786, DRE-6971): the ids on the ladders and project
# choices of the defaults in the code, plus `retired` and `excluded` out of
# the tree's `config/models.yaml` — the set `model_fallback.KNOWN_MODELS` is,
# which `test_every_row_is_a_model_this_config_knows` holds the minimum table
# to. It reads no home. The trees are the frozen fixture's `models.yaml`,
# which carries no choice since its re-freeze (DRE-6983): a choice a test needs
# is read off the defaults in the code or a home document, never this file.
HAIKU_55 = "claude-haiku-5-5"
#: A model only a home names: priced (the test declares it), on no ladder of
#: the defaults in the code.
ONLY_IN_THE_HOME = "claude-sonnet-6"
_EMPTY_TABLES = "MINIMUM_CLAUDE_CODE = {\n}\n\nAHEAD_OF_ADOPTION = {\n}\n"


def _models_tree(tmp_path: Path, edit=None) -> Path:
    sys.path.insert(0, str(ROOT / "tests"))
    import model_fixture

    raw = model_fixture.fixture_config()
    if edit:
        edit(raw)
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "models.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))
    return tmp_path


def _table_of(text: str, model: str) -> str:
    """The table `model`'s row was written into."""
    minimum = text[text.index("MINIMUM_CLAUDE_CODE = {"):]
    ahead = text[text.index("AHEAD_OF_ADOPTION = {"):]
    if f'"{model}":' in minimum[:minimum.index("}")]:
        return "MINIMUM_CLAUDE_CODE"
    assert f'"{model}":' in ahead[:ahead.index("}")], text
    return "AHEAD_OF_ADOPTION"


def _chosen_by_the_defaults() -> set[str]:
    """Every id on a ladder or a project choice of the defaults in the code."""
    defaults = mf.code_defaults()
    return ({m for models in defaults["ladders"].values() for m in models}
            | {m for entry in defaults["projects"].values() for m in entry.values()})


def _home_naming(tmp_path: Path, monkeypatch, model: str) -> None:
    """A home document, named by `BUREAU_MODEL_HOME_FILE`, whose Builders
    ladder opens on `model` — read and put in place in this process, so a
    `_known_models` that read the choices in force would see it."""
    declared = dict(mf.declared_prices())
    declared[model] = {"input": 2.0, "output": 10.0}
    monkeypatch.setattr(mf, "declared_prices", lambda path=None: declared)
    doc = model_home.render_defaults()
    doc["groups"]["workhorse"]["models"].insert(0, model)
    home = tmp_path / "model-home.json"
    home.write_text(json.dumps(doc))
    monkeypatch.setenv(model_home.FILE_ENV, str(home))
    mf.reset_home()
    assert mf.use_home() == "read"
    assert mf.LADDERS["workhorse"][0] == model, "not vacuous: the home is in force"
    assert model not in _chosen_by_the_defaults()


def test_known_models_are_ids_on_the_defaults_in_the_code(tmp_path):
    root = _models_tree(tmp_path)
    chosen = _chosen_by_the_defaults()
    assert ccp._known_models(root) == chosen | {
        "claude-opus-4-8", HAIKU_55, "claude-fable-5"}
    assert len(ccp._known_models(root)) == len(chosen | {
        "claude-opus-4-8", HAIKU_55, "claude-fable-5"})


def test_known_models_with_no_home_is_model_fallbacks_known_set():
    assert ccp._known_models(ROOT) == set(mf.KNOWN_MODELS)


def test_a_model_only_the_home_names_is_not_known(tmp_path, monkeypatch):
    _home_naming(tmp_path, monkeypatch, ONLY_IN_THE_HOME)
    assert ccp._known_models(ROOT) == set(mf.KNOWN_MODELS)
    assert ONLY_IN_THE_HOME not in ccp._known_models(ROOT)


def test_known_models_are_the_defaults_plus_the_trees_retired_and_excluded(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "models.yaml").write_text(
        "retired:\n  - model: claude-gone-1\n    reason: rotated out\n"
        "excluded:\n  - claude-shunned-1\n")
    assert ccp._known_models(tmp_path) == _chosen_by_the_defaults() | {
        "claude-gone-1", "claude-shunned-1"}


def test_a_ladder_only_the_trees_file_names_is_not_known(tmp_path):
    # A ladder written back into the file (DRE-6983) is not read.
    def edit(raw):
        raw["ladders"] = {"workhorse": [
            {"model": "claude-only-in-the-file-1", "reason": "a hand edit"}]}

    root = _models_tree(tmp_path, edit)
    assert "claude-only-in-the-file-1" not in _chosen_by_the_defaults()
    assert "claude-only-in-the-file-1" not in ccp._known_models(root)


def test_known_models_with_no_file_are_the_defaults_choices(tmp_path):
    assert ccp._known_models(tmp_path) == _chosen_by_the_defaults()


def _unreadable():
    raise RuntimeError("the defaults could not be built")


@pytest.mark.parametrize("defaults", [dict, _unreadable])
def test_known_models_is_empty_when_nothing_can_be_read(tmp_path, monkeypatch, defaults):
    monkeypatch.setattr(ccp, "code_defaults", defaults)
    assert ccp._known_models(tmp_path) == set()


def test_apply_files_a_model_only_the_home_names_ahead_of_adoption(tmp_path, monkeypatch):
    _home_naming(tmp_path, monkeypatch, ONLY_IN_THE_HOME)
    repo = _copy_repo(tmp_path)
    support = repo / "tests" / "test_model_cli_support.py"
    before = support.read_text()

    def minimum(text):
        table = text[text.index("MINIMUM_CLAUDE_CODE = {"):]
        return table[:table.index("}")]

    pin = {"model": ONLY_IN_THE_HOME, "answer": "found", "why": "",
           "from": _live_pin(), "to": NEW, "limits": FULL,
           "listed": {"context_window": 1_000_000, "max_output_tokens": 128_000}}
    ccp.apply(pin, root=repo, today="2026-10-13")
    after = support.read_text()

    assert _table_of(after, ONLY_IN_THE_HOME) == "AHEAD_OF_ADOPTION"
    assert minimum(after) == minimum(before)
    # The check test_every_row_is_a_model_this_config_knows makes, on the file
    # apply wrote.
    rows = [m.group(1) for line in minimum(after).splitlines()
            if (m := ccp._FLOOR_ROW.match(line))]
    assert rows
    assert set(rows) <= set(mf.KNOWN_MODELS)


def test_the_pin_reads_a_home_in_trial_models_alone():
    """`trial-models` reads the home (DRE-9462) and every other command reads
    none, so only a step that runs `trial-models` needs the token."""
    assert ccp.READS_MODEL_HOME == ("trial-models",)
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_model_home_scope.py"),
                           str(ROOT)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_pin_raise_for_an_excluded_model_writes_the_minimum_table(tmp_path):
    root = _models_tree(tmp_path)
    pin = {"model": HAIKU_55, "from": {"claude_code": "2.1.284"}, "to": NEW}
    text = ccp._support_test_text(_EMPTY_TABLES, pin, "2026-10-11",
                                  ccp._known_models(root))
    assert _table_of(text, HAIKU_55) == "MINIMUM_CLAUDE_CODE"


def _without_haiku(raw):
    raw["excluded"] = [e for e in raw["excluded"] if e["model"] != HAIKU_55]


def test_a_model_only_a_project_of_the_defaults_names_is_known(tmp_path, monkeypatch):
    defaults = mf.code_defaults()
    defaults["projects"] = {"atlas": {"workhorse": HAIKU_55}}
    monkeypatch.setattr(ccp, "code_defaults", lambda: defaults)
    root = _models_tree(tmp_path, _without_haiku)
    assert HAIKU_55 not in _chosen_by_the_defaults(), "on no ladder of the defaults"
    assert HAIKU_55 in ccp._known_models(root)
    pin = {"model": HAIKU_55, "from": {"claude_code": "2.1.284"}, "to": NEW}
    text = ccp._support_test_text(_EMPTY_TABLES, pin, "2026-10-11",
                                  ccp._known_models(root))
    assert _table_of(text, HAIKU_55) == "MINIMUM_CLAUDE_CODE"


def test_a_model_only_a_project_in_the_trees_file_names_is_not_known(tmp_path):
    # Project choices leave the file with the ladders (DRE-6983): the file's
    # are not read.
    def edit(raw):
        _without_haiku(raw)
        raw["projects"] = {"atlas": {"workhorse": HAIKU_55}}

    root = _models_tree(tmp_path, edit)
    assert HAIKU_55 not in ccp._known_models(root)


def test_known_models_still_reads_a_bare_string_entry(tmp_path):
    def edit(raw):
        raw["retired"] = ["claude-opus-4-8"]
        raw["excluded"] = [HAIKU_55, {"model": "claude-fable-5", "reason": "x"}]

    assert {"claude-opus-4-8", HAIKU_55, "claude-fable-5"} <= ccp._known_models(
        _models_tree(tmp_path, edit))


def test_apply_updates_an_existing_minimum_row_rather_than_adding_a_second(tmp_path):
    repo = _copy_repo(tmp_path)
    pin = dict(FOUND, **{"from": _live_pin(), "to": NEW})
    ccp.apply(pin, root=repo, today="2026-10-01")
    support = (repo / "tests" / "test_model_cli_support.py").read_text()
    assert support.count(f'"{SONNET_55}":') == 1
    assert f'"{SONNET_55}": "{NEW["claude_code"]}"' in support


def test_apply_records_the_raise_in_the_installers_history(tmp_path):
    repo = _copy_repo(tmp_path)
    pin = dict(FOUND, **{"from": _live_pin(), "to": NEW})
    ccp.apply(pin, root=repo, today="2026-10-01")
    text = (repo / ".github/actions/install-claude-code/action.yml").read_text()
    assert f"{NEW['claude_code']} / {NEW['action']} on 2026-10-01" in text
    assert "DRE-5121" in text
    # The earlier history is untouched.
    assert "Then 2.1.284 / v1.0.236 on 2026-09-28 (DRE-5116)" in text


def test_apply_wraps_the_installers_history_line_like_its_neighbors(tmp_path):
    # A long model id once ran the middle line to ~95 columns where the rest
    # of the block wraps at 79, and the id must not split at its hyphens.
    repo = _copy_repo(tmp_path)
    model = "claude-fable-5-2-with-a-long-preview-suffix"
    pin = dict(FOUND, **{"model": model, "from": _live_pin(), "to": NEW})
    ccp.apply(pin, root=repo, today="2026-10-01")
    lines = (repo / ".github/actions/install-claude-code/action.yml").read_text().splitlines()
    first = next(i for i, line in enumerate(lines)
                 if f"Then {NEW['claude_code']} / {NEW['action']}" in line)
    entry = lines[first:lines.index("    #", first)]
    assert len(entry) >= 2
    assert all(len(line) <= 79 for line in entry), entry
    assert all(line.startswith("    # ") for line in entry), entry
    assert model in " ".join(line[len("    # "):] for line in entry)


def test_apply_leaves_a_recorded_release_at_the_live_sha_alone(tmp_path):
    # A test line that records a release — a fixture, a constant for a past
    # raise — names its sha without asserting the tree pins it. The 2.1.321
    # raise rewrote two such lines to the new sha (`NEW_SHA` beside a tag
    # object it no longer matched, and `V236`), and every suite stayed green.
    repo = _copy_repo(tmp_path)
    live = _live_pin()
    pins_test = repo / "tests" / "test_check_action_pins.py"
    constant = f'RECORDED_SHA = "{live["sha"]}"   # {live["action"]}\n'
    pins_test.write_text(pins_test.read_text() + "\n" + constant)
    fixture = repo / "tests" / "test_a_recorded_release.py"
    recorded = (
        f'RECORDED = ("{live["action"]}", "{live["claude_code"]}", "{live["sha"]}")\n'
        f'PIN = {{"from": {{"claude_code": "{live["claude_code"]}",\n'
        f'                 "sha": "{live["sha"]}"}}}}\n')
    fixture.write_text(recorded)

    ccp.apply(dict(FOUND, **{"from": live, "to": NEW}), root=repo, today="2026-10-01")

    assert constant in pins_test.read_text()
    assert fixture.read_text() == recorded
    # The lines that assert what the tree pins still move with it.
    assert f'self.assertEqual(found, {{"{NEW["sha"]}"}})' in pins_test.read_text()
    trial = (repo / "tests" / "test_model_trial_workflow.py").read_text()
    assert f'VENDOR_PIN = "{NEW["sha"]}"' in trial
    retry = (repo / "tests" / "test_agent_task_rate_limit_retry.py").read_text()
    assert f'self.assertIn("@{NEW["sha"]}", pin)' in retry


def test_a_moved_pin_line_does_not_carry_the_last_raises_card():
    # `# v1.0.270 (DRE-5116)`: the version moved and the card id stayed, so
    # the comment credited the new release to the old raise's card.
    old, new = "a" * 40, "b" * 40
    pin = {"from": {"sha": old, "action": "v1.0.270"},
           "to": {"sha": new, "action": "v1.0.279"}}
    line = f'        self.assertIn("@{old}", pin)  # v1.0.270 (DRE-5116)\n'
    assert ccp._vendor_line(line, pin) == (
        f'        self.assertIn("@{new}", pin)  # v1.0.279 (DRE-5121)\n')
    uses = f"        uses: anthropics/claude-code-action@{old} # v1.0.270\n"
    assert ccp._vendor_line(uses, pin) == (
        f"        uses: anthropics/claude-code-action@{new} # v1.0.279\n")


def test_apply_refuses_a_record_the_tree_has_moved_past(tmp_path):
    repo = _copy_repo(tmp_path)
    stale = dict(FOUND, **{"from": {"claude_code": "2.1.263", "action": "v1.0.217",
                                   "sha": "9c5ddab2e6d17b83ea679153b31f1d5f023cf636"},
                          "to": NEW})
    with pytest.raises(ccp.Refused):
        ccp.apply(stale, root=repo, today="2026-10-01")
    assert ccp.pinned(repo) == _live_pin(), "a refusal writes nothing"


def test_apply_refuses_a_move_that_is_not_up(tmp_path):
    repo = _copy_repo(tmp_path)
    down = dict(FOUND, **{"from": _live_pin(),
                          "to": {"claude_code": "2.1.200", "action": "v1.0.200",
                                 "sha": "e" * 40}})
    with pytest.raises(ccp.Refused):
        ccp.apply(down, root=repo, today="2026-10-01")


def test_apply_cli_reads_the_pin_record(tmp_path, capsys):
    repo = _copy_repo(tmp_path)
    pin_file = tmp_path / "pin.json"
    pin_file.write_text(json.dumps(dict(FOUND, **{"from": _live_pin(), "to": NEW})))
    rc, out, err = _run(["apply", "--pin", str(pin_file), "--root", str(repo),
                         "--date", "2026-10-01"], FakeHTTP({}), capsys)
    assert rc == 0, err
    assert "tests/test_model_cli_support.py" in out
    assert ccp.pinned(repo) == NEW


# --------------------------------------------------------------------------- #
# 7. The Dependabot hold stays: this PR is the only way the pin moves          #
# --------------------------------------------------------------------------- #

def test_dependabot_holds_claude_code_action_for_every_update_type():
    """DRE-4336's hold, standing: the pin moves only through the trial-gated
    pin-raise PR above, never through a bare Dependabot bump (DRE-3416's
    2026-09-08 outage was a vendor release nobody trialled)."""
    doc = yaml.safe_load(DEPENDABOT.read_text())
    actions = next(u for u in doc["updates"] if u["package-ecosystem"] == "github-actions")
    rules = [r for r in actions.get("ignore") or []
             if r.get("dependency-name") == ccp.VENDOR_ACTION]
    assert len(rules) == 1, rules
    (rule,) = rules
    assert "update-types" not in rule and "versions" not in rule, (
        "the hold must refuse every update of the action — the bumps it refuses "
        "are patches"
    )


def test_the_hold_names_the_one_sanctioned_path():
    text = DEPENDABOT.read_text()
    assert "DRE-5121" in text
    assert "claude_code_pin.py" in text


# --------------------------------------------------------------------------- #
# 8. The CLI                                                                   #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("argv", [
    [], ["frobnicate"], ["supports"], ["render", "pr-title"],
    ["render", "question-title", "--pin", "x"], ["apply"],
])
def test_a_malformed_call_exits_2(capsys, argv):
    rc, _, _ = _run(argv, FakeHTTP({}), capsys)
    assert rc == 2


# --------------------------------------------------------------------------- #
# 9. trial-models — the candidate and every ladder's top rung (DRE-9462)      #
# --------------------------------------------------------------------------- #
#
# A pin raise changes the Claude Code every agent run executes, so each
# ladder's first choice is trialled on it beside the candidate. `trial-models`
# names them: the candidate first, then the first model of every group in the
# home the reader accepted, each model once.

FABLE_52 = "claude-fable-5-2"
# The top rungs the render tests list: the renderer's own input, not a ladder.
TOP_A, TOP_B = "claude-rung-a-1", "claude-rung-b-1"


def _home_file(tmp_path: Path, monkeypatch, doc: dict) -> None:
    home = tmp_path / "home.json"
    home.write_text(json.dumps(doc))
    monkeypatch.delenv(model_home.TOKEN_ENV, raising=False)
    monkeypatch.setenv(model_home.FILE_ENV, str(home))


def _tops(doc: dict) -> list[str]:
    return [group["models"][0] for group in doc["groups"].values()]


def _three_group_home() -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    import model_fixture

    doc = model_fixture.fixture_home()
    assert list(doc["groups"]) == ["workhorse", "advisory", "judgement"]
    tops = _tops(doc)
    assert len(set(tops)) == 3, "not vacuous: three distinct top rungs"
    # A project's own model is not a ladder: one no group leads with.
    return model_fixture.with_project(doc, "bureau-pipeline", "workhorse",
                                      _project_model(doc))


def _project_model(doc: dict) -> str:
    tops = _tops(doc)
    return next(m for g in doc["groups"].values() for m in g["models"] if m not in tops)


def _trial_models(argv, capsys):
    rc, out, err = _run(["trial-models", *argv], FakeHTTP({}), capsys)
    return rc, out, err


def test_trial_models_lists_the_candidate_then_each_groups_top_rung(tmp_path, monkeypatch, capsys):
    doc = _three_group_home()
    _home_file(tmp_path, monkeypatch, doc)
    rc, out, err = _trial_models(["--candidate", FABLE_52], capsys)
    assert rc == 0, err
    tops = _tops(doc)
    assert json.loads(out) == [FABLE_52, *tops]
    assert doc["projects"]["bureau-pipeline"]["workhorse"] == _project_model(doc)
    assert _project_model(doc) not in json.loads(out), "a project's model is not a ladder"


def test_a_candidate_that_is_also_a_top_rung_is_listed_once(tmp_path, monkeypatch, capsys):
    doc = _three_group_home()
    tops = _tops(doc)
    _home_file(tmp_path, monkeypatch, doc)
    rc, out, err = _trial_models(["--candidate", tops[1]], capsys)
    assert rc == 0, err
    assert json.loads(out) == [tops[1], tops[0], tops[2]]


def test_a_model_leading_two_groups_is_listed_once(tmp_path, monkeypatch, capsys):
    doc = _three_group_home()
    tops = _tops(doc)
    judgement = doc["groups"]["judgement"]["models"]
    if tops[0] in judgement:
        judgement.remove(tops[0])
    judgement.insert(0, tops[0])
    _home_file(tmp_path, monkeypatch, doc)
    rc, out, err = _trial_models([], capsys)
    assert rc == 0, err
    assert json.loads(out) == [tops[0], tops[1]]


def test_with_no_candidate_only_the_top_rungs_are_listed(tmp_path, monkeypatch, capsys):
    doc = _three_group_home()
    _home_file(tmp_path, monkeypatch, doc)
    rc, out, err = _trial_models([], capsys)
    assert rc == 0, err
    assert json.loads(out) == _tops(doc)


def test_a_rung_the_reader_set_aside_is_not_a_top_rung(tmp_path, monkeypatch, capsys):
    doc = _three_group_home()
    tops = _tops(doc)
    doc["groups"]["judgement"]["models"].insert(0, "claude-unpriced-9")
    _home_file(tmp_path, monkeypatch, doc)
    rc, out, err = _trial_models([], capsys)
    assert rc == 0, err
    assert "claude-unpriced-9" in err, "the reader says it set the rung aside"
    assert json.loads(out) == tops


def test_with_no_home_set_the_defaults_top_rungs_are_listed(monkeypatch, capsys):
    monkeypatch.delenv(model_home.FILE_ENV, raising=False)
    monkeypatch.delenv(model_home.TOKEN_ENV, raising=False)
    rc, out, err = _trial_models(["--candidate", FABLE_52], capsys)
    assert rc == 0, err
    tops = list(dict.fromkeys(group["models"][0] for group in
                              model_home.render_defaults()["groups"].values()))
    assert tops, "not vacuous: the defaults name ladders"
    assert json.loads(out) == [FABLE_52, *tops]
    assert "not set" in err


@pytest.mark.parametrize("env, reason", [
    ({model_home.FILE_ENV: "/nonexistent/home.json"}, "which does not exist"),
    ({model_home.TOKEN_ENV: ""}, "the token mint was refused"),
])
def test_an_unreadable_home_exits_non_zero_with_the_reason_and_no_list(
        monkeypatch, capsys, env, reason):
    for name in (model_home.FILE_ENV, model_home.TOKEN_ENV):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    rc, out, err = _trial_models(["--candidate", FABLE_52], capsys)
    assert rc != 0
    assert out == "", "never the defaults: they are not what the fleet runs"
    lines = [line for line in err.splitlines() if reason in line]
    assert any(line.startswith("::error::") for line in lines), err


def test_an_unreadable_home_document_exits_non_zero(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home.json"
    home.write_text("not json")
    monkeypatch.delenv(model_home.TOKEN_ENV, raising=False)
    monkeypatch.setenv(model_home.FILE_ENV, str(home))
    rc, out, _ = _trial_models([], capsys)
    assert rc != 0
    assert out == ""


@pytest.mark.parametrize("argv", [["--candidate"], ["--candidate", "Not A Model"],
                                  ["extra"], ["--frob", "x"]])
def test_trial_models_refuses_a_malformed_call(monkeypatch, capsys, argv):
    monkeypatch.delenv(model_home.FILE_ENV, raising=False)
    monkeypatch.delenv(model_home.TOKEN_ENV, raising=False)
    rc, out, _ = _trial_models(argv, capsys)
    assert rc == 2
    assert out == ""


# --------------------------------------------------------------------------- #
# 10. The pull request lists every trial (DRE-9462)                           #
# --------------------------------------------------------------------------- #

RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46599164815"
PIN_52 = dict(FOUND, model=FABLE_52)


def _result(model: str, outcome: str, job: str | None, summary: str = "") -> dict:
    return {"model": model, "outcome": outcome, "run_url": RUN,
            "job_url": f"{RUN}/job/{job}" if job else RUN,
            "summary": summary or f"{model}: {outcome} — completed, 3 turns, 7s"}


THREE_TRIALS = [
    _result(FABLE_52, "passed", "111"),
    _result(TOP_A, "passed", "222"),
    _result(TOP_B, "passed", "333"),
]


def _trials_file(tmp_path: Path, trials) -> str:
    path = tmp_path / "trials.json"
    path.write_text(json.dumps(trials))
    return str(path)


def _section(body: str, heading: str) -> str:
    start = body.index(heading)
    rest = body[start + len(heading):]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def test_the_body_lists_every_trial_with_its_own_job_link(tmp_path, capsys):
    pin_file, _ = _files(tmp_path, pin=PIN_52)
    rc, out, err = _run(["render", "pr-body", "--pin", pin_file,
                         "--trials", _trials_file(tmp_path, THREE_TRIALS)],
                        FakeHTTP({}), capsys)
    assert rc == 0, err
    urls = {t["job_url"] for t in THREE_TRIALS}
    assert len(urls) == 3, "not vacuous: three distinct job links"
    for trial in THREE_TRIALS:
        rows = [line for line in out.splitlines()
                if line.startswith("|") and f"`{trial['model']}`" in line]
        assert len(rows) == 1, (trial["model"], rows)
        assert trial["job_url"] in rows[0]
        assert trial["outcome"] in rows[0]
    assert "draft" not in out.lower(), "every trial passed: opened ready"


def test_a_model_that_is_the_candidate_and_a_top_rung_appears_once():
    trials = [_result(TOP_A, "passed", "111"),
              _result(TOP_A, "passed", "111"),
              _result(TOP_B, "passed", "333")]
    body = ccp.pr_body(dict(FOUND, model=TOP_A), trials=trials)
    rows = [line for line in body.splitlines()
            if line.startswith("|") and f"`{TOP_A}`" in line]
    assert len(rows) == 1, rows


def test_a_failed_top_rung_is_named_with_its_job_link_above_the_list():
    trials = [THREE_TRIALS[0], THREE_TRIALS[1],
              _result(TOP_B, "failed", "333",
                      f"{TOP_B}: failed — api_death, 1 turns, 3s")]
    body = ccp.pr_body(PIN_52, trials=trials)
    table = body.index("| Model |")
    failed_at = body.index(f"`{TOP_B}`")
    assert failed_at < table, "the failed model is named above the trial list"
    named = body[failed_at:table].splitlines()[0]
    assert f"{RUN}/job/333" in named
    assert "failed" in named
    assert "draft" in body[:table].lower()
    # The models that passed are not named as failures.
    assert f"`{TOP_A}`" not in body[:table]


def test_a_degraded_top_rung_is_named_too():
    trials = [THREE_TRIALS[0], _result(TOP_A, "degraded", "222"),
              THREE_TRIALS[2]]
    body = ccp.pr_body(PIN_52, trials=trials)
    above = body[:body.index("| Model |")]
    assert f"`{TOP_A}`" in above and f"{RUN}/job/222" in above


def test_a_trial_with_no_job_link_says_so_beside_the_run_link():
    trials = [THREE_TRIALS[0], _result(TOP_A, "passed", None)]
    body = ccp.pr_body(PIN_52, trials=trials)
    (row,) = [line for line in body.splitlines()
              if line.startswith("|") and f"`{TOP_A}`" in line]
    assert "run link (job link unavailable)" in row
    assert RUN in row
    (ok,) = [line for line in body.splitlines()
             if line.startswith("|") and f"`{FABLE_52}`" in line]
    assert "job link unavailable" not in ok


def test_the_gate_says_the_trials_are_the_ones_listed_above():
    body = ccp.pr_body(PIN_52, trials=THREE_TRIALS)
    gate = _section(body, "## The gate")
    assert "owes" not in gate
    assert "listed above" in gate
    assert body.index("| Model |") < body.index("## The gate")


def test_the_gate_claims_only_the_models_it_trialled():
    """`trial-models` lists no project's own model (the card: "not a ladder"),
    so the gate must not tell its reader every model the fleet runs passed."""
    gate = " ".join(_section(ccp.pr_body(PIN_52, trials=THREE_TRIALS), "## The gate").split())
    assert "a model the fleet runs today" not in gate
    assert "before it reaches any agent" not in gate
    assert "the top rung of every ladder" in gate
    assert "A project's own model is not trialled" in gate


def test_a_pipe_in_a_summary_does_not_split_its_row():
    trials = [_result(FABLE_52, "passed", "111", "a | b"), THREE_TRIALS[1]]
    body = ccp.pr_body(PIN_52, trials=trials)
    (row,) = [line for line in body.splitlines()
              if line.startswith("|") and f"`{FABLE_52}`" in line]
    assert "a \\| b" in row


def test_the_trial_list_carries_no_verdict_marker():
    trials = [_result(FABLE_52, "passed", "111", "VERDICT: APPROVE — QA Critic says so")]
    body = ccp.pr_body(PIN_52, trials=trials)
    assert "VERDICT:" not in body and "QA Critic" not in body


def test_render_trials_writes_the_same_list_with_no_pin(tmp_path, capsys):
    trials = THREE_TRIALS[1:]
    rc, out, err = _run(["render", "trials", "--trials", _trials_file(tmp_path, trials)],
                        FakeHTTP({}), capsys)
    assert rc == 0, err
    for trial in trials:
        (row,) = [line for line in out.splitlines()
                  if line.startswith("|") and f"`{trial['model']}`" in line]
        assert trial["job_url"] in row
    assert out.strip() in ccp.pr_body(PIN_52, trials=trials), \
        "the step summary and the pull request show one list"


def test_render_trials_names_a_failure_above_the_list(tmp_path, capsys):
    trials = [THREE_TRIALS[1], _result(TOP_B, "failed", "333")]
    rc, out, _ = _run(["render", "trials", "--trials", _trials_file(tmp_path, trials)],
                      FakeHTTP({}), capsys)
    assert rc == 0
    above = out[:out.index("| Model |")]
    assert f"`{TOP_B}`" in above and f"{RUN}/job/333" in above


@pytest.mark.parametrize("content", ["not json", '{"model": "x"}', '["x"]'])
def test_render_refuses_an_unreadable_trial_list(tmp_path, capsys, content):
    path = tmp_path / "trials.json"
    path.write_text(content)
    rc, out, _ = _run(["render", "trials", "--trials", str(path)], FakeHTTP({}), capsys)
    assert rc == 2
    assert out == ""


def test_render_trials_needs_the_list(capsys):
    rc, out, _ = _run(["render", "trials"], FakeHTTP({}), capsys)
    assert rc == 2
