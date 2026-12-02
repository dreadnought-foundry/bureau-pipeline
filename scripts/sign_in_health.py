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

ONE refusal is asked again, at once, and only a second is `refused`. The
console renews the Claude token chain about every eight hours and revokes the
previous access token as it does (DRE-5856), so a probe landing inside a
renewal can be refused for a sign-in that is fine. That is the house answer to
a single 401 (`bureau_read`, DRE-9250).

`check(env)` returns an `Answer`: the word, the HTTP status, and WHY in a few
words. A refusal keeps what Anthropic said (`revoked`, `expired`, `invalid`,
or `unrecognized`, and the first words of its message), so the operator who
reads the hold learns what to repair. An `unknown` says what made it unknown
(no token, a network error, the status, or a probe error), because "nothing
was sent" and "the answer was unreadable" must not render the same.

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
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import NamedTuple

from model_fallback import ANTHROPIC_VERSION, OAUTH_BETA

#: The sweep's log tag — one line per promotion pass (config/proof-reach.json).
TAG = "sign-in-hold:"

#: The record a held card stands under in the promotion pass: one of
#: `promotion_stall.HELD_TAGS`, counted for the idle-board alarm and never
#: clocked per card. Spelled there too, because that module imports nothing
#: of the sweep's; a test holds the two the same.
HOLD_TAG = "sign-in-refused"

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

#: How much of Anthropic's message a refusal keeps — `bureau_read`'s
#: `FIRST_WORDS`, the length the estate already logs a 401 body at.
FIRST_WORDS = 80

#: What a refusal says it was, read off Anthropic's message, first match wins.
REFUSAL_KINDS = ("revoked", "expired", "invalid")
UNRECOGNIZED = "unrecognized"

#: The failures that are the network's, not the probe's: urllib's own
#: (URLError is an OSError), a socket timeout, a reset.
NETWORK_ERRORS = (OSError, TimeoutError)


class Answer(NamedTuple):
    """One probe's answer: the word, the HTTP status it was read from (None
    when nothing came back, or nothing was sent), and why in a few words —
    empty for `healthy`."""

    answer: str
    status: int | None
    reason: str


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


def _words(body: bytes, token: str) -> str:
    """Anthropic's message off an error body, on one short line: the
    envelope's `error.message` where the body is one, else the body itself.
    The token is never repeated, and the words are cut AFTER it is taken out,
    so a cut cannot leave half of it behind."""
    text = body.decode("utf-8", "replace")
    try:
        doc = json.loads(text)
    except ValueError:
        doc = None
    if isinstance(doc, dict) and isinstance(doc.get("error"), dict) \
            and isinstance(doc["error"].get("message"), str):
        text = doc["error"]["message"]
    text = text.replace(token, "[token]")
    text = "".join(" " if ch == '"' or unicodedata.category(ch)[0] in ("C", "Z")
                   else ch for ch in text)
    return " ".join(text.split())[:FIRST_WORDS].strip()


def _refusal(body: bytes, token: str) -> str:
    """Why Anthropic refused: its kind, then its own words."""
    words = _words(body, token)
    lowered = words.lower()
    kind = next((k for k in REFUSAL_KINDS if k in lowered), UNRECOGNIZED)
    said = f'Anthropic said "{words}"' if words else "Anthropic said nothing"
    return f"{kind}: {said}"


def _ask(token: str) -> Answer:
    """ONE request, and the answer it gave."""
    payload = json.dumps({
        "model": PROBE_MODEL,
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }).encode()
    req = urllib.request.Request(
        MESSAGES_URL, data=payload, headers=_headers(token), method="POST")
    body = b""
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:  # nosec B310 — fixed https URL
            status = resp.status
    except urllib.error.HTTPError as e:  # non-2xx — the common probe outcome
        status = e.code
        try:
            body = e.read() or b""
        except Exception:  # noqa: BLE001 — an unreadable body is said as nothing
            body = b""
    except NETWORK_ERRORS as e:  # the network's fault: unknown, fail open
        return Answer(UNKNOWN, None, f"network error: {type(e).__name__}")
    except Exception as e:  # noqa: BLE001 — a probe bug, said as one, fail open
        return Answer(UNKNOWN, None, f"probe error: {type(e).__name__}: {e}"[:120])
    answer = classify(status)
    if answer == REFUSED:
        return Answer(answer, status, _refusal(body, token))
    if answer == HEALTHY:
        return Answer(answer, status, "")
    if status == MODEL_GONE_STATUS:
        print(
            f"WARNING: sign-in probe model {PROBE_MODEL} answered HTTP 404 — the model is "
            "gone, not the sign-in; the answer is unknown and holds nothing "
            "until PROBE_MODEL names a catalog model",
            file=sys.stderr,
        )
        return Answer(answer, status, f"HTTP 404: probe model {PROBE_MODEL} is gone")
    return Answer(answer, status, f"HTTP {status}")


def check(env: Mapping[str, str]) -> Answer:
    """`probe`'s answer, the HTTP status it was read from, and why. The
    sweep's lines name the status and the reason, so it asks this; `probe`
    is the one-word contract.

    A refusal is asked again, once, at once: only a second refusal is
    `refused`. Any other second answer is the answer, and says the first
    was refused."""
    token = (env.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip()
    if not token:
        return Answer(UNKNOWN, None, "no sign-in token to probe")
    first = _ask(token)
    if first.answer != REFUSED:
        return first
    second = _ask(token)
    if second.answer == REFUSED:
        return second
    first_said = f"the first ask was refused (HTTP {first.status}) and the second was not"
    return second._replace(
        reason=f"{second.reason}; {first_said}" if second.reason else first_said)


def probe(env: Mapping[str, str]) -> str:
    """`refused`, `healthy` or `unknown` for the sign-in `env` carries.
    `unknown` never holds anything."""
    return check(env).answer


def held_line(slug: str, status: int | None, reason: str) -> str:
    """The pass's one line when a refused sign-in held its builds, naming
    what Anthropic said."""
    return (f"{TAG} {slug} — Claude sign-in refused (HTTP {status}, {reason}) — "
            "no build promoted this pass")


def none_line(slug: str, answer: str, reason: str = "") -> str:
    """The pass's one line when the probe was asked and held nothing — and,
    for `unknown`, why nothing could be read."""
    return f"{TAG} {slug} — none ({answer}: {reason})" if reason else f"{TAG} {slug} — none ({answer})"


def not_probed_line(slug: str) -> str:
    """The pass's one line when it had no build to promote, so asked nothing."""
    return f"{TAG} {slug} — none (not probed: no build to promote)"
