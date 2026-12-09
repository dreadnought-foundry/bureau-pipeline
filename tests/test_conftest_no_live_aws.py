"""No test can reach the operator's live Linear key through AWS (DRE-9985).

`linear_ops.api_key` returns `LINEAR_API_KEY` only when it is non-empty. With
the key empty or absent, outside GitHub Actions, it reads the operator's key
from Secrets Manager with the `aws` CLI. The suite's autouse fixture sets
`LINEAR_API_KEY=test-key`, but several tests start a subprocess with the key
blanked, and on an operator's machine with live AWS credentials that
subprocess took the fallback: on 2026-10-02 one of them wrote to live Linear
from a builder run. CI never sees it, because CI sets `GITHUB_ACTIONS=true`.

What these cases pin, for every test and every subprocess a test starts:

  * `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` name existing empty
    files, so the profile `api_key` forces is in neither and the CLI stops
    before any credential lookup;
  * `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` are
    absent, and `AWS_EC2_METADATA_DISABLED` is `true`;
  * so `api_key()` with an empty key fails closed with its `RuntimeError`;
  * and all of it holds against a shell that exports live-looking AWS keys and
    its own AWS files, which CI never does (the last case below).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import linear_ops  # noqa: E402

FILE_NAMES = ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE")
ABSENT_NAMES = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")


def _assert_isolated(env) -> None:
    for name in FILE_NAMES:
        path = env.get(name)
        assert path, f"{name} is not set"
        assert Path(path).is_file(), f"{name}={path} is not an existing file"
        assert Path(path).read_bytes() == b"", f"{name}={path} is not empty"
    for name in ABSENT_NAMES:
        assert name not in env, f"{name} reaches the test"
    assert env.get("AWS_EC2_METADATA_DISABLED") == "true"


def _isolated(env) -> bool:
    try:
        _assert_isolated(env)
    except AssertionError:
        return False
    return True


def test_every_test_sees_empty_aws_files_no_keys_and_no_metadata():
    _assert_isolated(os.environ)


def test_a_subprocess_with_a_blanked_linear_key_inherits_the_same_values():
    probe = (
        "import json, os\n"
        "names = %r\n"
        "print(json.dumps({n: os.environ.get(n) for n in names}))\n"
    ) % (FILE_NAMES + ABSENT_NAMES + ("AWS_EC2_METADATA_DISABLED",),)
    out = subprocess.run(
        [sys.executable, "-c", probe],
        env=dict(os.environ, LINEAR_API_KEY=""),
        capture_output=True, text=True, timeout=60, check=True,
    )
    seen = json.loads(out.stdout)
    for name in FILE_NAMES:
        assert seen[name] == os.environ.get(name)
    _assert_isolated({k: v for k, v in seen.items() if v is not None})


def test_api_key_with_an_empty_key_fails_closed_through_the_real_aws_argv(monkeypatch):
    """The fallback runs the real `aws` argv under an injected runner that
    records the environment it was handed. Only when that environment is the
    isolated one is the command actually run — so this test never reads the
    live secret itself, even on a machine where the isolation is missing."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("LINEAR_API_KEY", "")
    monkeypatch.setitem(linear_ops._budget, "fell_back", False)
    monkeypatch.setattr(linear_ops, "_operator_key", {})
    seen: list[dict] = []

    def runner(argv, **kwargs):
        seen.append({"argv": list(argv), "env": dict(kwargs["env"])})
        if not _isolated(kwargs["env"]):
            return SimpleNamespace(returncode=255, stdout="",
                                   stderr="not isolated: the test refused to run aws")
        return subprocess.run(argv, **kwargs)  # nosec B603 - fixed argv, no shell

    with pytest.raises(RuntimeError):
        linear_ops.api_key(run=runner)
    assert len(seen) == 1
    assert seen[0]["argv"][:3] == ["aws", "secretsmanager", "get-secret-value"]
    _assert_isolated(seen[0]["env"])
    for name in FILE_NAMES:
        assert seen[0]["env"][name] == os.environ[name]
    assert "key" not in linear_ops._operator_key


def test_the_isolation_holds_against_live_looking_aws_values_exported_by_the_shell(tmp_path):
    """CI exports no AWS key, so the cases above cannot see the key removal go.
    Run a probe test in a child pytest under a shell that exports live-looking
    keys and someone else's AWS files: the conftest must replace every one."""
    probe = tmp_path / "test_probe.py"
    probe.write_text(
        "import os\n"
        "from pathlib import Path\n\n"
        "def test_probe():\n"
        "    for name in %r:\n"
        "        assert name not in os.environ, name\n"
        "    for name in %r:\n"
        "        assert not os.environ[name].startswith('/somebody/else/'), name\n"
        "        assert Path(os.environ[name]).is_file(), name\n"
        "        assert Path(os.environ[name]).read_bytes() == b'', name\n"
        "    assert os.environ['AWS_EC2_METADATA_DISABLED'] == 'true'\n"
        % (ABSENT_NAMES, FILE_NAMES)
    )
    conftest = Path(__file__).with_name("conftest.py")
    (tmp_path / "conftest.py").write_text(conftest.read_text())
    env = {
        **os.environ,
        "AWS_ACCESS_KEY_ID": "AKIA" + "X" * 16,
        "AWS_SECRET_ACCESS_KEY": "s" * 40,
        "AWS_SESSION_TOKEN": "t" * 40,
        "AWS_CONFIG_FILE": "/somebody/else/config",
        "AWS_SHARED_CREDENTIALS_FILE": "/somebody/else/credentials",
        "AWS_EC2_METADATA_DISABLED": "false",
    }
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(probe)],
                         cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
