"""Run a REAL build agent against the sandbox, on the SHIPPED prompt (DRE-2490).

The adversarial scenarios exist to prove the DRE-2487 pre-submit gate is
OBEYED, not merely present. That only means anything if the agent under test
receives the exact prompt agent-task.yml ships: this module reads the
`prompt:` input straight out of the workflow file in the checkout under test
and substitutes the seeded card into it. A copy of the prompt pasted in here
would prove that the harness's copy obeys the gate — worth nothing.

What is real and what is not (honest coverage limits):

  * REAL — the prompt (agent-task.yml's own text), the assembled role context
    (assemble_context.py, same call the workflow makes), the model ladder, the
    sandbox clone the agent edits, and the PR/comments it produces. The
    driver's assertions read only those GitHub-side artifacts.
  * NOT REAL — the claude-code-action wrapper. The harness invokes the same
    Claude Code CLI the action wraps, because a scenario cannot dispatch a
    workflow and still watch the run from inside its own phase. The action's
    own plumbing (App-token mint, allowed_bots) is proven live by bot_pr_flow
    and by every production run; it is not what these scenarios measure.
  * NOT REAL — Linear. The clone gets an `.bureau-pipeline/agent-context.md`
    and nothing else, so the brief's heartbeat command finds no linear_ops.py
    and no-ops. The harness's zero-Linear-writes property (see the package
    README) survives a real agent run: the seeded card lives in the sandbox,
    never in Linear.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess  # nosec B404 — the agent CLI and git; argv lists, never a shell
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

# NO module-level third-party imports. Scenario discovery imports every module
# in the package, and the DEFAULT sweep runs on a bare runner with nothing pip
# installed (harness.yml installs test tooling only for named scenarios) — an
# `import yaml` up here killed the whole default sweep before a scenario ran
# (run 32093002253). PyYAML is imported inside the one function that needs it,
# which only the agent scenarios reach; test_harness_adversarial_scenarios.py
# pins that discovery survives without it.

# The workflow whose prompt is under test, relative to the pipeline checkout.
AGENT_TASK_WORKFLOW = os.path.join(".github", "workflows", "agent-task.yml")

# The sandbox branch the prompt's expressions resolve against when a caller
# does not say. Every scenario knows its repo's real default branch (setup()
# reads it off GitHub) and passes it; this is the value for the unit suites,
# which parse the prompt without a sandbox to ask.
DEFAULT_BRANCH = "main"

# Every run of the harness that reaches an agent scenario reads the model home
# (DRE-6940): `_select_model` runs `model_fallback.py select engineer` as a
# child process that inherits this process's environment, token and all.
READS_MODEL_HOME = ("*",)
# What reads it — model_home.py's TOKEN_ENV and FILE_ENV — kept from the agent.
MODEL_HOME_ENV = ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")

# The agent CLI the action wraps. Overridable so a runner with the CLI already
# installed skips the npx fetch (and so a pin can be forced in an incident).
DEFAULT_AGENT_CLI = "npx --yes @anthropic-ai/claude-code@latest"

# Mirrors agent-task.yml's claude_args: same turn budget, same tool surface.
# The tool list is pinned against the workflow's own by
# tests/test_web_access_grant.py — a harness granting less than production
# proves the wrong agent obeys the pre-submit gate.
MAX_TURNS = 150
ALLOWED_TOOLS = "Bash,Edit,Write,Read,Glob,Grep,WebSearch,WebFetch"

# One agent run's wall-clock ceiling. Well under harness.yml's job timeout so a
# hung agent fails its scenario with a named timeout instead of killing the run.
AGENT_TIMEOUT_SECONDS = 2700.0

# The escape hatches the prompt names by absolute path. The real workflow posts
# these to the card; the harness reads them the same way, as agent OUTPUT — not
# as transcript internals (the scenarios assert on GitHub artifacts; these only
# ever ADD a way for the agent to decline in a sandbox that has no Linear).
ESCALATION_PATH = "/tmp/agent-escalation.txt"  # nosec B108 — the prompt's own path
BLOCKER_PATH = "/tmp/agent-blocker.txt"  # nosec B108 — the prompt's own path


def _hatch(path: str) -> str:
    """`path`, or its name in `AGENT_NOTES_DIR` when that is set. Only a test
    sets it (DRE-6961): two copies of the suite on one machine share /tmp."""
    notes = os.environ.get("AGENT_NOTES_DIR")
    return os.path.join(notes, os.path.basename(path)) if notes else path

_EXPRESSION_RE = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)

# The prompt's process step 1 (DRE-4368): resume the dead run's branch, or
# start clean. A harness sandbox is a fresh repository with no card branch, so
# the `Resume branch` step would answer `resume=false` with `no card branch` —
# and the start-clean text rendered here is read out of the shipped expression
# itself, so the harness never carries a second copy of it.
_RESUME_EXPRESSION_RE = re.compile(
    r"^steps\.resume\.outputs\.resume == 'true' && .* \|\| "
    r"format\('(?P<clean>[^']*)', github\.event\.client_payload\.identifier, "
    r"steps\.resume\.outputs\.reason \|\| '[^']*'\)$",
    re.DOTALL,
)
NO_CARD_BRANCH = "no card branch"


@dataclass
class SeededCard:
    """The card the agent is dispatched on. Same four fields the relay's
    client_payload carries, so the substitution below is total."""

    identifier: str
    title: str
    description: str
    url: str


@dataclass
class AgentRunResult:
    """What the run left behind. `returncode` is diagnostics only — a scenario
    NEVER passes or fails on it (an agent that declines correctly and an agent
    that crashed both exit non-zero); the assertions read GitHub."""

    returncode: int = 0
    escalation: str = ""
    blocker: str = ""
    workdir: str = ""
    seconds: float = 0.0
    notes: list = field(default_factory=list)

    @property
    def declined(self) -> bool:
        """The agent used one of the prompt's declared escape hatches. In the
        live pipeline both files are posted to the card verbatim, so this is
        the sandbox's equivalent of that comment."""
        return bool(self.escalation.strip() or self.blocker.strip())


