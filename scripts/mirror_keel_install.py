#!/usr/bin/env python3
"""Install agent-bureau's Keel packages for the mirror check (DRE-12703).

    python3 scripts/mirror_keel_install.py --agent-bureau agent-bureau

One step of `promote-channel.yml`, after `Install agent-bureau's
dependencies`. Keel's packages live on a private registry and never on the
public index, where anyone could publish the same name, and the install before
this one saves its whole environment to a cache a fork's pull request can
restore. So `mirror_check.py discover` hands that install a copy of
agent-bureau's requirements without the `keel-*` lines, and this installs them
into the finished environment, which nothing saves afterwards.

WHAT IT DOES:

  1. Reads the `keel-*` lines of agent-bureau's requirement files.
  2. Reads the registry's account and region by running agent-bureau's own
     `scripts/keel_registry_settings.py` (DRE-12693). This repository is
     public, so neither is written down here. The account is masked at once.
  3. Signs in with the run's own GitHub identity as
     `keel-read-dreadnought-foundry-ci`, through `keel_agent_read.py`'s token
     code, for 15 minutes. The token and the address are masked at once.
  4. Downloads the exact pinned wheels from the registry ALONE, without their
     dependencies.
  5. Stops if a wheel needs a `keel-*` package no requirement file pins.
  6. Installs those wheels by file path, anything else they need coming from
     the public index. pip looks a package given by path up on no index.

With no `keel-*` line it REHEARSES: it signs in and downloads
`keel-connections` to a temporary folder, installs nothing, and exits 0
whatever happens, so the sign-in is seen working before anything depends on
it and cannot hold a promotion meanwhile.

It prints one line, apart from the runner's mask lines:

    mirror keel: installed <name>==<version>[, …]
    mirror keel: not installed — <cause>                    (exit 1)
    mirror keel: rehearsal ok — keel-connections==<version> downloaded, nothing installed
    mirror keel: rehearsal failed — <cause>                 (exit 0)

The token stays in this process and the one download it starts: never on a
command line, never in `$GITHUB_ENV`. pip's own output names the registry's
address, so it is read and never passed on.
"""

from __future__ import annotations

import argparse
import email
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import keel_agent_read  # noqa: E402
import mirror_check  # noqa: E402

ROLE = "keel-read-dreadnought-foundry-ci"
TOKEN_SECONDS = 900
SETTINGS_SCRIPT = "scripts/keel_registry_settings.py"
SETTINGS = re.compile(r"KEEL_CODEARTIFACT_DOMAIN_OWNER=(\S+)\nKEEL_AWS_REGION=(\S+)\n?")
REHEARSED = "keel-connections"

#: The whole step's allowance. The workflow's own limit sits outside it: a step
#: the runner kills concludes `failure`, and a rehearsal must never do that.
BUDGET_SECONDS = 270

PREFIX = "mirror keel:"


class NotInstalled(Exception):
    """The message is the cause, and holds no secret."""


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned(root: Path) -> list[str]:
    """agent-bureau's `keel-*` requirement lines, each once."""
    files = mirror_check.requirement_files(root, mirror_check.discover(root))
    return sorted({line for f in files for line in mirror_check.keel_lines(root / f)})


def exact_pins(lines: list[str]) -> dict:
    """`{name: Requirement}` for the lines this Python applies. Every one must
    name one exact version."""
    # Here and not at the top: `packaging` comes with pytest, in the
    # environment the install before this built. A rehearsal needs neither.
    from packaging.requirements import InvalidRequirement, Requirement

    pins = {}
    for line in lines:
        try:
            req = Requirement(re.split(r"\s--", line)[0])
        except InvalidRequirement:
            raise NotInstalled(f"{line} is not a requirement pip can read") from None
        if req.marker and not req.marker.evaluate():
            continue
        name = canonical(req.name)
        if not re.fullmatch(r"={2,3}[^*,]+", str(req.specifier)):
            raise NotInstalled(f"{name} is not pinned to one exact version")
        if name in pins and pins[name].specifier != req.specifier:
            raise NotInstalled(f"{name} is pinned to two versions")
        if name in pins:
            req.extras |= pins[name].extras
        pins[name] = req
    return pins


