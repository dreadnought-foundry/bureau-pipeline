#!/usr/bin/env python3
"""Keep one agent run's working log: scrub it, then put it in our own store.

DRE-4269, epic DRE-4267 (stdlib only, like the scrub it calls). Every agent run
writes a transcript; the runs worth keeping are the ones that DIED — the turn
cap, a 429, a timeout — so the step that calls this runs `always()`.

    python3 upload_agent_log.py --secrets-env-prefix SCRUB_ --log-file "$EXEC_FILE"

THE SECRETS ARRIVE BY NAME, one environment variable each (DRE-4391). The
calling step writes `SCRUB_<NAME>: ${{ secrets.<NAME> }}` for every secret its
workflow file references, and this script strips the prefix, builds the
`{"NAME": "value"}` object and hands it to the scrub on stdin exactly as a
caller piping JSON would. It is never `toJSON(secrets)`: GitHub masks a value
in the step's printed `env:` group but not the keys of a JSON value, so that
one line printed the name of every secret the repo holds into public logs.
Named one by one, the group prints only names the workflow file already shows.
NO VARIABLE CARRYING THE PREFIX IS A LOUD GAP, never "this job held no
secrets": in a workflow that references secrets it means the step is miswired.
Without `--secrets-env-prefix` the JSON is read from stdin, as before.

THE ONE RULE ABOVE ALL OTHERS: this never fails the agent's own run. Every
path returns 0. A log-keeping step that turns a healthy build red is a step
somebody deletes, and then the epic has nothing. What it does instead is record
a GAP — one line saying which log was not kept and why — so "we have no log for
that run" is a fact we can read rather than a silence.

WHAT HAPPENS, in order, cheapest refusal first:

  1. the log file exists (a bounced card, a skipped job, or an agent step that
     never started has none — that is an ordinary quiet line, not a warning);
  2. `$GITHUB_REPOSITORY` is a repo the platform serves — `config/repo-map.json`,
     the same routing snapshot `validate_card.VALID_SLUGS` derives from — because
     the slug is both the upload role's name and the key prefix it may write;
  3. the runner will mint an OIDC token. NO TOKEN IS AN ORDINARY GAP: the
     grant is the CALLING STUB's to make, and a repo whose stub has not been
     given `id-token: write` (DRE-4348..4353) reads this way;
  4. the AWS CLI is on PATH. The self-hosted Mac minis may not have it — also a
     gap, never a failure;
  5. **THE SCRUB RUNS, AND NOTHING IS UPLOADED UNLESS IT EXITS 0.** Several of
     the repos these runs happen in are public and a transcript is a record of
     everything a tool printed; `scrub_agent_log.py` is the one piece where a
     mistake leaks a credential, and its contract is that silence is never
     success. A refusal here is a WARNING gap: it should have worked;
  6. the scrubbed file is gzipped and its size checked against
     `MAX_UPLOAD_BYTES`. The store's write-once deny (`s3:if-none-match` Null)
     has no exemption for multipart or CopyObject, so anything the client would
     split is simply refused by the bucket. `aws s3api put-object` is
     single-part by construction, and this cap is the second half of that
     promise: a bigger object is recorded as a gap, never attempted;
  7. one `put-object` with `--if-none-match '*'`, under
     `agent-logs/<slug>/<date>/<run-id>-<attempt>-<job>.json.gz`.

A KEPT RECORD (DRE-9619). agent-task.yml continues a build that ended its turn
with no exit, and the vendor action writes every session's record to one path,
so `early_stop_continue.py` moves the early-stopping session's record aside
first. `--kept-as <name>` uploads such a record under the job's key plus its
name — `<run-id>-<attempt>-<job>-<name>.json.gz` — beside the final record and
never over it (the put is write-once). `<name>` is lowercase letters, digits
and single hyphens; anything else is a gap and nothing is uploaded, because it
becomes part of an object key.

THE RUN'S EFFORT LEVEL rides that same put as S3 user metadata (DRE-4906):
`--effort high` adds `--metadata effort=high`, read back as `x-amz-meta-effort`.
The level is decided per model in `config/models.yaml` and that config changes,
so the value read later is not the value this run had — the run itself is the
only place the true value exists. No `--effort`, no key. A value that is not
one of `model_fallback.EFFORT_LEVELS` is refused and the key left absent, and
the log is still uploaded: a wrong effort is never a reason to lose the log,
and never a reason to guess.

THE LOG ITSELF IS NEVER PRINTED — not to stdout, not to stderr, not to an
Actions artifact. Only the scrub's own summary line (counts per secret NAME and
per shape, which carry no part of a value) and the key that was written.

HOW THE CREDENTIAL IS OBTAINED, and why it is not on a command line. The runner
mints the OIDC token; it is written to a 0600 file under `$RUNNER_TEMP` and the
AWS CLI is pointed at it with `AWS_WEB_IDENTITY_TOKEN_FILE`, so the CLI performs
`AssumeRoleWithWebIdentity` itself. A token passed as an argument would reach
the process table, which any process on a shared self-hosted runner can read —
the same reasoning that keeps the scrub's secrets on stdin. The CLI's whole
environment is an ALLOWLIST (`AWS_ENV_KEEP`) and its `HOME` is a scratch
directory this run creates and deletes, with both config paths at `/dev/null`,
so neither an `AWS_ENDPOINT_URL` export nor a `[default] endpoint_url` in
`~/.aws/config` — the two spellings of the same redirect, and each one sends
the JWT and the transcript to whatever host it names — survives into it.
`tests/test_agent_log_upload.py` pins every one of those claims against the
real process, because a claim in a docstring that no test reads is a claim that
stops being true quietly. That path is two functions, `oidc_credential` and
`oidc_put`, exposed for import: `github_calls_reading.py` (DRE-6914) puts its
reading through them rather than through a copy.

WHAT IS STILL TRUE AND NOT CLOSED HERE: the agent's own shell runs in the same
job, which holds `id-token: write`, and the upload role's trust carries no
per-job claim to condition on — so a model could mint the token itself and
write this run's key first. The genuine upload then gets a 412, which is why
`put_object` treats EVERY refusal as loud. Closing it properly needs either a
per-job OIDC claim or a separate upload job, and the transcript only exists on
the model job's runner. Recorded on DRE-4269 and on the epic DRE-4267.

WHAT THE SIZE CAP ACTUALLY BINDS. `MAX_UPLOAD_BYTES` is checked on the gzipped
object, but the scrub refuses any input over its own 64 MiB cap first and gzip
only shrinks — so in production the binding limit is **64 MiB of RAW
transcript**, and the gzipped cap is the belt behind it. 64 MiB is above the
worst case the scrub's own docstring records ("a transcript is a few MB; a
turn-capped one with large tool outputs is tens"), and raising it raises the
runner's peak memory, because the scrub reads the whole file and passes over it
once per secret form. Deliberate, not incidental.

Exit 0, always.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

#: The routing snapshot every other reader uses (`validate_card.VALID_SLUGS` is
#: derived from it). The slug is the upload role's name AND its key prefix.
REPO_MAP_PATH = HERE.parent / "config" / "repo-map.json"

#: The scrub, beside this script. No upload without a successful run of it.
SCRUB = HERE / "scrub_agent_log.py"

#: Everything the store holds lives under this prefix (AGENT_LOG_PREFIX in
#: agent-bureau's infra/lib/agent-log-stack.ts).
KEY_PREFIX = "agent-logs/"

#: What `--kept-as` may say: it lands inside the object key (DRE-9619).
KEPT_AS = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: The agent-log bucket and the account its upload roles live in (DRE-4245,
#: AgentLogStack). Read from the deployed stack's outputs, overridable by env
#: for a test or a second account.
BUCKET = "agentlogstack-agentlogbucketffd20d5f-3yaboku3ceyv"
ACCOUNT = "442004016891"
REGION = "us-west-2"

#: STS, and only STS. The roles pin `:aud` to this, so a token minted for some
#: other service cannot be replayed.
AUDIENCE = "sts.amazonaws.com"

#: The size cap on the GZIPPED object, stated because the bucket's write-once
#: deny refuses anything but a single-part PutObject. 64 MiB is also the scrub's
#: own per-file input cap (`scrub_agent_log.DEFAULT_MAX_BYTES`), so one number
#: bounds both ends, and it is far below S3's 5 GiB single-PUT limit.
MAX_UPLOAD_BYTES = 64 * 1024 * 1024

#: The CLI's environment is built as an ALLOWLIST, not by subtracting known-bad
#: names from `os.environ` (DRE-4269 review round 1). Subtraction was short: it
#: removed the key/profile variables and left `AWS_ENDPOINT_URL`, which is a
#: GLOBAL service-endpoint override — one leftover export on a shared
#: self-hosted mini redirected both the `AssumeRoleWithWebIdentity` that carries
#: the run's OIDC JWT and the `PutObject` that carries the transcript, and the
#: step still printed `agent log kept:`. An allowlist excludes the next
#: `AWS_*`-shaped knob the vendor adds by construction; a denylist has to be
#: remembered. Everything the role needs, this script sets itself below.
#: `HOME` is NOT on it (DRE-4269 review round 2). Round 1 closed the
#: environment form of the endpoint redirect and left the FILE form wide open:
#: the CLI reads `$HOME/.aws/config`, and AWS CLI v2 honours `endpoint_url`
#: there as the same global override. Reproduced end to end with the real CLI —
#: a `[default] endpoint_url` left behind by an earlier job received the
#: `AssumeRoleWithWebIdentity` carrying the run's JWT *and* the gzipped
#: transcript, while the step printed `agent log kept:` and exited 0. So
#: `put_object` hands the CLI a scratch `HOME` under `$RUNNER_TEMP`, removed
#: afterwards, and points both config paths at `/dev/null`. The scratch home
#: also keeps the CLI's assumed-role credential cache
#: (`$HOME/.aws/cli/cache/*.json`) off a shared mini's real home, where every
#: job is the same unix user.
AWS_ENV_KEEP = (
    "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP",
    # Transport, not credentials — a runner behind a proxy cannot reach S3
    # without them, and none is `AWS_*`-shaped, so keeping them does not weaken
    # the rule above.
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "no_proxy",
)

#: The first AWS CLI v2 release whose `s3api put-object` accepts
#: `--if-none-match` (changelog 2.17.34: "Add support for conditional writes for
#: PutObject and CompleteMultipartUpload APIs"). That flag IS the write-once
#: guarantee this design rests on, so an older CLI must fail LEGIBLY — see
#: `put_object`, which names this version rather than passing the vendor's
#: "Unknown options" through.
MIN_AWS_CLI = "2.17.34"


def role_arn(slug: str, account: str = ACCOUNT) -> str:
    """The repo's own write-only upload role (DRE-4245)."""
    return f"arn:aws:iam::{account}:role/bureau-agent-log-upload-{slug}"


