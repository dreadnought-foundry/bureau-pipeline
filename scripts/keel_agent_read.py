#!/usr/bin/env python3
"""Sign a build or fix agent's run in to Keel's package registry (DRE-11784).

    python3 keel_agent_read.py --duration-seconds 10800

Runs as one workflow step in `agent-task.yml` and `agent-fix.yml`, before
`Product environment setup (optional)`, and only when the calling repository
sets its variable `KEEL_AGENT_READ` to `on`. The step's `env:` hands it the
caller's two existing variables, `KEEL_CODEARTIFACT_DOMAIN_OWNER` (the
registry's account) and `KEEL_AWS_REGION`.

WHAT IT DOES, in order:

  1. Asks the runner for the run's OIDC token, for `sts.amazonaws.com`.
  2. Has the AWS command line assume `keel-read-agent-sandbox` in the
     registry's account from that token, inside one subprocess (foundry's
     DRE-11764 admits only this repository's two agent workflows at
     `refs/tags/stable`, for a repository its `agent-readers.json` lists).
  3. Asks the registry for a token for the domain `keel`, owned by that
     account, for the lifetime the workflow file names.
  4. Masks the token and the address (`::add-mask::<value>`, which the runner
     swallows), then appends ONE line to `$GITHUB_ENV`:

         KEEL_INDEX_URL=https://aws:<token>@keel-<account>.d.codeartifact.<region>.amazonaws.com/pypi/keel-python/simple/

     — the address product CI exports (DRE-8157), character for character.
     Every later step in the job, the agent's shell included, inherits it.
  5. Prints one line: signed in, or the cause it was not.

WHAT IT NEVER DOES:

  * Leave an AWS session in the job. The assume happens inside the CLI, from
    a token file, the way `upload_agent_log.oidc_put` does it: later steps
    in the same job sign in as a different role to keep the run's working
    log. The CLI's environment is `upload_agent_log.AWS_ENV_KEEP`'s
    allowlist, and its HOME is a scratch directory under `$RUNNER_TEMP`, so
    neither a leftover key on the runner nor a config file in the real home
    reaches it, and its credential cache never lands in the real home.
  * Write the token to a file. The OIDC token file and the scratch HOME live
    under `$RUNNER_TEMP` and are removed before this returns. Nothing is
    written to the checkout or the home directory.
  * Put a token on a command line. The OIDC token travels by file, and the
    registry's token comes back on the CLI's stdout.
  * Print a token or the address, outside the two mask lines. The result
    line never holds either, and never the account number either: a refusal
    is reported by the vendor's error code, not by its message, which can
    carry an ARN.
  * Stop a build. Every path exits 0. A missing setting, a job given no OIDC
    token, a machine with no AWS command line (the self-hosted machines may
    not have one), a refused role or a refused token request each leave
    `KEEL_INDEX_URL` unset and say so in one line.

The token is read-only and ends with its lifetime, which the workflow names
(`--duration-seconds`): long enough for the longest job, and inside what AWS
allows for `GetAuthorizationToken` (900 to 43,200 seconds; `0` would tie it to
the role's one-hour session, so it is refused here).

Exit 0, always.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upload_agent_log import AWS_ENV_KEEP, Gap, fetch_id_token  # noqa: E402

#: The registry's fixed names. The account and region come only from the
#: caller's variables.
DOMAIN = "keel"
REPOSITORY = "keel-python"
ROLE = "keel-read-agent-sandbox"

#: `GetAuthorizationToken --duration-seconds`: AWS accepts `0` or 900..43200.
#: `0` is refused here: it ends the token with the role's session.
MIN_LIFETIME = 900
MAX_LIFETIME = 43200

ACCOUNT_SHAPE = re.compile(r"^\d{12}$")
REGION_SHAPE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d{1,2}$")
#: A CodeArtifact token is printable ASCII with no `@`: the log step cuts the
#: bare token out of the address at the first `@`, and a newline would let the
#: answer write a second line into `$GITHUB_ENV`.
TOKEN_SHAPE = re.compile(r"^[!-?A-~]+$")

#: The vendor's error code, e.g. `(AccessDenied)`, and the operation it named.
ERROR_CODE = re.compile(r"\(([A-Za-z]+)\) when calling the ([A-Za-z]+) operation")

PREFIX = "keel registry:"


class NotSignedIn(Exception):
    """The run goes on without `KEEL_INDEX_URL`; the message is the cause."""


def role_arn(account: str, role: str = ROLE) -> str:
    return f"arn:aws:iam::{account}:role/{role}"


def index_url(token: str, account: str, region: str) -> str:
    """The one address the sign-in exports, as product CI writes it."""
    return (f"https://aws:{token}@{DOMAIN}-{account}.d.codeartifact.{region}"
            f".amazonaws.com/pypi/{REPOSITORY}/simple/")


def settings(environ) -> tuple[str, str]:
    account = (environ.get("KEEL_CODEARTIFACT_DOMAIN_OWNER") or "").strip()
    region = (environ.get("KEEL_AWS_REGION") or "").strip()
    if not account:
        raise NotSignedIn("the setting KEEL_CODEARTIFACT_DOMAIN_OWNER is missing "
                          "(the repository variable naming the registry's account)")
    if not ACCOUNT_SHAPE.fullmatch(account):
        raise NotSignedIn("the setting KEEL_CODEARTIFACT_DOMAIN_OWNER is not a "
                          "12-digit account number")
    if not region:
        raise NotSignedIn("the setting KEEL_AWS_REGION is missing "
                          "(the repository variable naming the registry's region)")
    if not REGION_SHAPE.fullmatch(region):
        raise NotSignedIn("the setting KEEL_AWS_REGION is not a region name")
    return account, region


def lifetime(raw) -> int:
    if raw is None:
        raise NotSignedIn("no token lifetime was given (--duration-seconds)")
    try:
        seconds = int(raw)
    except ValueError:
        raise NotSignedIn("the token lifetime is not a number of seconds") from None
    if not MIN_LIFETIME <= seconds <= MAX_LIFETIME:
        raise NotSignedIn(f"the token lifetime must be {MIN_LIFETIME} to "
                          f"{MAX_LIFETIME} seconds, and {seconds} is not")
    return seconds


def refusal(stderr: str, role: str = ROLE) -> str:
    """The cause of a failed CLI call, by error code and operation only."""
    found = ERROR_CODE.search(stderr or "")
    if found and found.group(2) == "AssumeRoleWithWebIdentity":
        admits = ("; the registry admits only repositories foundry's "
                  "agent-readers.json lists" if role == ROLE else "")
        return f"the role {role} refused this run ({found.group(1)}){admits}"
    if found:
        return (f"the registry refused the token request ({found.group(1)} "
                f"on {found.group(2)})")
    return "the AWS command line refused the token request (no error code given)"


def get_token(*, aws: str, account: str, region: str, seconds: int,
              token_url: str, token_request: str, runner_temp: Path,
              role: str = ROLE, session: str = "keel-agent-read") -> str:
    """The registry's token, from one CLI call that assumes the role itself.

    The OIDC token goes in a 0600 file under `runner_temp` and the CLI gets a
    scratch HOME beside it; both are gone when this returns, whatever
    happened.
    """
    stem = f"{session}-{os.getpid()}"
    token_file = runner_temp / f"{stem}-oidc.jwt"
    scratch_home = runner_temp / f"{stem}-home"
    try:
        try:
            jwt = fetch_id_token(token_url, token_request)
        except Gap as gap:
            raise NotSignedIn(f"the runner gave no OIDC token: {gap}") from None
        runner_temp.mkdir(parents=True, exist_ok=True)
        token_file.unlink(missing_ok=True)
        with os.fdopen(os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                               0o600), "w") as handle:
            handle.write(jwt)
        scratch_home.mkdir(parents=True, exist_ok=True)
        env = {name: os.environ[name] for name in AWS_ENV_KEEP if name in os.environ}
        env.update({
            "HOME": str(scratch_home),
            "AWS_CONFIG_FILE": os.devnull,
            "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
            "AWS_ROLE_ARN": role_arn(account, role),
            "AWS_WEB_IDENTITY_TOKEN_FILE": str(token_file),
            "AWS_ROLE_SESSION_NAME": f"{session}-{os.environ.get('GITHUB_RUN_ID', 'run')}"[:64],
            "AWS_REGION": region,
            "AWS_DEFAULT_REGION": region,
            "AWS_PAGER": "",
        })
        try:
            result = subprocess.run(
                [aws, "codeartifact", "get-authorization-token",
                 "--domain", DOMAIN,
                 "--domain-owner", account,
                 "--region", region,
                 "--duration-seconds", str(seconds),
                 "--query", "authorizationToken",
                 "--output", "text"],
                capture_output=True, text=True, env=env, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as failed:
            raise NotSignedIn(f"the AWS command line could not be run "
                              f"({type(failed).__name__})") from None
        if result.returncode != 0:
            raise NotSignedIn(refusal(result.stderr, role))
        token = result.stdout.strip()
        if not token:
            raise NotSignedIn("the registry answered with no token")
        if not TOKEN_SHAPE.fullmatch(token):
            raise NotSignedIn("the registry's answer is not a token this step "
                              "can write safely (a space, a newline or an `@`)")
        return token
    finally:
        try:
            token_file.unlink()
        except OSError:
            pass
        shutil.rmtree(scratch_home, ignore_errors=True)


def masked_address(environ, *, account: str, region: str, seconds: int,
                   role: str = ROLE, session: str = "keel-agent-read") -> tuple[str, str]:
    """The registry's token and the address that carries it, signed in as
    `role` and both masked before this returns. Shared with the mirror check's
    install (`mirror_keel_install.py`, DRE-12703), which passes its own role
    and writes neither anywhere."""
    token_url = environ.get("ACTIONS_ID_TOKEN_REQUEST_URL") or ""
    token_request = environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN") or ""
    if not token_url or not token_request:
        raise NotSignedIn("this job was given no OIDC token; the calling stub "
                          "must grant `id-token: write`")
    aws = shutil.which("aws", path=environ.get("PATH"))
    if not aws:
        raise NotSignedIn("this machine has no AWS command line")
    token = get_token(aws=aws, account=account, region=region, seconds=seconds,
                      token_url=token_url, token_request=token_request,
                      runner_temp=Path(environ.get("RUNNER_TEMP") or "/tmp"),
                      role=role, session=session)
    address = index_url(token, account, region)
    # Masked BEFORE anything is written: the runner swallows these two lines,
    # and from here on it replaces either value wherever it appears in the log.
    print(f"::add-mask::{token}", flush=True)
    print(f"::add-mask::{address}", flush=True)
    return token, address


def sign_in(args, environ=None) -> str:
    """The result line. Writes `KEEL_INDEX_URL` only on success."""
    environ = os.environ if environ is None else environ
    seconds = lifetime(args.duration_seconds)
    account, region = settings(environ)
    github_env = environ.get("GITHUB_ENV") or ""
    if not github_env:
        raise NotSignedIn("the job has no GITHUB_ENV file to write to")
    _token, address = masked_address(environ, account=account, region=region,
                                     seconds=seconds)
    with open(github_env, "a", encoding="utf-8") as handle:
        handle.write(f"KEEL_INDEX_URL={address}\n")
    return (f"{PREFIX} signed in — KEEL_INDEX_URL is set for the rest of this "
            f"job (read-only, {seconds} seconds)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sign this run in to Keel's package registry and export "
                    "KEEL_INDEX_URL to $GITHUB_ENV. Exits 0 on every path.")
    # Not `required=True`: argparse would exit 2, and this script exits 0.
    parser.add_argument("--duration-seconds", default=None,
                        help=f"The token's lifetime, {MIN_LIFETIME} to "
                             f"{MAX_LIFETIME} seconds.")
    return parser


def main(argv=None) -> int:
    try:
        args, _unknown = build_parser().parse_known_args(argv)
        line = sign_in(args)
    except NotSignedIn as cause:
        line = f"{PREFIX} not signed in — {cause}; the run goes on without KEEL_INDEX_URL"
    except Exception as crashed:  # noqa: BLE001 — a sign-in never stops a build
        line = (f"{PREFIX} not signed in — the sign-in failed "
                f"({type(crashed).__name__}); the run goes on without KEEL_INDEX_URL")
    print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
