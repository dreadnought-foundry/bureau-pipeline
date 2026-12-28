"""The owner's decision as `groomer.vouch` hands it on once the console's
receipt on it checked out.

An approval, an addition, an accepted rewrite and a repo switched back on count
only with that receipt. The suites that are about what a counted decision does
use this stand-in; `test_groomer_console_receipt.py` and
`test_decisions_need_the_receipt.py` sign real receipts and run the check.

It signs those four and nothing else, so a decline, an exclusion, a hold and a
repo switched off stay typed in every suite that uses it. A stop that says more
when the console wrote it is `from_the_console`.
"""
from __future__ import annotations

import groomer


def signed(record: dict) -> dict:
    """`record`, signed when its decision needs the receipt — unless the
    pipeline wrote it, which stays bare."""
    body = record.get("body") or ""
    needs_it = any(
        groomer.repo_switch_match(tag, body) if tag in groomer.REPO_TAGS
        else groomer.decision_match(tag, body) for tag in groomer.SIGNED_TAGS)
    if record["authored_by_pipeline"] or not needs_it:
        return record
    return from_the_console(record)


def from_the_console(record: dict) -> dict:
    """`record` as a decision made in the console, whichever it is."""
    return {**record, "vouched_by": groomer.VOUCHED_BY_CONSOLE}