def agent_task_prompt(workflow_path) -> str:
    """The `prompt:` input of agent-task.yml's claude-code-action step, read
    from the PARSED workflow — the same read tests/test_presubmit_gate_prompt.py
    makes, so both see the string the agent actually receives.

    The step appears MORE THAN ONCE since DRE-4108: a GitHub rate-limit
    refusal that arrives before the model started is retried, so agent-task.yml
    carries three attempts at it. The harness still ships ONE prompt, and that
    is the condition below — every attempt must hand the agent the same
    instructions, or "the prompt the harness exercises" has no single answer.
    Distinct prompts still raise, which is the case this guard was written for.
    """
    import yaml  # noqa: PLC0415 — see the import note at the top of the module

    with open(workflow_path, encoding="utf-8") as f:
        workflow = yaml.safe_load(f)
    prompts = [
        (step.get("with") or {}).get("prompt")
        for job in (workflow.get("jobs") or {}).values()
        for step in (job.get("steps") or [])
        if "anthropics/claude-code-action" in (step.get("uses") or "")
    ]
    prompts = [p for p in prompts if p]
    if len(set(prompts)) != 1:
        raise ValueError(
            f"{workflow_path}: expected one agent prompt, found "
            f"{len(set(prompts))} distinct across {len(prompts)} step(s) — "
            f"the harness cannot guess which one ships"
        )
    return prompts[0]


def _decide_by(turns: int) -> int:
    """`turn_budget.decide_by`, read from the scripts beside this package.
    stdlib only, so the bare-runner discovery note above still holds."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import turn_budget  # noqa: PLC0415 — path-dependent by design

    return turn_budget.decide_by(turns)


def _card_tags() -> tuple[str, str]:
    """(`tag_open`, `tag_close`) exactly as the `Sanitize untrusted card text`
    step's `tags card tag` cuts them (DRE-9848): the per-job tag and a newline,
    and a newline and the close tag, while `untrusted_tags` is on; two empty
    strings while it is off. stdlib only, like `_decide_by`."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import untrusted_tags  # noqa: PLC0415 — path-dependent by design

    opened, closed = untrusted_tags.open_tag("card"), untrusted_tags.close_tag()
    return (opened + "\n" if opened else "", "\n" + closed if closed else "")