def object_key(slug: str, day: str, run_id: str, attempt: str, job: str,
               kept_as: str = "") -> str:
    """`agent-logs/<slug>/<date>/<run-id>-<attempt>-<job>.json.gz`.

    One object per job per run attempt — which is what makes `If-None-Match`
    write-once a property rather than a nuisance: a re-run increments
    `GITHUB_RUN_ATTEMPT`, so it writes a new key rather than colliding. A kept
    record (DRE-9619) appends `-<kept_as>` to the job, so it sits beside that
    object rather than on it.
    """
    name = f"{job}-{kept_as}" if kept_as else job
    return f"{KEY_PREFIX}{slug}/{day}/{run_id}-{attempt}-{name}.json.gz"


def repo_slug(repository: str, repo_map_path: Path = REPO_MAP_PATH):
    """The map's slug for `owner/name`, or None. Case-insensitive: GitHub's
    `$GITHUB_REPOSITORY` carries the owner's display case (`EveryBite/atlas`)."""
    try:
        repo_map = json.loads(Path(repo_map_path).read_text())
    except Exception:
        return None
    if not isinstance(repo_map, dict):
        return None
    wanted = repository.strip().lower()
    for slug, full in repo_map.items():
        if isinstance(full, str) and full.lower() == wanted:
            return slug
    return None


