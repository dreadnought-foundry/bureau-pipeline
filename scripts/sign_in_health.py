"""Does this repo's Claude sign-in still work? One probe, three answers (DRE-9341).

On 2026-11-30 the Claude token held by one account's repos expired at about
6:30 AM PT, and every build in those repos kept being dispatched into a 401
until the sign-in was reconnected at 4:50 PM. Nothing on the dispatch path
asked whether a repo's sign-in still worked before it started a build. This
module is the one question, asked the same way by both callers: the reconcile
sweep's promotion (`reconcile.promote_ready`, once per pass, only when a build
is about to be promoted) and the build guard (DRE-9415, once per build run).

`probe(env)` answers one of three words:

  * `refused` — Anthropic answered 401 or 403. The sign-in does not work, and
    a build started now dies before its first turn.
  * `healthy` — any other answer that says the token signed in: 2xx, 400,
    5xx, and 429. A subscription OAuth token answers 429 on the raw Messages
    API at any load (standards/vendor-boundaries.md, DRE-3074) — throttled,
    but signed in.
  * `unknown` — a 404 (the probe's MODEL is gone, which says nothing about the
    sign-in, and is said once on stderr so a retired model shows in the log
    rather than silently disabling the hold), any other status, a network
    error, a timeout, or no OAuth token to probe with.

`unknown` never holds anything: the probe fails open, so a flaky probe or a
repo that builds on an API key is never stopped by it.

The probe signs in with `CLAUDE_CODE_OAUTH_TOKEN` ALONE, building its own
header block. It never calls `model_fallback.auth_headers()`: that seam
prefers `ANTHROPIC_API_KEY` whenever one is set, and builds sign in with the
OAuth token, so a key in the env would make the probe test a credential no
build uses. The version and beta header values are imported from
`model_fallback`, never copied.

Every probe is one real `/v1/messages` call against the account serving the
repo, and Anthropic rate-limits the account, not the token. So the sweep
spends a probe only where it is about to spend a build — see `reconcile.py`.

stdlib only (urllib), matching `model_fallback._probe_real`.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping

from model_fallback import ANTHROPIC_VERSION, OAUTH_BETA

#: The sweep's log tag — one line per promotion pass (config/proof-reach.json).
TAG = "sign-in-hold:"

#: The smallest model in models.json's catalog, and the family the console's
#: own usage probe calls. A test holds it to the catalog, so a catalog that
#: drops it fails there before a probe ever answers 404.
PROBE_MODEL = "claude-haiku-4-5-20251001"

MESSAGES_URL = "https://api.anthropic.com/v1/messages"
TIMEOUT_SECONDS = 10

REFUSED = "refused"
HEALTHY = "healthy"
UNKNOWN = "unknown"

#: The only answers that mean the sign-in itself was refused.
REFUSED_STATUSES = frozenset({401, 403})
#: The 4xx answers that still say the token signed in: a bad request was read
#: past the sign-in, and 429 is a subscription token's answer at any load.
HEALTHY_4XX = frozenset({400, 429})
#: The probe's model is gone — nothing about the sign-in.
MODEL_GONE_STATUS = 404


def classify(status: int | None) -> str:
    """The answer an HTTP status gives. None (no answer at all) is unknown."""
    if status is None:
        return UNKNOWN
    if status in REFUSED_STATUSES:
        return REFUSED
    if status == MODEL_GONE_STATUS:
        return UNKNOWN
    if 200 <= status < 300 or status in HEALTHY_4XX or 500 <= status < 600:
        return HEALTHY
    return UNKNOWN


def _headers(token: str) -> dict[str, str]:
    return {
        "content-type": "application/json",
        "authorization": f"Bearer {token}",
        "anthropic-beta": OAUTH_BETA,
        "anthropic-version": ANTHROPIC_VERSION,
    }


def check(env: Mapping[str, str]) -> tuple[str, int | None]:
    """`probe`'s answer and the HTTP status it was read from (None when no
    answer came back, or nothing was sent). The sweep's held line names the
    status, so it asks this; `probe` is the one-word contract."""
    token = (env.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip()
    if not token:
        return UNKNOWN, None
    payload = json.dumps({
        "model": PROBE_MODEL,
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }).encode()
    req = urllib.request.Request(
        MESSAGES_URL, data=payload, headers=_headers(token), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:  # nosec B310 — fixed https URL
            status = resp.status
    except urllib.error.HTTPError as e:  # non-2xx — the common probe outcome
        status = e.code
    except Exception:  # noqa: BLE001 — network error, timeout: unknown, fail open
        return UNKNOWN, None
    if status == MODEL_GONE_STATUS:
        print(
            f"WARNING: sign-in probe model {PROBE_MODEL} answered HTTP 404 — the model is "
            "gone, not the sign-in; the answer is unknown and holds nothing "
            "until PROBE_MODEL names a catalog model",
            file=sys.stderr,
        )
    return classify(status), status


def probe(env: Mapping[str, str]) -> str:
    """`refused`, `healthy` or `unknown` for the sign-in `env` carries.
    `unknown` never holds anything."""
    return check(env)[0]


def held_line(slug: str, status: int | None) -> str:
    """The pass's one line when a refused sign-in held its builds."""
    return (f"{TAG} {slug} — Claude sign-in refused (HTTP {status}) — "
            "no build promoted this pass")


def none_line(slug: str, answer: str) -> str:
    """The pass's one line when the probe was asked and held nothing."""
    return f"{TAG} {slug} — none ({answer})"


def not_probed_line(slug: str) -> str:
    """The pass's one line when it had no build to promote, so asked nothing."""
    return f"{TAG} {slug} — none (not probed: no build to promote)"
