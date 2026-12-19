"""Every shared workflow runs private jobs on our machines and public jobs on
GitHub's free runners, with no runner variable (DRE-10979, epic contract
shared with DRE-10976 and agent-bureau DRE-11060).

Until this card every `runs-on:` line under `.github/workflows/` read a
per-repository variable and fell back to `["ubuntu-latest"]` when none was
set. On a private repository that fallback is GitHub's PAID runner: on
2026-12-15 eight private repositories ran there all afternoon, and with the
organizations' budgets at $0 such a job is refused, which stops the
repository's pipeline. The CEO's rule of that day: nothing runs on GitHub
paid, nothing is set per repository, our own machines come first, RunsOn when
they are full, Blacksmith when RunsOn is down, and GitHub's free runners only
for a public repository.

The rule this file pins:

* Every `runs-on:` line is, byte for byte, one of two expressions — LIGHT or
  HEAVY — written on one line. HEAVY is a job that runs a test suite (a
  product's or this repository's), runs a product's app, or builds or ships a
  product; LIGHT is every other job. The class is read off what the job does,
  never off the variable its line read before, and `HEAVY_JOBS` below names
  every HEAVY job by file and job name, so a job moved from one class to the
  other fails here until the list moves with it.
* No workflow names `BUREAU_RUNS_ON`, `BUREAU_CI_RUNS_ON` or
  `BUREAU_SHORT_RUNS_ON` any more. The one runner setting a line reads is the
  organization's `BUREAU_RUNNER_SWITCH`.
* Both expressions are EVALUATED below, as GitHub evaluates them, for every
  runner line of every workflow file over every repository visibility
  (`public`, `private`, `internal`, missing), every switch value (unset,
  `runs-on`, `blacksmith`, an unknown word) and three repositories (the two
  named public ones and portico, a private one). `["ubuntu-latest"]` comes out
  only for a public repository or one of the two named ones; every other
  repository gets the switch's place in the job's class, or our own machines.
* The seven env lines that hand a column's value to a script carry the value
  form — HEAVY's in `CI_RUNS_ON`, LIGHT's in `SHORT_RUNS_ON` and
  `LONG_RUNS_ON` — and the retry rule's reader (`runner_service.column_of`,
  DRE-10976) reads the edited files as the right column.
* README's runner section describes the two classes, the switch and the
  public rule, and names no per-repository runner variable.

A third expression, LIGHT_ON_DEMAND (DRE-11189): the Program Manager's ruling
under the CEO's rule of 2026-12-16 ("optimize for not losing any jobs and
optimize for reduced costs") puts a job that runs a model agent on an
on-demand RunsOn machine, whatever its class (DRE-11182). RunsOn re-runs a
spot job AWS takes back, but the re-run spends the agent's tokens again. So
the two LIGHT jobs a private repository runs that hold an agent session —
plan.yml's `plan` and medic.yml's `diagnose`, named in `ON_DEMAND_JOBS` —
take LIGHT byte for byte except that the RunsOn label carries `spot=false`.
They stay LIGHT: our machines, Blacksmith and a public repository put them
exactly where LIGHT does, and neither is in `HEAVY_JOBS`.

HEAVY_INTEL (DRE-11233) is HEAVY with RunsOn's and Blacksmith's labels naming
an Intel machine. The two jobs that run a product's own release or deploy
script write it, named in `INTEL_JOBS`. On 2026-12-16 HEAVY put them on ARM
there, and DeltaSolv's releases failed all evening: its image is built for
Intel ("exec format error"), and its phone export runs an Intel program. They
are still in `HEAVY_JOBS`: the class is HEAVY, and only the chip differs.

HEAVY_RELEASE and HEAVY_DEPLOY (DRE-11236) are HEAVY_INTEL with one more
clause: a surface whose `release.json` entry says `"arch": "x64"` asks for
RunsOn's Intel machine wherever the switch does not name Blacksmith, so it
never lands on our own machines, which are ARM. The train's `release` reads
the chip from `matrix.arch`, the plan's matrix entry; infra-deploy's `deploy`
reads it from `needs.chip.outputs.arch`, its LIGHT `chip` job's output. With
the chip empty or `arm64`, each renders exactly what HEAVY_INTEL renders, so
HEAVY_INTEL stays here as the reference both are measured against, and no
job writes it itself.

Folded in here: the three lane tests that pinned the old chains
(`test_short_runs_on_lane.py`, `test_build_runs_on_lane.py`,
`test_own_runs_on_lane.py`), and their `render_runs_on`, which learns `&&`,
`==`, the one parenthesized group, `github.event.repository.visibility` and
`github.repository` (and, since DRE-11236, `matrix.arch` and
`needs.chip.outputs.arch`), and still refuses any other shape.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "scripts"))

import runner_service  # noqa: E402

# --------------------------------------------------------------------------
# the contract, byte for byte
# --------------------------------------------------------------------------
_PUBLIC = (
    "(github.event.repository.visibility == 'public' || github.repository == "
    "'dreadnought-foundry/bureau-pipeline' || github.repository == "
    "'dreadnought-foundry/bureau-harness') && '[\"ubuntu-latest\"]'"
)
LIGHT = (
    "${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
    "'[\"runs-on/runner=2cpu-linux-arm64\"]' || vars.BUREAU_RUNNER_SWITCH == "
    "'blacksmith' && '[\"blacksmith-2vcpu-ubuntu-2404-arm\"]' || "
    "'[\"self-hosted\",\"bureau-light\"]') }}"
)
HEAVY = (
    "${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
    "'[\"runs-on/runner=4cpu-linux-arm64/spot=false\"]' || vars.BUREAU_RUNNER_SWITCH == "
    "'blacksmith' && '[\"blacksmith-4vcpu-ubuntu-2404-arm\"]' || "
    "'[\"self-hosted\",\"bureau-heavy\"]') }}"
)
#: HEAVY on an Intel machine wherever a service offers one (DRE-11233). Since
#: DRE-11236 no job writes it: it is the reference the two lines below equal
#: whenever the surface's chip is empty or `arm64`.
HEAVY_INTEL = (
    "${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
    "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || vars.BUREAU_RUNNER_SWITCH == "
    "'blacksmith' && '[\"blacksmith-4vcpu-ubuntu-2404\"]' || "
    "'[\"self-hosted\",\"bureau-heavy\"]') }}"
)
#: HEAVY_INTEL, and an x64 surface on RunsOn's Intel machine wherever the
#: switch does not name Blacksmith (DRE-11236) — release-train's `release`,
#: which reads the chip from its matrix entry.
HEAVY_RELEASE = (
    "${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
    "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || vars.BUREAU_RUNNER_SWITCH == "
    "'blacksmith' && '[\"blacksmith-4vcpu-ubuntu-2404\"]' || matrix.arch == 'x64' && "
    "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
    "'[\"self-hosted\",\"bureau-heavy\"]') }}"
)
#: The same, for infra-deploy's `deploy`, which reads the chip from its
#: `chip` job's output.
HEAVY_DEPLOY = (
    "${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
    "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || vars.BUREAU_RUNNER_SWITCH == "
    "'blacksmith' && '[\"blacksmith-4vcpu-ubuntu-2404\"]' || "
    "needs.chip.outputs.arch == 'x64' && "
    "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
    "'[\"self-hosted\",\"bureau-heavy\"]') }}"
)
#: Where each of the two release lines reads the surface's chip.
CHIP_REFS = {"heavy_release": "matrix.arch", "heavy_deploy": "needs.chip.outputs.arch"}
#: The chip values a line is evaluated at: unset (a matrix entry with no
#: `arch`), empty (the `chip` job's output for a surface with none), the two
#: the schema accepts.
CHIPS = [None, "", "arm64", "x64"]


def value_form(line: str) -> str:
    """The expression handed to a script in an env line: the same expression
    with `fromJSON(` and its closing `)` taken off."""
    head, tail = "${{ fromJSON(", ") }}"
    assert line.startswith(head) and line.endswith(tail), line
    return "${{ " + line[len(head):-len(tail)] + " }}"


#: LIGHT byte for byte, except that its RunsOn label asks for an on-demand
#: machine (DRE-11189): a light job that runs a model agent session.
LIGHT_ON_DEMAND = (
    "${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
    "'[\"runs-on/runner=2cpu-linux-arm64/spot=false\"]' || vars.BUREAU_RUNNER_SWITCH == "
    "'blacksmith' && '[\"blacksmith-2vcpu-ubuntu-2404-arm\"]' || "
    "'[\"self-hosted\",\"bureau-light\"]') }}"
)


LIGHT_VALUE = value_form(LIGHT)
HEAVY_VALUE = value_form(HEAVY)

#: The label lists, one per place and class (the contract's table).
LISTS = {
    "ours": {"light": ["self-hosted", "bureau-light"],
             "light_on_demand": ["self-hosted", "bureau-light"],
             "heavy": ["self-hosted", "bureau-heavy"],
             "heavy_intel": ["self-hosted", "bureau-heavy"]},
    "runs-on": {"light": ["runs-on/runner=2cpu-linux-arm64"],
                "light_on_demand": ["runs-on/runner=2cpu-linux-arm64/spot=false"],
                "heavy": ["runs-on/runner=4cpu-linux-arm64/spot=false"],
                "heavy_intel": ["runs-on/runner=4cpu-linux-x64/spot=false"]},
    "blacksmith": {"light": ["blacksmith-2vcpu-ubuntu-2404-arm"],
                   "light_on_demand": ["blacksmith-2vcpu-ubuntu-2404-arm"],
                   "heavy": ["blacksmith-4vcpu-ubuntu-2404-arm"],
                   "heavy_intel": ["blacksmith-4vcpu-ubuntu-2404"]},
    "public": {"light": ["ubuntu-latest"], "light_on_demand": ["ubuntu-latest"],
               "heavy": ["ubuntu-latest"], "heavy_intel": ["ubuntu-latest"]},
}
#: Each expression and the column of `LISTS` it renders.
LINES = {"light": LIGHT, "light_on_demand": LIGHT_ON_DEMAND, "heavy": HEAVY,
         "heavy_intel": HEAVY_INTEL, "heavy_release": HEAVY_RELEASE,
         "heavy_deploy": HEAVY_DEPLOY}
NAMED_PUBLIC = ("dreadnought-foundry/bureau-pipeline", "dreadnought-foundry/bureau-harness")
PRIVATE_REPO = "dreadnought-foundry/portico"
RETIRED = ("BUREAU_RUNS_ON", "BUREAU_CI_RUNS_ON", "BUREAU_SHORT_RUNS_ON")

#: Every HEAVY job, by file and job name, with its reason (DRE-10979 item 1).
#: `"*"` is a whole file: every job in it runs this repository's own suites.
#: Every job not named here is LIGHT.
HEAVY_JOBS: dict[str, set[str] | str] = {
    # Agents that run the product's own test suite (DRE-4846): a suite on a
    # light runner (1 CPU, 2 GB, no swap) is killed for memory.
    "agent-task.yml": {"execute"},
    "agent-fix.yml": {"fix"},
    "qa-review.yml": {"review"},
    # A fix agent told to run the repo's local checks and the test files its
    # change touches — agent-fix's `fix` work.
    "red-main-repair.yml": {"repair"},
    # Starts the product's app (dev server, database, toolchains) and drives
    # it with Playwright.
    "verify.yml": {"verify"},
    # Sets up the product's Node and Python and starts a local run of the
    # released commit for its `Local screen:` rows.
    "proof-task.yml": {"execute"},
    # Each sets up the product's Node and runs the product's own release or
    # deploy script, which builds what it ships.
    "release-train.yml": {"release"},
    "infra-deploy.yml": {"deploy"},
    # This repository's own test suites.
    "tests.yml": "*",
    "smoke-setup-node-cached.yml": "*",
    "smoke-setup-python-cached.yml": "*",
    "harness.yml": {"harness"},
}
#: The HEAVY jobs that run a product's own release or deploy script, which may
#: build an Intel image or run an Intel program (DRE-11233), each with the
#: column of its own line (DRE-11236).
INTEL_JOBS = {("release-train.yml", "release"): "heavy_release",
              ("infra-deploy.yml", "deploy"): "heavy_deploy"}
#: The count item 1 names on `main` on 2026-12-16.
HEAVY_LINE_COUNT = 21

#: Every LIGHT job that runs a model agent session in a shared workflow a
#: private repository calls, by file and job name (DRE-11189). Each takes
#: LIGHT_ON_DEMAND: an agent's re-run after a spot reclaim spends its tokens
#: again, which costs more than the spot machine saves. Every job not named
#: here or in `HEAVY_JOBS` is LIGHT.
ON_DEMAND_JOBS: dict[str, set[str]] = {
    # The planner's agent session.
    "plan.yml": {"plan"},
    # The medic's diagnosis agent.
    "medic.yml": {"diagnose"},
}

#: The seven column env lines (DRE-10979 item 2), by file, with the class
#: each carries.
ENV_LINES = {
    ("medic.yml", "CI_RUNS_ON"): HEAVY_VALUE,
    ("medic.yml", "SHORT_RUNS_ON"): LIGHT_VALUE,
    ("medic.yml", "LONG_RUNS_ON"): LIGHT_VALUE,
    ("reconcile.yml", "CI_RUNS_ON"): HEAVY_VALUE,
    ("reconcile.yml", "SHORT_RUNS_ON"): LIGHT_VALUE,
    ("reconcile.yml", "LONG_RUNS_ON"): LIGHT_VALUE,
    ("channel-watch.yml", "CI_RUNS_ON"): HEAVY_VALUE,
}


# --------------------------------------------------------------------------
# reading the workflows
# --------------------------------------------------------------------------
def _workflow_files() -> list[Path]:
    return sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])


def _runner_jobs(path: Path) -> dict[str, object]:
    """job id -> its `runs-on` as YAML reads it, for every job that runs on a
    runner (a job that `uses:` another workflow has none of its own)."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {job_id: job.get("runs-on")
            for job_id, job in (doc.get("jobs") or {}).items()
            if isinstance(job, dict) and "uses" not in job}