class Gap(Exception):
    """This run's log was not kept, and the message says why.

    `loud` separates the two kinds. An environment that cannot upload — no
    token, no CLI, no log because the job bounced — is expected and reported
    quietly; a scrub refusal, an oversize log or a refused put SHOULD have
    worked and gets a `::warning::`.
    """

    def __init__(self, reason: str, loud: bool = False):
        super().__init__(reason)
        self.loud = loud


def fetch_id_token(url: str, request_token: str) -> str:
    """The runner's OIDC token for the STS audience.

    The error BODY is read, never just the status (DRE-3221's rule, pinned by
    tests/test_linear_error_body.py): a bare `403` from this endpoint is
    unattributable, and the body is where the runner says which permission is
    missing. The body is GitHub's own message and carries no credential — the
    request token travels in the Authorization header, never in the URL.
    """
    joined = "&" if "?" in url else "?"
    request = urllib.request.Request(
        f"{url}{joined}audience={AUDIENCE}",
        headers={"Authorization": f"Bearer {request_token}",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as refused:
        body = refused.read().decode("utf-8", "replace").strip()[:200]
        raise Gap(f"the runner's OIDC endpoint answered {refused.code}: "
                  f"{body or 'no body'}", loud=True) from refused
    value = payload.get("value")
    if not isinstance(value, str) or not value:
        raise Gap("the runner's OIDC endpoint returned no token value", loud=True)
    return value


def run_scrub(log: Path, out_dir: Path, secrets: str, scrub: Path) -> Path:
    """The scrubbed copy of `log`, or a Gap. Nothing is uploaded without this."""
    if not Path(scrub).is_file():
        raise Gap(f"no scrub at {scrub} — this ref predates DRE-4268", loud=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [sys.executable, str(scrub), "--out-dir", str(out_dir), str(log)],
        input=secrets, capture_output=True, text=True)
    if result.returncode != 0:
        # The scrub's refusals name a file and a reason and never quote
        # content, so this is safe to repeat — and it is the only way anyone
        # learns why a log was dropped.
        raise Gap(
            "the scrub refused, so nothing was uploaded: "
            f"{result.stderr.strip() or f'exit {result.returncode}'}", loud=True)
    if result.stdout.strip():
        print(f"scrub: {result.stdout.strip()}")
    scrubbed = out_dir / Path(log).name
    if not scrubbed.is_file():
        raise Gap("the scrub exited 0 but wrote no file", loud=True)
    return scrubbed


def effort_metadata(value):
    """The `effort` metadata value for `--effort value`, or None for no key.

    Accepted exactly as given when it is one of the levels the CLI's own
    `--effort` is checked against — imported, never restated, so the two
    cannot drift. Anything else is refused and said so on one line; it never
    stops the upload.
    """
    if value is None:
        return None
    try:
        from model_fallback import EFFORT_LEVELS
    except Exception as unreadable:  # noqa: BLE001 — absent beats guessed
        print(f"effort not recorded: the accepted levels could not be read "
              f"({type(unreadable).__name__})")
        return None
    if value in EFFORT_LEVELS:
        return value
    # repr, and capped: the value came off a command line, and a newline in it
    # must not become a line of its own in the Actions log.
    print(f"effort not recorded: {value[:40]!r} is not one of "
          f"{list(EFFORT_LEVELS)}")
    return None


def put_object(aws: str, body: Path, bucket: str, key: str, role: str,
               token_file: Path, region: str, session: str,
               scratch_home: Path, effort=None,
               content_type: str = "application/gzip") -> None:
    """ONE single-part put, write-once. The CLI does the web-identity assume
    itself from the token file, so no credential is ever an argument.

    `scratch_home` is an empty directory this run owns. It is the CLI's whole
    `HOME`, and both config paths are `/dev/null`, so neither a `[default]
    endpoint_url` nor a profile left on a shared runner can redirect the assume
    or the put (see `AWS_ENV_KEEP`).

    `effort`, already checked by `effort_metadata`, is one more argument on
    this same call — never a second write, which the write-once rule would
    refuse anyway. `content_type` is the gzipped log's unless a caller of
    `oidc_put` says otherwise (DRE-6914's JSON reading).
    """
    scratch_home.mkdir(parents=True, exist_ok=True)
    env = {name: os.environ[name] for name in AWS_ENV_KEEP if name in os.environ}
    env.update({
        "HOME": str(scratch_home),
        # Belt and braces beside the scratch HOME: these are the two paths the
        # CLI would otherwise resolve under it, and /dev/null reads as empty.
        "AWS_CONFIG_FILE": os.devnull,
        "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
        "AWS_ROLE_ARN": role,
        "AWS_WEB_IDENTITY_TOKEN_FILE": str(token_file),
        "AWS_ROLE_SESSION_NAME": session[:64],
        "AWS_REGION": region,
        "AWS_DEFAULT_REGION": region,
    })
    result = subprocess.run(
        [aws, "s3api", "put-object",
         "--bucket", bucket,
         "--key", key,
         "--body", str(body),
         "--if-none-match", "*",
         "--content-type", content_type,
         *(["--metadata", f"effort={effort}"] if effort else []),
         "--output", "json"],
        capture_output=True, text=True, env=env)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        # A CLI too old for `--if-none-match` reports it as an unknown option,
        # which reads like a typo in this script rather than what it is. Name
        # the remedy, or the operator debugs the wrong thing (DRE-3416's
        # lesson, one vendor over).
        if "nknown option" in (result.stderr or ""):
            raise Gap(
                f"this runner's AWS CLI does not accept `--if-none-match`, "
                f"which IS the write-once guarantee this upload rests on. "
                f"Install AWS CLI v{MIN_AWS_CLI} or newer and re-run "
                f"(`aws --version`); nothing was uploaded.", loud=True)
        # EVERY refused put is loud, including `PreconditionFailed` (DRE-4269
        # review round 2). A 412 was quiet here on the reasoning that it is the
        # write-once rule catching a replay — but the key carries the run id,
        # the ATTEMPT and the job, so a re-run writes a new key and a replay
        # cannot collide. Within one attempt exactly one writer produces this
        # key legitimately, so a 412 means SOMETHING ELSE WROTE IT: the one
        # case worth an alarm was the one case that had none.
        raise Gap(
            f"the store refused the put of {key}: "
            f"{detail[-1] if detail else f'exit {result.returncode}'}",
            loud=True)


def oidc_credential(environ=None) -> tuple[str, str, str]:
    """`(token_url, request_token, aws)` for `oidc_put`, or a Gap naming which
    is missing — the OIDC grant first, then the CLI, the order `upload` checks
    them in. Both are ordinary gaps: the grant is the calling stub's to make,
    and the self-hosted minis may have no CLI."""
    environ = os.environ if environ is None else environ
    token_url = environ.get("ACTIONS_ID_TOKEN_REQUEST_URL", "")
    token_request = environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "")
    if not token_url or not token_request:
        raise Gap("this job was given no OIDC token, so it cannot assume the "
                  "upload role. The CALLING STUB grants `id-token: write` "
                  "(DRE-4348); a stub that does not grant it reads this way")
    aws = shutil.which("aws")
    if not aws:
        raise Gap("no AWS CLI on this runner (the self-hosted minis may not "
                  "have one) — install it to keep this repo's agent logs")
    return token_url, token_request, aws


def oidc_put(*, body: Path, key: str, slug: str, session: str,
             runner_temp: Path, token_url: str, token_request: str, aws: str,
             content_type: str = "application/gzip", effort=None,
             stem: str = "agent-log") -> None:
    """ONE write-once put of `body` at `key`, on the repo's own upload role,
    over the run's OIDC login — the whole credential path, exposed for import
    (DRE-6914) so a second uploader reuses it rather than copying it.

    The token file is `<stem>-oidc.jwt` and the scratch HOME `<stem>-home`,
    both under `runner_temp`, and both are gone when this returns, whatever
    happened. Every refusal raises Gap; nothing is printed on success, so each
    caller says what it kept in its own words.
    """
    token_file = runner_temp / f"{stem}-oidc.jwt"
    scratch_home = runner_temp / f"{stem}-home"
    try:
        # Created 0600 by the open itself, never written and then chmod'ed: on
        # a shared self-hosted runner the gap between the two is long enough to
        # read, and an existing file would keep its own mode through a truncate.
        token = fetch_id_token(token_url, token_request)
        token_file.unlink(missing_ok=True)
        with os.fdopen(os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                               0o600), "w") as handle:
            handle.write(token)
        put_object(
            aws=aws, body=body, bucket=os.environ.get("BUREAU_AGENT_LOG_BUCKET") or BUCKET,
            key=key,
            role=role_arn(slug, os.environ.get("BUREAU_AGENT_LOG_ACCOUNT") or ACCOUNT),
            token_file=token_file,
            region=os.environ.get("BUREAU_AGENT_LOG_REGION") or REGION,
            session=session,
            scratch_home=scratch_home,
            effort=effort,
            content_type=content_type)
    finally:
        try:
            token_file.unlink()
        except OSError:
            pass
        # The scratch HOME holds the CLI's assumed-role credential cache. On a
        # shared mini every job is the same unix user, so it goes with the
        # token rather than waiting for the runner to be wiped.
        shutil.rmtree(scratch_home, ignore_errors=True)