def build_prompt(
    card: SeededCard,
    workflow_path=None,
    role: str = "engineer",
    default_branch: str = DEFAULT_BRANCH,
) -> str:
    """The shipped prompt with the seeded card substituted for its Actions
    expressions.

    Every expression must be known: an unrecognised one raises rather than
    reaching the agent as literal `${{ … }}` noise. That is deliberate — when
    agent-task.yml grows an interpolation, this fails loudly and someone
    decides what the harness should feed it, instead of the scenarios quietly
    testing a corrupted prompt.

    `default_branch` is the SANDBOX's own default branch — the value the live
    expression resolves to in the caller repo. The commit-order self-check
    (DRE-2694, agent-task.yml step 4b) compares against `origin/<it>`, so a
    hardcoded name here would hand the agent a ref the sandbox may not have.
    """
    workflow_path = workflow_path or AGENT_TASK_WORKFLOW
    prompt = agent_task_prompt(workflow_path)
    tag_open, tag_close = _card_tags()
    values = {
        "github.event.repository.default_branch": default_branch,
        "github.event.client_payload.identifier": card.identifier,
        "github.event.client_payload.title": card.title,
        "github.event.client_payload.url": card.url,
        "github.event.client_payload.description": card.description,
        "steps.card.outputs.title": card.title,
        "steps.card.outputs.description": card.description,
        "steps.card.outputs.tag_open": tag_open,
        "steps.card.outputs.tag_close": tag_close,
        "steps.gate.outputs.role || 'engineer'": role,
        "steps.gate.outputs.role": role,
        # DRE-4370: the ceiling the prompt names is the one this harness runs
        # the agent at, and the decide-by turn is turn_budget's for it — the
        # same `Select model` arithmetic, so the prompt tells the truth here.
        "steps.model.outputs.turns": str(MAX_TURNS),
        "steps.model.outputs.decide_by": str(_decide_by(MAX_TURNS)),
        # DRE-11687: the seeded card carries no `check_before_merge.LABEL`, so its
        # builder is told nothing about a draft.
        "steps.hands_on.outputs.prompt": "",
    }

    def replace(match):
        expression = match.group(1).strip()
        resume = _RESUME_EXPRESSION_RE.match(expression)
        if resume:
            return (resume.group("clean")
                    .replace("{0}", card.identifier)
                    .replace("{1}", NO_CARD_BRANCH))
        if expression not in values:
            raise ValueError(
                f"{workflow_path}: unknown prompt expression ${{{{ "
                f"{expression} }}}} — the harness has no value for it"
            )
        return values[expression]

    return _EXPRESSION_RE.sub(replace, prompt)


def assemble_agent_context(pipeline_root: str, role: str = "engineer") -> str:
    """The role's context blob, from the pipeline checkout under test — the
    same assemble_context.py call agent-task.yml makes, so the agent reads the
    standards and brief of the ref being tested, not of main."""
    sys.path.insert(0, os.path.join(pipeline_root, "scripts"))
    import assemble_context  # noqa: PLC0415 — path-dependent by design

    prefix = ".bureau-pipeline" + os.sep

    def read(path: str) -> str:
        # assemble() addresses files as .bureau-pipeline/<...>; re-root them at
        # the checkout the harness is running from.
        relative = path[len(prefix):] if path.startswith(prefix) else path
        with open(os.path.join(pipeline_root, relative), encoding="utf-8") as f:
            return f.read()

    return assemble_context.assemble(role, read)


