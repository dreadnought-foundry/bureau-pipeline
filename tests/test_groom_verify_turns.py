"""The groomer's check of one card gets room to finish.

Measured on 2026-12-27. With Claude Opus 5.5 the longest replay of one card
(DRE-4054) took 24 turns. With Claude Opus 5.6 the same replay took 29, 32,
44, 49, 50 and 52, and a morning's own check reached 37. The limit was 40: a
run that had finished its answer was still counted as failed, and the replay
gate held the pull request.

The limit is a ceiling, not a target: a check that ends after 14 turns costs
what it did before. The job's own clock stays the real end.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
LONGEST_SEEN = 52


def _verify_job() -> dict:
    doc = yaml.safe_load((REPO / ".github/workflows/groomer.yml").read_text(encoding="utf-8"))
    [job] = [job for job in doc["jobs"].values()
             if any(step.get("name") == "Verify the card against main"
                    for step in job.get("steps") or [])]
    return job


def _limit() -> int:
    [step] = [s for s in _verify_job()["steps"] if s.get("name") == "Verify the card against main"]
    [turns] = re.findall(r"--max-turns (\d+)", step["with"]["claude_args"])
    return int(turns)


def test_the_check_has_room_beyond_the_longest_run_seen():
    assert _limit() >= LONGEST_SEEN * 3 // 2


def test_the_check_still_has_a_limit_and_a_clock():
    assert _limit() <= 100
    assert _verify_job()["timeout-minutes"] <= 15