def _is_heavy(name: str, job_id: str) -> bool:
    jobs = HEAVY_JOBS.get(name, set())
    return jobs == "*" or job_id in jobs


def _is_on_demand(name: str, job_id: str) -> bool:
    return job_id in ON_DEMAND_JOBS.get(name, set())


def job_class(name: str, job_id: str) -> str:
    """`heavy_release`, `heavy_deploy`, `heavy`, `light_on_demand` or `light`
    — the key of `LINES`."""
    if (name, job_id) in INTEL_JOBS:
        return INTEL_JOBS[(name, job_id)]
    if _is_heavy(name, job_id):
        return "heavy"
    if _is_on_demand(name, job_id):
        return "light_on_demand"
    return "light"


def expected_line(name: str, job_id: str) -> str:
    return LINES[job_class(name, job_id)]


_RUNS_ON_TEXT = re.compile(r"^\s*(?:-\s+)?runs-on:(?P<value>.*)$")


def _runs_on_text_lines(path: Path) -> list[tuple[int, str]]:
    """(line number, value) for every `runs-on:` line in the file's TEXT, so a
    block scalar (`runs-on: >-`) or a list is caught as itself."""
    return [(n, m.group("value").strip())
            for n, row in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if (m := _RUNS_ON_TEXT.match(row)) and not row.lstrip().startswith("#")]


