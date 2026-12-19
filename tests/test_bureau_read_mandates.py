"""The read door's client reads every initiative's mandate (DRE-10263).

agent-bureau's `GET /api/v1/pipeline/mandates` (DRE-10261) serves the
console's own record of each initiative's mandate. `bureau_read.mandates()`
reads it exactly as `open_alerts()` reads `/alerts`. What these pin, each
against the failure it exists to stop:

* the door's body unchanged, or `ReadUnknown` naming what was wrong — never
  part of one (a 404 while the console release is not live, a 503, a wrong
  schema, a `mandates` that is not a list, an entry missing any field). A
  missing field is malformed, never a skipped entry: a skipped signed
  mandate would read as "no mandate" and start nothing, silently;
* it is asked whatever `BUREAU_READ` says, `off` included: there is no
  Linear copy behind it;
* with no token it raises, and asks the door nothing.

No test here reaches the console, GitHub or Linear: the door and the issuer
are `tests/bureau_read_fakes.py`, on 127.0.0.1.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bureau_read  # noqa: E402
from bureau_read_fakes import SCHEMA, FakeDoor, FakeIssuer, door_env  # noqa: E402

#: The contract's entry, exactly (DRE-10261, DRE-10263's card).
FIELDS = ("initiative_id", "initiative", "status", "epics", "cards_per_epic", "repos",
          "ends", "kept_acts", "by", "at", "record_id", "carried_from")


@pytest.fixture(autouse=True)
def _fresh_client(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "BUREAU_READ_TOKEN_BROKER",
                 "BUREAU_READ_TOKEN_BROKER_SECRET"):
        monkeypatch.delenv(name, raising=False)
    bureau_read.reset_for_tests()
    yield
    bureau_read.reset_for_tests()


def _point(monkeypatch, door, issuer, **kw):
    for key, value in door_env(door_url=door.url, issuer=issuer, **kw).items():
        monkeypatch.setenv(key, value)


def entry(name: str, **over) -> dict:
    row = {"initiative_id": f"init-{name.lower()}", "initiative": name,
           "status": "signed", "epics": 2, "cards_per_epic": 12,
           "repos": ["deltasolv", "foundry"], "ends": "2026-12-31", "kept_acts": [],
           "by": "the CEO, signed in Linear", "at": "2026-12-12T16:53:57.482Z",
           "record_id": f"record-{name.lower()}", "carried_from": f"comment-{name.lower()}"}
    row.update(over)
    return row


def body(mandates=()) -> dict:
    return {"schema": SCHEMA, "read_at": "2026-12-13T01:21:57Z",
            "mandates": [dict(m) for m in mandates]}


ANSWER = body([
    entry("Delta"),
    entry("Loops", ends="standing", repos=["agent-bureau"]),
    entry("Waits", status="draft", by="carried over from the committed draft",
          carried_from=None),
])


# ── the contract ────────────────────────────────────────────────────────────


def test_the_contract_constants():
    assert bureau_read.MANDATES_PATH == "/mandates"
    assert bureau_read.MANDATE_FIELDS == FIELDS


# ── a well-formed answer ────────────────────────────────────────────────────


def test_a_well_formed_answer_is_returned_whole_and_sends_no_parameter(monkeypatch):
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (200, ANSWER)
        _point(monkeypatch, door, issuer)
        got = bureau_read.mandates()
    sent = door.asked("/mandates")
    assert len(sent) == 1
    assert sent[0]["path"] == "/api/v1/pipeline/mandates"
    assert sent[0]["query"] == {}
    assert sent[0]["headers"]["authorization"].startswith("Bearer ")
    assert sent[0]["headers"]["x-bureau-max-age"] == str(bureau_read.MANDATES_MAX_AGE)
    assert got == ANSWER
    assert "served 1 " in bureau_read.exit_line()


@pytest.mark.parametrize("mode", [None, "off", "shadow", "on"])
def test_it_is_asked_whatever_the_mode_says(monkeypatch, mode):
    """The mandates have no Linear copy behind them, so an unset or `off`
    mode does not stop the read."""
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (200, ANSWER)
        _point(monkeypatch, door, issuer, mode=mode or "off")
        if mode is None:
            monkeypatch.delenv("BUREAU_READ")
        got = bureau_read.mandates()
    assert got == ANSWER
    assert len(door.asked("/mandates")) == 1


def test_no_mandate_is_a_whole_answer(monkeypatch):
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (200, body())
        _point(monkeypatch, door, issuer)
        assert bureau_read.mandates()["mandates"] == []


# ── an answer outside the contract ──────────────────────────────────────────


@pytest.mark.parametrize("mutilate,named", [
    pytest.param(lambda b: b.update(schema="bureau-read/2"), "schema", id="wrong-schema"),
    pytest.param(lambda b: b.pop("schema"), "schema", id="no-schema"),
    pytest.param(lambda b: b.pop("mandates"), "mandates", id="no-mandates"),
    pytest.param(lambda b: b.update(mandates=None), "mandates", id="mandates-null"),
    pytest.param(lambda b: b.update(mandates={"initiative": "x"}), "mandates",
                 id="mandates-not-list"),
    pytest.param(lambda b: b["mandates"].append("Delta"), "mandate", id="entry-not-dict"),
    *[pytest.param(lambda b, f=f: b["mandates"][1].pop(f), f, id=f"entry-lacks-{f}")
      for f in FIELDS],
])
def test_an_answer_outside_its_contract_is_unknown_naming_the_field(
        monkeypatch, mutilate, named):
    answer = body(ANSWER["mandates"])
    mutilate(answer)
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (200, answer)
        _point(monkeypatch, door, issuer)
        with pytest.raises(bureau_read.ReadUnknown) as caught:
            bureau_read.mandates()
    assert caught.value.reason == "malformed"
    assert named in caught.value.detail
    assert "served 0 " in bureau_read.exit_line()


def test_an_entry_missing_a_field_is_named_by_its_initiative(monkeypatch):
    answer = body(ANSWER["mandates"])
    answer["mandates"][1].pop("ends")
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (200, answer)
        _point(monkeypatch, door, issuer)
        with pytest.raises(bureau_read.ReadUnknown) as caught:
            bureau_read.mandates()
    assert "Loops" in caught.value.detail and "ends" in caught.value.detail


# ── a door that fails ───────────────────────────────────────────────────────


@pytest.mark.parametrize("status,reason", [(404, "unavailable"), (503, "closed"),
                                           (401, "refused")])
def test_a_refusal_is_unknown_never_an_empty_list(monkeypatch, status, reason):
    """A 404 is a console release that does not serve `/mandates` yet; it is
    never read as "no mandates"."""
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (status, {"error": {"code": "X"}})
        _point(monkeypatch, door, issuer)
        with pytest.raises(bureau_read.ReadUnknown) as caught:
            bureau_read.mandates()
    assert caught.value.reason == reason and caught.value.status == status
    assert "unavailable 1" in bureau_read.exit_line()


def test_one_failure_and_the_door_is_not_asked_again_this_run(monkeypatch):
    with FakeIssuer() as issuer, FakeDoor() as door:
        door.routes["/mandates"] = (503, {"error": {"code": "X"}})
        _point(monkeypatch, door, issuer)
        with pytest.raises(bureau_read.ReadUnknown):
            bureau_read.mandates()
        door.routes["/mandates"] = (200, ANSWER)
        with pytest.raises(bureau_read.ReadUnknown) as caught:
            bureau_read.mandates()
    assert caught.value.reason == "unavailable"
    assert len(door.asked("/mandates")) == 1


def test_with_no_token_it_raises_and_asks_nothing(monkeypatch):
    with FakeDoor() as door:
        door.routes["/mandates"] = (200, ANSWER)
        _point(monkeypatch, door, None)
        with pytest.raises(bureau_read.ReadUnknown) as caught:
            bureau_read.mandates()
        assert door.requests == []
    assert caught.value.reason == "no-token"