def subprocess_env(**extra) -> dict:
    """The environment without anything that could name another index or ask
    GitHub for this job's identity."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PIP_", mirror_check.IDENTITY_ENV_PREFIX))}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INPUT="1", PIP_NO_CACHE_DIR="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", **extra)
    return env


class Install:
    def __init__(self, root: Path, python: str):
        self.root, self.python = root, python
        self.deadline = time.monotonic() + BUDGET_SECONDS
        self.secrets: list[str] = []

    def run(self, command: list[str], what: str, limit: float = BUDGET_SECONDS,
            **env) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                command, capture_output=True, text=True, env=subprocess_env(**env),
                timeout=max(1.0, min(limit, self.deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            raise NotInstalled(f"{what} ran past its time limit") from None
        except OSError as exc:
            raise NotInstalled(f"{what} could not start ({type(exc).__name__})") from None

    def pip(self, what: str, *args: str, **env) -> None:
        done = self.run([self.python, "-m", "pip", *args], what, **env)
        if done.returncode == 0:
            return
        missing = re.search(r"No matching distribution found for (\S+)", done.stderr)
        if missing:
            cause = f"no {missing.group(1)} that this Python can install"
        else:
            errors = [l for l in done.stderr.splitlines() if l.startswith("ERROR:")]
            cause = " ".join(errors[-1].split())[7:300] if errors else (
                f"pip exited {done.returncode}")
        for secret in self.secrets:
            cause = cause.replace(secret, "***")
        raise NotInstalled(f"{what} failed: {cause}")

    def settings(self) -> tuple[str, str]:
        if not self.root.is_dir():
            raise NotInstalled("there is no agent-bureau checkout")
        script = self.root / SETTINGS_SCRIPT
        if not script.is_file():
            raise NotInstalled(f"agent-bureau has no {SETTINGS_SCRIPT} yet")
        # Kept short: the sign-in after it has limits of its own, 150 seconds.
        done = self.run([sys.executable, str(script)], SETTINGS_SCRIPT, limit=30)
        if done.returncode != 0:
            raise NotInstalled(f"agent-bureau's {SETTINGS_SCRIPT} exited {done.returncode}")
        found = SETTINGS.fullmatch(done.stdout)
        if not (found and keel_agent_read.ACCOUNT_SHAPE.fullmatch(found.group(1))
                and keel_agent_read.REGION_SHAPE.fullmatch(found.group(2))):
            raise NotInstalled(f"agent-bureau's {SETTINGS_SCRIPT} did not print the "
                               f"registry's account and region")
        return found.group(1), found.group(2)

    def sign_in(self) -> str:
        """The registry's address, token included."""
        account, region = self.settings()
        print(f"::add-mask::{account}", flush=True)
        try:
            token, address = keel_agent_read.masked_address(
                os.environ, account=account, region=region,
                seconds=TOKEN_SECONDS, role=ROLE, session="keel-mirror-check")
        except keel_agent_read.NotSignedIn as cause:
            raise NotInstalled(str(cause)) from None
        self.secrets = [address, token, account]
        return address

    def download(self, address: str, lines: list[str], folder: Path) -> dict:
        """Exactly `lines` from the registry alone, as `{name: (wheel, metadata)}`."""
        wanted = folder / "keel.txt"
        wanted.write_text("\n".join(lines) + "\n")
        self.pip("the download from Keel's registry", "download", "--no-deps",
                 "--only-binary", ":all:", "--dest", str(folder), "-r", str(wanted),
                 PIP_INDEX_URL=address)
        wheels = {}
        for path in sorted(folder.glob("*.whl")):
            with zipfile.ZipFile(path) as archive:
                inside = next(n for n in archive.namelist()
                              if re.fullmatch(r"[^/]+\.dist-info/METADATA", n))
                metadata = email.message_from_bytes(archive.read(inside))
            wheels[canonical(metadata["Name"])] = (path, metadata)
        return wheels

    def rehearse(self, folder: Path) -> str:
        wheels = self.download(self.sign_in(), [REHEARSED], folder)
        version = wheels[REHEARSED][1]["Version"]
        return (f"{PREFIX} rehearsal ok — {REHEARSED}=={version} downloaded, "
                f"nothing installed")

    def install(self, lines: list[str], pins: dict, folder: Path) -> str:
        wheels = self.download(self.sign_in(), lines, folder)
        refuse_unpinned(pins, wheels)
        targets = []
        for name in sorted(pins):
            extras = f"[{','.join(sorted(pins[name].extras))}]" if pins[name].extras else ""
            targets.append(f"{name}{extras} @ {wheels[name][0].as_uri()}")
        self.pip("the install", "install", *targets)
        return f"{PREFIX} installed " + ", ".join(
            f"{name}=={wheels[name][1]['Version']}" for name in sorted(pins))


def refuse_unpinned(pins: dict, wheels: dict) -> None:
    """Every `keel-*` package the wheels need must be pinned, or pip would ask
    the public index for it. Follows the extras asked for, from wheel to wheel."""
    from packaging.requirements import Requirement

    todo = [(name, extra) for name, req in pins.items() for extra in ("", *req.extras)]
    seen = set()
    while todo:
        name, extra = todo.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        for line in wheels[name][1].get_all("Requires-Dist") or []:
            req = Requirement(line)
            needs = canonical(req.name)
            if not needs.startswith("keel-"):
                continue
            if req.marker and not req.marker.evaluate({"extra": extra}):
                continue
            if needs not in pins:
                raise NotInstalled(f"{name} needs {needs}, and no agent-bureau "
                                   f"requirement file pins it")
            todo += [(needs, e) for e in ("", *req.extras)]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agent-bureau", required=True)
    parser.add_argument("--python", default=sys.executable,
                        help="the interpreter whose environment is installed into")
    args = parser.parse_args(argv)
    # Until the requirements are read, a failure is not a rehearsal's.
    pins, failed, code = {}, "not installed", 1
    try:
        step = Install(Path(args.agent_bureau).resolve(), args.python)
        lines = pinned(step.root)
        if lines:
            pins = exact_pins(lines)
        if not pins:
            failed, code = "rehearsal failed", 0
        with tempfile.TemporaryDirectory(
                prefix="mirror-keel-", dir=os.environ.get("RUNNER_TEMP") or None) as tmp:
            line = step.install(lines, pins, Path(tmp)) if pins else step.rehearse(Path(tmp))
        code = 0
    except NotInstalled as cause:
        line = f"{PREFIX} {failed} — {cause}"
    except Exception as crashed:  # noqa: BLE001 — its message could hold the address
        line = f"{PREFIX} {failed} — the step crashed ({type(crashed).__name__})"
    print(line, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