ALL_JOBS = [(path.name, job_id) for path in _workflow_files()
            for job_id in _runner_jobs(path)]


# --------------------------------------------------------------------------
# the evaluator: exactly the contract's shape, as GitHub reads it
# --------------------------------------------------------------------------
_TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<op>\|\||&&|==|\(|\))"
                    r"|(?P<ref>[A-Za-z_][A-Za-z0-9_.\-]*))")
#: The only context reads the expressions make: the repository's, and the
#: surface's chip the two release lines read (DRE-11236).
_REFS = {"github.event.repository.visibility", "github.repository",
         "matrix.arch", "needs.chip.outputs.arch"}


class Shape(AssertionError):
    """An expression outside the one shape this evaluator reads."""


def _tokenize(text: str) -> list[tuple[str, str]]:
    out, i = [], 0
    while i < len(text):
        if text[i:].strip() == "":
            break
        m = _TOKEN.match(text, i)
        if not m or m.end() == i:
            raise Shape(f"cannot read {text[i:]!r}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        i = m.end()
    return out


def _falsy(value) -> bool:
    return value is None or value is False or value == "" or value == 0


def _equal(left, right) -> bool:
    """GitHub's `==`: strings compare ignoring case; null against a string
    coerces both to numbers, so null equals only an empty string."""
    if isinstance(left, str) and isinstance(right, str):
        return left.lower() == right.lower()
    if left is None and right is None:
        return True
    other = right if left is None else left
    return isinstance(other, str) and other.strip() == ""


def _evaluate(expr: str, context: dict) -> object:
    tokens = _tokenize(expr)
    pos = 0
    groups = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else (None, None)

    def take(kind=None, value=None):
        nonlocal pos
        tok = peek()
        if tok[0] is None or (kind and tok[0] != kind) or (value and tok[1] != value):
            raise Shape(f"expected {value or kind} at token {pos} of {expr!r}, got {tok}")
        pos += 1
        return tok

    def primary():
        nonlocal groups
        kind, text = peek()
        if kind == "op" and text == "(":
            groups += 1
            if groups > 1:
                raise Shape(f"more than one parenthesized group in {expr!r}")
            take("op", "(")
            value = or_expr()
            take("op", ")")
            return value
        if kind == "str":
            take()
            return text[1:-1].replace("''", "'")
        if kind == "ref":
            take()
            if text.startswith("vars."):
                name = text[len("vars."):]
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                    raise Shape(f"not a variable name: {text!r}")
                # An unset variable reads as the empty string.
                return context.get("vars", {}).get(name, "")
            if text in _REFS:
                return context.get(text)
            raise Shape(f"reads {text!r}, which the contract's expressions never read")
        raise Shape(f"unexpected {text!r} in {expr!r}")

    def comparison():
        left = primary()
        if peek() == ("op", "=="):
            take()
            return _equal(left, primary())
        return left

    def and_expr():
        value = comparison()
        while peek() == ("op", "&&"):
            take()
            right = comparison()
            value = value if _falsy(value) else right
        return value

    def or_expr():
        value = and_expr()
        while peek() == ("op", "||"):
            take()
            right = and_expr()
            value = right if _falsy(value) else value
        return value

    result = or_expr()
    if pos != len(tokens):
        raise Shape(f"trailing {tokens[pos:]} in {expr!r}")
    return result


_LINE = re.compile(r"^\$\{\{ fromJSON\((?P<expr>.+)\) \}\}$")
_VALUE = re.compile(r"^\$\{\{ (?P<expr>.+) \}\}$")


def render_runs_on(expr: str, variables: dict[str, str], *, visibility=None,
                   repository: str = PRIVATE_REPO, chips=None) -> list[str]:
    """Evaluate a `${{ fromJSON(...) }}` runs-on the way GitHub does: `||` and
    `&&` return an operand, null/false/0/'' are falsy, `==` compares strings
    ignoring case, an unset variable is '' and a missing visibility is null,
    and `fromJSON` parses the winner. Only the `||`/`&&`/`==` operators, string
    literals, `vars.*`, `github.event.repository.visibility`,
    `github.repository`, the two chip references (`chips`, ref -> value; an
    absent one reads null) and one parenthesized group are read; any other
    shape is refused rather than approximated."""
    match = _LINE.match(expr)
    if not match:
        raise Shape(f"not a fromJSON runs-on expression: {expr!r}")
    return _render(match.group("expr"), variables, visibility, repository, chips)


def render_value(expr: str, variables: dict[str, str], *, visibility=None,
                 repository: str = PRIVATE_REPO) -> list[str]:
    """The value form an env line hands a script, parsed as its reader does."""
    match = _VALUE.match(expr)
    if not match or match.group("expr").startswith("fromJSON("):
        raise Shape(f"not a value-form expression: {expr!r}")
    return _render(match.group("expr"), variables, visibility, repository)


def _render(inner, variables, visibility, repository, chips=None) -> list[str]:
    context = {"vars": variables,
               "github.event.repository.visibility": visibility,
               "github.repository": repository, **(chips or {})}
    value = _evaluate(inner, context)
    if not isinstance(value, str) or _falsy(value):
        raise Shape(f"rendered {value!r}, not a JSON label list")
    labels = json.loads(value)
    assert isinstance(labels, list) and labels, value
    return labels


VISIBILITIES = ["public", "private", "internal", None]
SWITCHES = [None, "runs-on", "blacksmith", "granite"]
REPOSITORIES = [*NAMED_PUBLIC, PRIVATE_REPO]


def expected_labels(job_class: str, visibility, switch, repository,
                    chip=None) -> list[str]:
    """The contract's table. A release line is HEAVY_INTEL's column, except
    that an x64 surface goes to RunsOn wherever the switch does not name
    Blacksmith (DRE-11236)."""
    if job_class in CHIP_REFS:
        job_class = "heavy_intel"
        if chip == "x64" and not (visibility == "public" or repository in NAMED_PUBLIC):
            place = "blacksmith" if switch == "blacksmith" else "runs-on"
            return LISTS[place][job_class]
    if visibility == "public" or repository in NAMED_PUBLIC:
        return LISTS["public"][job_class]
    if switch in ("runs-on", "blacksmith"):
        return LISTS[switch][job_class]
    return LISTS["ours"][job_class]


def _chips(chip) -> dict:
    """Both chip references at one value: a line that reads neither renders
    the same at every chip."""
    return {ref: chip for ref in CHIP_REFS.values()}


def _switch_vars(switch) -> dict[str, str]:
    # The retired variables are set on purpose: a line that still read one
    # would land somewhere else and fail.
    base = {name: '["ubuntu-latest"]' for name in RETIRED}
    return base if switch is None else {**base, "BUREAU_RUNNER_SWITCH": switch}


def _is_github_hosted(labels: list[str]) -> bool:
    return any(label.startswith(("ubuntu-", "macos-", "windows-")) for label in labels)


# --------------------------------------------------------------------------
# the contract is the one the retry rule reads
# --------------------------------------------------------------------------
def test_the_intel_line_is_heavy_with_two_labels_changed() -> None:
    assert runner_service.HEAVY_INTEL == HEAVY_INTEL
    assert HEAVY_INTEL == HEAVY.replace(
        "4cpu-linux-arm64", "4cpu-linux-x64").replace(
        "blacksmith-4vcpu-ubuntu-2404-arm", "blacksmith-4vcpu-ubuntu-2404")


def test_the_jobs_that_ship_a_product_write_their_own_release_lines() -> None:
    """DeltaSolv, 2026-12-16: its image is built for Intel and its phone
    export runs an Intel program, so ARM at either service fails a release.
    Since DRE-11236 each of the two jobs writes its own line, which reads the
    surface's chip; HEAVY_INTEL is the reference they are measured against."""
    for (name, job), column in INTEL_JOBS.items():
        wrote = {(n, j) for n, j in ALL_JOBS
                 if _runner_jobs(WORKFLOWS / n)[j] == LINES[column]}
        assert wrote == {(name, job)}, (column, wrote)
        assert _is_heavy(name, job)
    for switch in ("runs-on", "blacksmith"):
        (label,) = render_runs_on(HEAVY_INTEL, {"BUREAU_RUNNER_SWITCH": switch},
                                  visibility="private")
        assert "arm" not in label, label


def test_no_job_runs_on_heavy_intel_itself() -> None:
    """HEAVY_INTEL is the reference line (DRE-11236): kept in runner_service
    and here, written by no job."""
    assert runner_service.HEAVY_INTEL == HEAVY_INTEL
    direct = [(name, job) for name, job in ALL_JOBS
              if _runner_jobs(WORKFLOWS / name)[job] == HEAVY_INTEL]
    assert direct == []
    text = [(path.name, n) for path in _workflow_files()
            for n, value in _runs_on_text_lines(path) if value == HEAVY_INTEL]
    assert text == []


def test_the_two_release_lines_are_the_retry_rules_byte_for_byte() -> None:
    assert runner_service.HEAVY_RELEASE == HEAVY_RELEASE
    assert runner_service.HEAVY_DEPLOY == HEAVY_DEPLOY


@pytest.mark.parametrize("column", sorted(CHIP_REFS))
def test_each_release_line_is_heavy_intel_with_one_clause_for_the_chip(column: str) -> None:
    """The RunsOn clause widened: RunsOn's Intel label when the switch is
    `runs-on`, or when it does not name Blacksmith and the chip is x64. It is
    written as one more clause ahead of our machines, after Blacksmith's, so
    the evaluator learns no operator."""
    ours = "'[\"self-hosted\",\"bureau-heavy\"]') }}"
    clause = (f"{CHIP_REFS[column]} == 'x64' && "
              "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || ")
    assert LINES[column] == HEAVY_INTEL.replace(ours, clause + ours)


@pytest.mark.parametrize("column", sorted(CHIP_REFS))
def test_each_release_line_equals_heavy_intel_when_the_chip_asks_nothing(column: str) -> None:
    """A surface with no `arch`, or with `arm64`, runs where it runs today:
    list for list what HEAVY_INTEL renders, at every switch value, visibility
    and repository."""
    ref = CHIP_REFS[column]
    for chip in (None, "", "arm64"):
        for visibility in VISIBILITIES:
            for switch in SWITCHES:
                for repository in REPOSITORIES:
                    kw = {"visibility": visibility, "repository": repository}
                    got = render_runs_on(LINES[column], _switch_vars(switch),
                                         chips={ref: chip}, **kw)
                    assert got == render_runs_on(HEAVY_INTEL, _switch_vars(switch), **kw), (
                        column, chip, switch, kw)


@pytest.mark.parametrize("column", sorted(CHIP_REFS))
def test_an_x64_surface_gets_an_intel_machine_and_never_ours(column: str) -> None:
    """Blacksmith's Intel machine at `blacksmith`; RunsOn's at `runs-on`,
    unset and any other value; never our ARM machines; `ubuntu-latest` (which
    is Intel) for a public repository."""
    ref = CHIP_REFS[column]
    want = {None: ["runs-on/runner=4cpu-linux-x64/spot=false"],
            "runs-on": ["runs-on/runner=4cpu-linux-x64/spot=false"],
            "granite": ["runs-on/runner=4cpu-linux-x64/spot=false"],
            "blacksmith": ["blacksmith-4vcpu-ubuntu-2404"]}
    assert set(want) == set(SWITCHES)
    for switch, labels in want.items():
        for visibility in ("private", "internal", None):
            got = render_runs_on(LINES[column], _switch_vars(switch), visibility=visibility,
                                 repository=PRIVATE_REPO, chips={ref: "x64"})
            assert got == labels, (column, switch, visibility)
            assert got != ["self-hosted", "bureau-heavy"]
        for repository in REPOSITORIES:
            assert render_runs_on(LINES[column], _switch_vars(switch), visibility="public",
                                  repository=repository, chips={ref: "x64"}) == ["ubuntu-latest"]


@pytest.mark.parametrize("column", sorted(CHIP_REFS))
def test_each_release_line_reads_only_its_own_chip(column: str) -> None:
    """`release` reads its matrix entry and `deploy` its `chip` job: an x64
    on the other reference changes nothing."""
    other = next(ref for c, ref in CHIP_REFS.items() if c != column)
    got = render_runs_on(LINES[column], _switch_vars(None), visibility="private",
                         chips={other: "x64"})
    assert got == ["self-hosted", "bureau-heavy"]


def test_the_chip_job_is_light() -> None:
    """infra-deploy's `chip` job only reads release.json (DRE-11236)."""
    assert _runner_jobs(WORKFLOWS / "infra-deploy.yml")["chip"] == LIGHT
    assert job_class("infra-deploy.yml", "chip") == "light"


def test_the_three_lines_are_the_retry_rules_byte_for_byte() -> None:
    assert runner_service.LIGHT == LIGHT
    assert runner_service.LIGHT_ON_DEMAND == LIGHT_ON_DEMAND
    assert runner_service.HEAVY == HEAVY


def test_light_on_demand_is_light_but_for_the_runs_on_label() -> None:
    assert LIGHT_ON_DEMAND != LIGHT
    assert LIGHT_ON_DEMAND.replace("/spot=false", "", 1) == LIGHT
    assert LIGHT_ON_DEMAND.count("spot=false") == 1


@pytest.mark.parametrize("line, job_class", [(LIGHT, "light"),
                                             (LIGHT_ON_DEMAND, "light_on_demand"),
                                             (HEAVY, "heavy"),
                                             (HEAVY_INTEL, "heavy_intel"),
                                             (HEAVY_RELEASE, "heavy_release"),
                                             (HEAVY_DEPLOY, "heavy_deploy")],
                         ids=["light", "light-on-demand", "heavy", "heavy-intel",
                              "heavy-release", "heavy-deploy"])
def test_each_line_renders_the_contracts_table(line: str, job_class: str) -> None:
    for chip in CHIPS:
        for visibility in VISIBILITIES:
            for switch in SWITCHES:
                for repository in REPOSITORIES:
                    got = render_runs_on(line, _switch_vars(switch), visibility=visibility,
                                         repository=repository, chips=_chips(chip))
                    assert got == expected_labels(job_class, visibility, switch,
                                                  repository, chip), (
                        job_class, chip, visibility, switch, repository)


# --------------------------------------------------------------------------
# every runner line is the LIGHT or the HEAVY expression, by job
# --------------------------------------------------------------------------
def test_there_is_a_runner_job_to_read() -> None:
    assert len(ALL_JOBS) >= 97


@pytest.mark.parametrize("name, job_id", ALL_JOBS,
                         ids=[f"{n}:{j}" for n, j in ALL_JOBS])
def test_every_runner_job_reads_its_classes_line(name: str, job_id: str) -> None:
    got = _runner_jobs(WORKFLOWS / name)[job_id]
    want = expected_line(name, job_id)
    assert got == want, (
        f"{name}:{job_id} must run on the "
        f"{job_class(name, job_id).upper()} expression byte for byte; "
        f"it reads {got!r}. A job that runs a test suite, runs a product's app, "
        f"or builds or ships a product is HEAVY and is named in HEAVY_JOBS; a "
        f"light job that runs a model agent session is LIGHT_ON_DEMAND and is "
        f"named in ON_DEMAND_JOBS; every other job is LIGHT.")


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_every_runs_on_line_is_one_line_of_the_contract(path: Path) -> None:
    """Read off the TEXT, so a block scalar, a list or a literal label is
    caught as written, not as YAML folds it."""
    wrong = [(n, value) for n, value in _runs_on_text_lines(path)
             if value not in LINES.values()]
    assert not wrong, f"{path.name}: runs-on lines outside the contract: {wrong}"


def test_every_named_heavy_job_exists() -> None:
    """The list moves with the workflows: a HEAVY job that is renamed or
    removed fails here rather than silently falling to LIGHT's name."""
    missing = []
    for name, jobs in HEAVY_JOBS.items():
        present = _runner_jobs(WORKFLOWS / name)
        if jobs == "*":
            if not present:
                missing.append(f"{name}:*")
            continue
        missing += [f"{name}:{job}" for job in sorted(jobs) if job not in present]
    assert not missing, missing


def test_every_named_on_demand_job_exists_and_is_not_heavy() -> None:
    missing = [f"{name}:{job}" for name, jobs in ON_DEMAND_JOBS.items()
               for job in sorted(jobs) if job not in _runner_jobs(WORKFLOWS / name)]
    assert not missing, missing
    both = [f"{name}:{job}" for name, jobs in ON_DEMAND_JOBS.items()
            for job in sorted(jobs) if _is_heavy(name, job)]
    assert not both, both


def test_the_on_demand_lines_are_exactly_the_planner_and_the_diagnosis() -> None:
    on_demand = sorted((name, job) for name, job in ALL_JOBS
                       if _runner_jobs(WORKFLOWS / name)[job] == LIGHT_ON_DEMAND)
    assert on_demand == [("medic.yml", "diagnose"), ("plan.yml", "plan")]
    text_on_demand = sum(value == LIGHT_ON_DEMAND for path in _workflow_files()
                         for _n, value in _runs_on_text_lines(path))
    assert text_on_demand == 2


@pytest.mark.parametrize("name, job_id", [("plan.yml", "plan"), ("medic.yml", "diagnose")],
                         ids=["plan", "diagnose"])
def test_the_agent_jobs_ask_runs_on_for_an_on_demand_machine(name: str, job_id: str) -> None:
    """On a private repository with the switch at `runs-on`, the planner and
    the medic's diagnosis ask RunsOn for `spot=false`; everywhere else they
    land where LIGHT puts them (DRE-11189)."""
    line = _runner_jobs(WORKFLOWS / name)[job_id]
    for visibility in ("private", "internal", None):
        got = render_runs_on(line, _switch_vars("runs-on"), visibility=visibility,
                             repository=PRIVATE_REPO)
        assert got == ["runs-on/runner=2cpu-linux-arm64/spot=false"], (name, visibility)
    for switch in (None, "blacksmith", "granite"):
        for visibility in VISIBILITIES:
            for repository in REPOSITORIES:
                kw = {"visibility": visibility, "repository": repository}
                assert render_runs_on(line, _switch_vars(switch), **kw) == \
                    render_runs_on(LIGHT, _switch_vars(switch), **kw), (name, switch, kw)
    assert render_runs_on(line, _switch_vars("runs-on"), visibility="public") == \
        ["ubuntu-latest"]


def test_the_heavy_lines_are_the_ones_item_1_counts() -> None:
    heavy = [(name, job) for name, job in ALL_JOBS if _is_heavy(name, job)]
    assert len(heavy) == HEAVY_LINE_COUNT, heavy
    text_heavy = sum(value in (HEAVY, HEAVY_RELEASE, HEAVY_DEPLOY)
                     for path in _workflow_files()
                     for _n, value in _runs_on_text_lines(path))
    assert text_heavy == HEAVY_LINE_COUNT


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_no_workflow_names_a_retired_runner_variable(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    named = [name for name in RETIRED if re.search(rf"\b{name}\b", text)]
    assert not named, f"{path.name} still names {named}"


# --------------------------------------------------------------------------
# evaluated: public on GitHub's free runner, everything else never hosted
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name, job_id", ALL_JOBS,
                         ids=[f"{n}:{j}" for n, j in ALL_JOBS])
def test_every_runner_line_renders_the_rule(name: str, job_id: str) -> None:
    line = _runner_jobs(WORKFLOWS / name)[job_id]
    column = job_class(name, job_id)
    for chip in CHIPS:
        for visibility in VISIBILITIES:
            for switch in SWITCHES:
                for repository in REPOSITORIES:
                    got = render_runs_on(line, _switch_vars(switch), visibility=visibility,
                                         repository=repository, chips=_chips(chip))
                    want = expected_labels(column, visibility, switch, repository, chip)
                    assert got == want, (
                        f"{name}:{job_id} rendered {got} for visibility={visibility} "
                        f"switch={switch} repository={repository} chip={chip}; "
                        f"want {want}")
                    public = visibility == "public" or repository in NAMED_PUBLIC
                    if not public:
                        assert not _is_github_hosted(got), (
                            f"{name}:{job_id} sends a repository that is neither "
                            f"public nor named ({repository}, visibility={visibility}) "
                            f"to GitHub's runner: {got}")


@pytest.mark.parametrize("line", [LIGHT, LIGHT_ON_DEMAND, HEAVY, HEAVY_INTEL,
                                  HEAVY_RELEASE, HEAVY_DEPLOY],
                         ids=["light", "light-on-demand", "heavy", "heavy-intel",
                              "heavy-release", "heavy-deploy"])
def test_a_timed_run_in_a_named_repository_is_public(line: str) -> None:
    """A scheduled run carries no repository in its event, so visibility is
    missing; the two named public repositories still get the free runner."""
    for repository in NAMED_PUBLIC:
        assert render_runs_on(line, {}, visibility=None,
                              repository=repository) == ["ubuntu-latest"]


@pytest.mark.parametrize("line, ours", [(LIGHT, LISTS["ours"]["light"]),
                                        (LIGHT_ON_DEMAND, LISTS["ours"]["light_on_demand"]),
                                        (HEAVY, LISTS["ours"]["heavy"]),
                                        (HEAVY_INTEL, LISTS["ours"]["heavy_intel"]),
                                        (HEAVY_RELEASE, LISTS["ours"]["heavy_intel"]),
                                        (HEAVY_DEPLOY, LISTS["ours"]["heavy_intel"])],
                         ids=["light", "light-on-demand", "heavy", "heavy-intel",
                              "heavy-release", "heavy-deploy"])
def test_a_missing_visibility_fails_closed(line: str, ours: list[str]) -> None:
    """Never `private == false`: a missing field must read as not public, so a
    private repository's timed run asks for our machines."""
    assert render_runs_on(line, {}, visibility=None, repository=PRIVATE_REPO) == ours
    assert "repository.private" not in line


# --------------------------------------------------------------------------
# the evaluator refuses any other shape
# --------------------------------------------------------------------------
@pytest.mark.parametrize("expr", [
    "${{ fromJSON(startsWith(vars.X, 'a') && '[\"a\"]' || '[\"b\"]') }}",
    "${{ fromJSON(!vars.X && '[\"a\"]' || '[\"b\"]') }}",
    "${{ fromJSON(vars.X != 'a' && '[\"a\"]' || '[\"b\"]') }}",
    "${{ fromJSON(github.event.repository.private == false && '[\"a\"]' || '[\"b\"]') }}",
    "${{ fromJSON((vars.X == 'a') && '[\"a\"]' || (vars.Y == 'b') && '[\"b\"]' || '[\"c\"]') }}",
    "${{ fromJSON(inputs.runner || '[\"b\"]') }}",
    "${{ fromJSON(matrix.os) }}",
    "${{ vars.X || '[\"b\"]' }}",
    "ubuntu-latest",
], ids=["function", "not", "not-equal", "private-field", "two-groups", "inputs",
        "matrix", "not-fromjson", "literal"])
def test_the_evaluator_refuses_any_other_shape(expr: str) -> None:
    with pytest.raises(Shape):
        render_runs_on(expr, {"X": "a", "Y": "b"})


def test_the_evaluator_reads_the_retired_chain_shape() -> None:
    """The older chains are inside the shape (operands and `||`), so the
    evaluator reads them as GitHub did — which is how this file shows a line
    left on one would put a private repository on GitHub's runner."""
    chain = "${{ fromJSON(vars.BUREAU_RUNS_ON || '[\"ubuntu-latest\"]') }}"
    assert render_runs_on(chain, {}) == ["ubuntu-latest"]
    assert render_runs_on(chain, {"BUREAU_RUNS_ON": '["self-hosted"]'}) == ["self-hosted"]


# --------------------------------------------------------------------------
# the seven column env lines carry the value form
# --------------------------------------------------------------------------
_ENV_LINE = re.compile(r"^\s+(?P<name>CI_RUNS_ON|SHORT_RUNS_ON|LONG_RUNS_ON):\s*(?P<value>.*)$")


def _env_lines() -> dict[tuple[str, str], list[str]]:
    found: dict[tuple[str, str], list[str]] = {}
    for path in _workflow_files():
        for row in path.read_text(encoding="utf-8").splitlines():
            if (m := _ENV_LINE.match(row)):
                found.setdefault((path.name, m.group("name")), []).append(m.group("value"))
    return found


def test_the_column_env_lines_are_exactly_the_seven() -> None:
    found = _env_lines()
    assert set(found) == set(ENV_LINES)
    assert all(len(values) == 1 for values in found.values()), found


@pytest.mark.parametrize("key", sorted(ENV_LINES), ids=lambda k: f"{k[0]}:{k[1]}")
def test_each_column_env_line_carries_its_classes_value(key) -> None:
    (value,) = _env_lines()[key]
    assert value == ENV_LINES[key], f"{key[0]} {key[1]}: {value!r}"


@pytest.mark.parametrize("key", sorted(ENV_LINES), ids=lambda k: f"{k[0]}:{k[1]}")
def test_each_column_env_line_renders_what_its_runner_line_renders(key) -> None:
    (value,) = _env_lines()[key]
    line = HEAVY if key[1] == "CI_RUNS_ON" else LIGHT
    for visibility in VISIBILITIES:
        for switch in SWITCHES:
            for repository in REPOSITORIES:
                kw = {"visibility": visibility, "repository": repository}
                assert render_value(value, _switch_vars(switch), **kw) == \
                    render_runs_on(line, _switch_vars(switch), **kw)


def test_the_value_form_is_the_line_less_fromjson() -> None:
    assert LIGHT_VALUE.startswith("${{ (github.event.repository.visibility == 'public' ")
    assert LIGHT_VALUE.endswith("'[\"self-hosted\",\"bureau-light\"]' }}")
    assert HEAVY_VALUE.endswith("'[\"self-hosted\",\"bureau-heavy\"]' }}")
    assert "fromJSON" not in LIGHT_VALUE and "fromJSON" not in HEAVY_VALUE


# --------------------------------------------------------------------------
# the retry rule reads the edited files as the right column (DRE-10976)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name, column", [
    ("tests.yml", "ci"),
    ("verify.yml", "ci"),
    ("reconcile.yml", "long"),
    # Mixes the two classes: `repair` HEAVY, `clear-notices` LIGHT.
    ("red-main-repair.yml", "ci"),
    # `release` HEAVY_RELEASE, `wait` and `plan` LIGHT.
    ("release-train.yml", "ci"),
    # `deploy` HEAVY_DEPLOY, `chip` LIGHT (DRE-11236).
    ("infra-deploy.yml", "ci"),
    # LIGHT_ON_DEMAND reads as LIGHT does (DRE-11189): `plan` and `diagnose`
    # beside LIGHT jobs, so `long`, never None.
    ("plan.yml", "long"),
    ("medic.yml", "long"),
])
def test_the_retry_rule_reads_the_edited_files_column(name: str, column: str) -> None:
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    assert runner_service.column_of(text) == column