def _summary(line: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrub one agent working log and put it in the agent-log "
                    "store. Secret values come from the --secrets-env-prefix "
                    "variables or, without it, from stdin as a JSON object, "
                    "exactly as scrub_agent_log.py takes them.")
    parser.add_argument(
        "--log-file", default="",
        help="The agent's execution record. Empty or missing is a recorded gap.")
    # No `choices=`: argparse refuses a bad choice by exiting 2, and this
    # script exits 0 always. `effort_metadata` does the refusing instead.
    parser.add_argument(
        "--kept-as", default=None,
        help="Upload this log as a record kept beside the job's own (DRE-9619): "
             "its key is the job's plus `-<name>`. Lowercase letters, digits "
             "and single hyphens; anything else is a recorded gap.")
    parser.add_argument(
        "--effort", default=None,
        help="The effort level this run was given (`claude --effort`). "
             "Recorded as the object's `effort` metadata; omitted, or not one "
             "of model_fallback.EFFORT_LEVELS, means no key.")
    parser.add_argument(
        "--secrets-env-prefix", default=None,
        help="Read the secrets from every environment variable carrying this "
             "prefix (`SCRUB_` in the workflows) instead of from stdin. The "
             "prefix is stripped, so `SCRUB_LINEAR_API_KEY` is redacted as "
             "LINEAR_API_KEY. None carrying it is a recorded gap.")
    return parser