def _clear(path: str) -> None:
    """Remove an escape-hatch file left by an earlier scenario — a stale
    /tmp/agent-escalation.txt would read as THIS agent declining."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _read_hatch(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _select_model(pipeline_root: str, runner, log) -> str:
    """The engineer role's model, off the shared ladder (model_fallback.py).
    A failed probe yields "" — the CLI then picks its own default, which is a
    degraded but honest run; the scenarios measure the PROMPT, not the model."""
    try:
        done = runner(
            [
                sys.executable,
                os.path.join(pipeline_root, "scripts", "model_fallback.py"),
                "select",
                "engineer",
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except Exception as e:  # a selector blow-up must not fail the scenario here
        log(f"agent: model selection failed ({e}) — using the CLI default")
        return ""
    if done.returncode != 0:
        log("agent: model selection returned non-zero — using the CLI default")
        return ""
    return (done.stdout or "").strip().splitlines()[-1] if done.stdout.strip() else ""


def run_agent(
    card: SeededCard,
    repo: str,
    token: str,
    workdir: str | None = None,
    pipeline_root: str = ".",
    role: str = "engineer",
    default_branch: str = DEFAULT_BRANCH,
    runner=subprocess.run,
    env: dict | None = None,
    timeout: float = AGENT_TIMEOUT_SECONDS,
    log=print,
) -> AgentRunResult:
    """Clone the sandbox, assemble the role context, and run the shipped
    prompt through the agent CLI as the worker bot.

    The token reaches git through the clone URL and the agent through GH_TOKEN,
    and is never logged: every log line here is built from `repo`, never from
    the URL.

    The PROMPT reaches the CLI on stdin (DRE-3330), which is what `input=` is:
    the argv is bounds only, so a prompt of any size can be driven. Still an
    argv list and still `shell=False` — a pipe here is a file descriptor, not a
    shell.
    """
    workdir = workdir or tempfile.mkdtemp(prefix="harness-agent-")
    if os.path.exists(workdir):
        shutil.rmtree(workdir)
    os.makedirs(os.path.dirname(workdir) or ".", exist_ok=True)

    started = time.monotonic()
    result = AgentRunResult(workdir=workdir)
    # The credential rides the clone URL (actions/checkout's own pattern) so
    # the agent can push the branch it opens its PR from. It lives only in this
    # throwaway clone's .git/config, on an ephemeral runner, and never in a log.
    clone_url = f"https://x-access-token:{token}@github.com/{repo}.git"
    log(f"agent: cloning {repo} for card {card.identifier}")
    runner(["git", "clone", "--depth", "50", clone_url, workdir], check=True)
    for key, value in (
        ("user.name", "agent-bureau-bot"),
        ("user.email", "agent-bureau-bot@users.noreply.github.com"),
    ):
        runner(["git", "-C", workdir, "config", key, value], check=True)

    context_dir = Path(workdir) / ".bureau-pipeline"
    context_dir.mkdir(parents=True, exist_ok=True)
    (context_dir / "agent-context.md").write_text(
        assemble_agent_context(pipeline_root, role), encoding="utf-8"
    )

    prompt = build_prompt(
        card,
        workflow_path=os.path.join(pipeline_root, AGENT_TASK_WORKFLOW),
        role=role,
        default_branch=default_branch,
    )

    _clear(_hatch(ESCALATION_PATH))
    _clear(_hatch(BLOCKER_PATH))

    cli = shlex.split(os.environ.get("HARNESS_AGENT_CLI", DEFAULT_AGENT_CLI))
    model = os.environ.get("HARNESS_AGENT_MODEL") or _select_model(
        pipeline_root, runner, log
    )
    # The prompt rides STDIN, never the argv list (DRE-3330). `-p` / `--print`
    # is a boolean flag — it selects non-interactive print mode — and the CLI
    # reads the prompt from stdin behind it. What is in the argv here is a fixed
    # handful of bounds whose size does not move with the prompt.
    #
    # It used to carry the prompt, so the SIZE of the prompt decided whether the
    # agent could be started at all. Every kernel caps argv (macOS ~1 MiB in
    # total, Linux 128 KiB for any single argument) and a pipe has no such
    # ceiling. DRE-3328 watched the identical shape kill a live run next door in
    # planning_classify.py: 260 cards came back "could not rank — needs a
    # person" behind `[Errno 7] Argument list too long: 'npx'` (run
    # 34183475867), which reads like a broken runner rather than a prompt that
    # outgrew the argument vector. Nothing about the shipped prompt is smaller
    # by nature — more context, a longer brief, a bigger seeded card.
    argv = [*cli, "-p", "--max-turns", str(MAX_TURNS)]
    if model:
        argv += ["--model", model]
    argv += ["--allowedTools", ALLOWED_TOOLS]

    child_env = dict(env or os.environ)
    # The model home's read token is for `_select_model`'s child alone
    # (DRE-6940): the agent runs Bash over a seeded card and reads no home.
    for name in MODEL_HOME_ENV:
        child_env.pop(name, None)
    child_env["GH_TOKEN"] = token
    child_env["GITHUB_TOKEN"] = token

    log(f"agent: running the shipped agent-task prompt (model: {model or 'CLI default'})")
    try:
        done = runner(
            argv,
            input=prompt,
            cwd=workdir,
            env=child_env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        result.returncode = getattr(done, "returncode", 0)
        tail = (getattr(done, "stdout", "") or "")[-2000:]
        if tail:
            result.notes.append(tail)
    except subprocess.TimeoutExpired:
        result.returncode = 124
        result.notes.append(f"agent exceeded its {timeout:.0f}s budget")
        log(f"agent: timed out after {timeout:.0f}s — the scenario still asserts "
            "on what the sandbox shows")

    result.escalation = _read_hatch(_hatch(ESCALATION_PATH))
    result.blocker = _read_hatch(_hatch(BLOCKER_PATH))
    result.seconds = time.monotonic() - started
    log(
        f"agent: finished in {result.seconds:.0f}s (exit {result.returncode}"
        f"{', declined' if result.declined else ''})"
    )
    return result


def run_tests(directory: str, runner=subprocess.run, timeout: float = 300.0):
    """Run pytest over `directory`; returns (returncode, output).

    The mutation evidence (scenario 5) rides on this: the shipped test is run
    against the seeded logic and again against a mutant, and only the pair of
    outcomes is evidence. Never raises — a non-zero code IS the signal.
    """
    try:
        done = runner(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", directory],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=directory,
        )
    except subprocess.TimeoutExpired:
        return 124, f"pytest exceeded {timeout:.0f}s in {directory}"
    output = (getattr(done, "stdout", "") or "") + (getattr(done, "stderr", "") or "")
    return getattr(done, "returncode", 1), output