@pytest.mark.parametrize("line", [HEAVY_RELEASE, HEAVY_DEPLOY],
                         ids=["heavy-release", "heavy-deploy"])
def test_the_retry_rule_reads_each_release_line_as_ci(line: str) -> None:
    """Alone, and beside LIGHT, as HEAVY_INTEL read (DRE-11236)."""
    alone = f"jobs:\n  a:\n    runs-on: {line}\n"
    mixed = alone + f"  b:\n    runs-on: {LIGHT}\n"
    assert runner_service.column_of(alone) == "ci"
    assert runner_service.column_of(mixed) == "ci"


# --------------------------------------------------------------------------
# README's runner section
# --------------------------------------------------------------------------
def _readme_runner_section() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    start = text.index("\n## The two runner classes")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else len(text)]


def test_readme_describes_the_two_classes_the_switch_and_the_public_rule() -> None:
    section = _readme_runner_section()
    for needed in ("LIGHT", "HEAVY", "LIGHT_ON_DEMAND", "HEAVY_INTEL",
                   "HEAVY_RELEASE", "HEAVY_DEPLOY", "BUREAU_RUNNER_SWITCH",
                   "github.event.repository.visibility", *NAMED_PUBLIC,
                   "tests/test_runner_order.py"):
        assert needed in section, needed
    for place in LISTS.values():
        for labels in place.values():
            assert json.dumps(labels, separators=(",", ":")) in section, labels
    # The third expression is written out whole, with the jobs that take it.
    assert LIGHT_ON_DEMAND in section
    # The two release lines are written out whole too (DRE-11236), and
    # HEAVY_INTEL is named as their reference, written by no job.
    assert f"HEAVY_RELEASE: {HEAVY_RELEASE}" in section
    assert f"HEAVY_DEPLOY: {HEAVY_DEPLOY}" in section
    assert "| heavy Intel | heavy release | heavy deploy |" in section
    assert "No job's `runs-on:` is HEAVY_INTEL itself" in section
    for name, jobs in ON_DEMAND_JOBS.items():
        for job in jobs:
            assert f"`{job}`" in section and name.removesuffix(".yml") in section, (name, job)


def test_readme_names_no_per_repository_runner_variable() -> None:
    section = _readme_runner_section()
    named = [name for name in RETIRED if name in section]
    assert not named, named
    assert "The three runner lanes" not in (ROOT / "README.md").read_text(encoding="utf-8")