def secrets_from_env(prefix: str, environ=None) -> str:
    """The scrub's stdin, as JSON, built from every variable named `<prefix>NAME`.

    The values travel from this process's environment to the scrub's stdin and
    nowhere else — never onto a command line, which would reach the process
    table. An empty prefix would sweep in the whole environment, and an empty
    set is a miswired step; both are loud gaps, so nothing is uploaded."""
    if not prefix:
        raise Gap("--secrets-env-prefix was given an empty prefix, which would "
                  "read the whole environment as secrets", loud=True)
    environ = os.environ if environ is None else environ
    secrets = {name[len(prefix):]: value for name, value in environ.items()
               if name.startswith(prefix)}
    if not secrets:
        raise Gap(f"no environment variable carries the {prefix} prefix, so the "
                  f"scrub has no secrets to redact — the step is miswired, and "
                  f"that is not the same as a job holding none", loud=True)
    return json.dumps(secrets)


def upload(args, secrets: str) -> None:
    """Every refusal raises Gap; the caller turns that into a recorded line."""
    runner_temp = Path(os.environ.get("RUNNER_TEMP") or "/tmp")
    kept_as = getattr(args, "kept_as", None)
    if kept_as is not None and not KEPT_AS.fullmatch(kept_as):
        raise Gap(f"--kept-as {kept_as!r} is not lowercase letters, digits and "
                  f"single hyphens, and it would become part of an object key",
                  loud=True)

    log = Path(args.log_file or (runner_temp / "claude-execution-output.json"))
    if not log.is_file():
        raise Gap(f"no agent log at {log} — no model step wrote one")

    repository = os.environ.get("GITHUB_REPOSITORY", "")
    slug = repo_slug(repository)
    if not slug:
        raise Gap(f"{repository or 'this repo'} is not in config/repo-map.json, "
                  f"so it has no upload role")

    token_url, token_request, aws = oidc_credential()

    staging = runner_temp / "agent-log"
    scrubbed = run_scrub(log, staging, secrets, SCRUB)

    run_id = os.environ.get("GITHUB_RUN_ID", "0")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    job = os.environ.get("GITHUB_JOB", "job")
    key = object_key(slug, datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                     run_id, attempt, job, kept_as or "")

    body = staging / key.rsplit("/", 1)[-1]
    with open(scrubbed, "rb") as raw, gzip.open(body, "wb") as packed:
        shutil.copyfileobj(raw, packed)

    cap = int(os.environ.get("BUREAU_AGENT_LOG_MAX_BYTES") or MAX_UPLOAD_BYTES)
    size = body.stat().st_size
    if size > cap:
        raise Gap(
            f"the gzipped log is {size} bytes, over the {cap}-byte cap. The "
            f"store refuses anything but a single-part put, so a log this big "
            f"is not uploaded", loud=True)

    oidc_put(body=body, key=key, slug=slug, session=f"agent-log-{job}-{run_id}",
             runner_temp=runner_temp, token_url=token_url,
             token_request=token_request, aws=aws,
             effort=effort_metadata(args.effort))
    bucket = os.environ.get("BUREAU_AGENT_LOG_BUCKET") or BUCKET
    print(f"agent log kept: s3://{bucket}/{key} ({body.stat().st_size} bytes gzipped)")


def main(argv=None, stdin=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.secrets_env_prefix is not None:
            secrets = secrets_from_env(args.secrets_env_prefix)
        else:
            try:
                secrets = (sys.stdin if stdin is None else stdin).read()
            except Exception:  # a step that piped nothing at all
                secrets = ""
        upload(args, secrets)
    except Gap as gap:
        line = f"agent log NOT kept (gap): {gap}"
        if gap.loud:
            print(f"::warning title=Agent working log not kept::{gap}")
        print(line)
        _summary(line)
    except Exception as unexpected:  # noqa: BLE001 — see the module docstring
        # Never the run's problem. The class and message are printed; no part
        # of the log has been read into anything that reaches here.
        line = (f"agent log NOT kept (gap): the uploader itself failed "
                f"({type(unexpected).__name__}: {unexpected})")
        print(f"::warning title=Agent working log not kept::{line}")
        print(line)
        _summary(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
