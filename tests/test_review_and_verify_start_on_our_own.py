"""A review and a verifier run start only on our own pull requests.

The job's own `if:` asks it, before its first step. A run that carries no pull
request, such as one somebody asked for, is decided inside the job.
"""

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_medic_environment_hold import _split_top_level  # noqa: E402

OWN = ("(!github.event.pull_request || "
       "github.event.pull_request.head.repo.full_name == github.repository)")
JOBS = {"qa-review.yml": "review", "verify.yml": "verify"}


@pytest.mark.parametrize("name", JOBS)
def test_the_job_asks_it_beside_its_other_conditions(name):
    doc = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
    gate = " ".join(doc["jobs"][JOBS[name]]["if"].split())
    assert len(_split_top_level(gate, "||")) == 1, "nothing may go round it"
    assert OWN in [term.strip() for term in _split_top_level(gate, "&&")]
