"""DRE-13620: the steps that post, file, start or say something ask `private_fix`.

Each of them runs here as the workflow spells it, beside a copy of the
pipeline's scripts whose Linear is a recorder and a `gh` that answers and
records. All the findings are made up.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")  # reconcile reads it on import

import private_finding  # noqa: E402
import private_fix as pf  # noqa: E402

SHA = "a" * 40
CONTENT = "b" * 64
RUN = "https://github.com/o/r/actions/runs/1"
WORDS = "Security fix, details in chat"
REASON = "the made-up door opens without a key"
PULL = {"title": "fix(DRE-1): something", "body": "Some words.", "head": {"ref": "agent/DRE-1-x"}}
CARD = {"title": "a card", "description": "about something", "comments": []}

GH = """#!/usr/bin/env bash
if [ "$1 $2" = "pr comment" ]; then
  while [ $# -gt 0 ]; do [ "$1" = --body-file ] && cp "$2" "$SAID/pull.md"; shift; done
  exit 0
fi
case "$*" in *vnd.github.diff*) cat "$SAID/pull.diff"; exit ;; esac
case "$2" in
  repos/*/pulls/*) [ -s "$SAID/pull.json" ] && cat "$SAID/pull.json" || exit 1 ;;
  repos/*/pulls\\?*) [ -s "$SAID/pull.json" ] && printf '[%s]' "$(cat "$SAID/pull.json")" || exit 1 ;;
esac
exit 0
"""
LINEAR = """import os, shutil, sys
if __name__ != "__main__":  # the real one's constants, and none of its calls
    import linear_real
    globals().update({k: v for k, v in vars(linear_real).items() if k.isupper()})
elif sys.argv[1] == "comment":
    body = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--body-file="))
    if os.environ.get("CARD_REFUSES"):  # as loud as a refusal can be
        print(open(body).read(), file=sys.stderr)
        sys.exit(int(os.environ["CARD_REFUSES"]))  # 0 is a card that takes no more comments
    with open(os.path.join(os.environ["SAID"], "card.md"), "a") as said:
        said.write(open(body).read())
    print(f"commented on {sys.argv[2]}")
"""
TAKE = """

def take(identifier, absent=None):
    path = os.path.join(os.environ["SAID"], "card.json")
    return json.load(open(path)) if os.path.exists(path) else None
"""


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    """The pipeline's scripts, with nothing in them that reaches a network."""
    made = tmp_path_factory.mktemp("pipeline")
    (made / "scripts").mkdir()
    for f in (ROOT / "scripts").iterdir():
        if f.suffix in (".py", ".sh"):
            shutil.copy(f, made / "scripts" / f.name)
    (made / "config").symlink_to(ROOT / "config")
    (made / "scripts" / "linear_ops.py").rename(made / "scripts" / "linear_real.py")
    (made / "scripts" / "linear_ops.py").write_text(LINEAR)
    rule = made / "scripts" / "private_fix.py"
    waits = "WAITS = (10, 20, 30, 60)"
    assert waits in rule.read_text()
    rule.write_text(rule.read_text().replace(waits, "WAITS = (0, 0, 0, 0)"))
    snapshot = made / "scripts" / "card_snapshot.py"
    text = snapshot.read_text()
    snapshot.write_text(text.replace('\nif __name__ == "__main__":', TAKE + '\n\nif __name__ == "__main__":'))
    return made


def step(workflow: str, name: str) -> dict:
    jobs = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"].values()
    [found] = [s for job in jobs for s in job.get("steps") or [] if s.get("name") == name]
    return found


class World:
    def __init__(self, tmp: Path, pipeline: Path):
        self.tmp, self.pipeline = tmp, pipeline
        self.said = tmp / "said"
        self.said.mkdir()
        (tmp / "bin").mkdir()
        (tmp / "bin" / "gh").write_text(GH)
        (tmp / "bin" / "gh").chmod(0o755)
        (tmp / ".bureau-pipeline").symlink_to(pipeline)
        self.answers(PULL, CARD)

    def answers(self, pull: dict | None, card: dict | None) -> None:
        for name, value in (("pull.json", pull), ("card.json", card)):
            path = self.said / name
            path.unlink(missing_ok=True)
            if value is not None:
                path.write_text(json.dumps(value))

    def run(self, shell: str, **env: str) -> subprocess.CompletedProcess:
        assert "${{" not in shell
        script = self.tmp / "step.sh"
        script.write_text("set -eo pipefail\n" + shell.replace("/tmp/", f"{self.tmp}/"))
        self.output = self.tmp / "output"
        self.output.write_text("")
        base = {k: v for k, v in os.environ.items() if k != pf.CASE_ENV}
        return subprocess.run(["bash", str(script)], cwd=self.tmp, capture_output=True, text=True, env={
            **base, "PATH": f"{self.tmp / 'bin'}:{base['PATH']}", "SAID": str(self.said),
            "PIPELINE_DIR": str(self.pipeline), "GITHUB_OUTPUT": str(self.output),
            "RUNNER_TEMP": str(self.tmp), "GITHUB_REPOSITORY": "o/r", "REPO": "o/r", "PR": "1",
            "CARD": "DRE-1", "RUN_URL": RUN, "BUREAU_READ": "off", **env})

    def post(self, who: str, verdict: str, *, real: bool = True, **env: str) -> tuple[bytes, bytes | None]:
        """Post one verdict; the comment on the pull request, and on the card."""
        for f in ("pull.md", "card.md"):
            (self.said / f).unlink(missing_ok=True)
        if who == "critic":
            (self.tmp / "qa-verdict.md").write_text(verdict)
            shell = (ROOT / "scripts" / "post_verdict.sh").read_text()
        else:
            (self.tmp / "verify-verdict.md").write_text(verdict)
            shell = step("verify.yml", "Post verdict or neutral status")["run"]
        done = self.run(shell, REAL=str(real).lower(), REVIEWED_SHA=SHA, CONTENT_ID=CONTENT,
                        MODEL_ID="a-model", MODEL_WHY="made up", **env)
        assert done.returncode == 0, done.stderr
        self.log = done.stdout + done.stderr
        card = self.said / "card.md"
        return (self.said / "pull.md").read_bytes(), card.read_bytes() if card.exists() else None


@pytest.fixture
def world(tmp_path, pipeline):
    return World(tmp_path, pipeline)


VERDICTS = [("critic", "APPROVE"), ("critic", "REQUEST_CHANGES cause:defect"),
            ("tester", "PASS"), ("tester", "FAIL"), ("tester", "SKIP")]


def verdict(word: str) -> str:
    return f"VERDICT: {word}\n\n## Findings\n\n- {REASON}\n\n```\n  spaces  \n```\n"


# --- the two comments ----------------------------------------------------------------


@pytest.mark.parametrize("who, word", VERDICTS)
def test_an_ordinary_pull_request_changes_in_nothing(world, who, word):
    """Both comments, byte for byte, as a workflow from before the rule posts them."""
    before = world.post(who, verdict(word))
    assert REASON.encode() in before[0] and REASON.encode() in before[1]
    for settled in ("no", "card-unread", "pull-unread"):  # an outage that is over by now
        assert world.post(who, verdict(word), PRIVATE_CASE=settled) == before


@pytest.mark.parametrize("who, word", VERDICTS)
@pytest.mark.parametrize("pull, card", [
    ({**PULL, "title": WORDS}, CARD), ({**PULL, "body": f"x\n{WORDS}"}, CARD),
    (PULL, {**CARD, "title": WORDS}), (PULL, {**CARD, "description": WORDS.upper()})])
def test_a_private_fix_gets_its_verdict_and_one_sentence(world, who, word, pull, card):
    ordinary, _ = world.post(who, verdict(word))
    world.answers(pull, card)
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="no")
    lines = comment.decode().splitlines()
    assert lines[0] == ordinary.decode().splitlines()[0]
    assert len(lines) == 5 and lines[4].startswith("Private fix.")
    assert "on the card" in lines[4]
    assert "made-up" not in comment.decode() + world.log
    assert copy.decode().startswith(private_finding.OPENING) and REASON in copy.decode()
    assert "held=" not in world.output.read_text()


@pytest.mark.parametrize("who, word", VERDICTS)
def test_the_cards_label_counts_like_the_words(world, who, word):
    world.answers(PULL, {**CARD, "labels": ["agent:engineer", pf.LABEL]})
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="no")
    assert b"Private fix." in comment and REASON.encode() not in comment
    assert REASON.encode() in copy


@pytest.mark.parametrize("who, word", VERDICTS)
@pytest.mark.parametrize("env", [{"CARD_REFUSES": "1"}, {"CARD_REFUSES": "0"}, {"CARD": ""}])
def test_a_reason_the_card_does_not_take_leaves_no_verdict(world, who, word, env):
    """No verdict, a red check, and nothing of the reason in the comment or the log."""
    world.answers({**PULL, "title": WORDS}, CARD)
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="private", **env)
    assert copy is None and b"VERDICT:" not in comment
    assert b"couldn't be written on the card" in comment
    assert "made-up" not in comment.decode() + world.log
    assert pf.mark_of(comment.decode()) == pf.CARD_UNWRITTEN
    assert "held=true" in world.output.read_text()


def test_a_long_reason_goes_up_in_parts_that_each_say_what_they_are(world, monkeypatch):
    sent = []

    def comment(argv, **_kw):
        sent.append(Path(argv[-1].split("=", 1)[1]).read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(argv, 0, "commented on DRE-1\n", "")

    monkeypatch.setattr(pf.subprocess, "run", comment)
    long = "".join(f"{n} {REASON}\n" for n in range(3000))
    assert pf.tell_card("DRE-1", long)
    assert len(sent) > 1 and all(p.startswith(private_finding.OPENING) for p in sent)
    assert all(len(p) <= pf.CARD_PART + 400 for p in sent)
    assert "".join(p.split("\n\n", 1)[1] for p in sent) == long
    assert all(REASON not in private_finding.hide({"body": p})["body"] for p in sent)


def test_the_file_for_the_card_does_not_stay_on_the_machine(monkeypatch):
    seen = []

    def comment(argv, **_kw):
        seen.append(Path(argv[-1].split("=", 1)[1]))
        assert seen[-1].exists()
        return subprocess.CompletedProcess(argv, 1, "", REASON)

    monkeypatch.setattr(pf.subprocess, "run", comment)
    assert not pf.tell_card("DRE-1", REASON) and not seen[0].exists()


def _thread(*bodies: str, login: str = "qa[bot]") -> list:
    return [{"body": b, "user": {"login": login}} for b in bodies]


@pytest.mark.parametrize("who, word", [("critic", "REQUEST_CHANGES"), ("tester", "FAIL")])
def test_nothing_merges_while_the_newest_verdict_is_one_the_card_did_not_take(world, who, word):
    world.answers({**PULL, "title": WORDS}, CARD)
    lost = world.post(who, verdict(word), PRIVATE_CASE="private", CARD_REFUSES="1")[0].decode()
    good = world.post(who, verdict("APPROVE" if who == "critic" else "PASS"), PRIVATE_CASE="private")[0].decode()
    crash = f"{lost.splitlines()[0]}\n\nThe runner died.\n"
    assert not pf.told(_thread(lost), "qa[bot]") and not pf.told([_thread(good), _thread(lost)], "qa[bot]")
    assert not pf.told(_thread(lost, crash), "qa[bot]"), "a crash says nothing about it"
    assert pf.told(_thread(lost, good), "qa[bot]") and pf.told([], "qa[bot]")
    assert pf.told(_thread(lost, login="somebody"), "qa[bot]")
    assert not pf.told([*_thread(lost), *_thread(good, login="somebody")], "qa[bot]")
    other = "tester" if who == "critic" else "critic"
    passed = world.post(other, verdict("PASS" if other == "tester" else "APPROVE"), PRIVATE_CASE="private")[0].decode()
    assert not pf.told(_thread(lost, passed), "qa[bot]"), "each check answers for itself"


@pytest.mark.parametrize("who, word", VERDICTS)
def test_what_cannot_be_read_gets_the_short_comment(world, who, word):
    world.answers(PULL, None)
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="card-unread")
    assert b"The card couldn't be read" in comment and b"Private fix" not in comment
    assert REASON.encode() not in comment and copy is None
    assert b"VERDICT:" not in comment and "held=true" in world.output.read_text()
    world.answers(None, CARD)
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="")  # the settling step failed
    assert b"The pull request couldn't be read" in comment
    assert REASON.encode() not in comment and copy is None
    assert b"VERDICT:" not in comment and "held=true" in world.output.read_text()


@pytest.mark.parametrize("who, word", VERDICTS)
@pytest.mark.parametrize("pull, card, case", [
    (PULL, None, pf.CARD_UNREAD), (None, CARD, pf.PULL_UNREAD), (None, None, pf.PULL_UNREAD)])
def test_a_card_that_cannot_be_read_at_the_end_leaves_no_verdict(world, who, word, pull, card, case):
    """It was ordinary when the check began. The label may have come since, so nothing the
    check found is shown, and no verdict stands without what it rests on."""
    world.answers(pull, card)
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="no")
    assert copy is None and b"VERDICT:" not in comment and b"could not run" in comment
    assert "made-up" not in comment.decode() + world.log
    assert pf.mark_of(comment.decode()) == case and pf.unread(comment.decode())
    said = world.output.read_text()
    assert "held=true" in said and ("held_by=card" in said or who == "tester")


@pytest.mark.parametrize("who, word", VERDICTS)
def test_a_label_that_comes_during_the_check_counts_once_the_card_can_be_read(world, who, word):
    world.answers(PULL, None)
    world.post(who, verdict(word), PRIVATE_CASE="no")
    world.answers(PULL, {**CARD, "labels": [pf.LABEL]})
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="no")
    assert b"VERDICT:" in comment and REASON.encode() not in comment and REASON.encode() in copy


@pytest.mark.parametrize("who, word", [("critic", "REQUEST_CHANGES"), ("tester", "FAIL")])
def test_a_card_that_cannot_be_read_does_not_lift_the_hold(world, who, word):
    world.answers({**PULL, "title": WORDS}, CARD)
    lost = world.post(who, verdict(word), PRIVATE_CASE="private", CARD_REFUSES="1")[0].decode()
    world.answers(None, None)
    unread = world.post(who, verdict("APPROVE" if who == "critic" else "PASS"), PRIVATE_CASE="no")[0].decode()
    assert pf.unread(unread) and not pf.told(_thread(lost, unread), "qa[bot]")
    assert pf.told(_thread(unread), "qa[bot]"), "by itself it is no verdict, like any crash"


@pytest.mark.parametrize("who, word", VERDICTS)
def test_a_failed_script_gives_the_short_comment(world, tmp_path, who, word):
    broken = tmp_path / "broken"
    shutil.copytree(world.pipeline, broken, symlinks=True)
    (broken / "scripts" / "private_fix.py").write_text("raise SystemExit(1)\n")
    (tmp_path / ".bureau-pipeline").unlink()
    (tmp_path / ".bureau-pipeline").symlink_to(broken)
    comment, copy = world.post(who, verdict(word), PRIVATE_CASE="no", PIPELINE_DIR=str(broken))
    assert REASON.encode() not in comment and b"VERDICT:" not in comment and copy is None


@pytest.mark.parametrize("who", ["critic", "tester"])
def test_a_check_that_could_not_run_keeps_its_words_and_stays_off_the_card(world, who):
    """The sweep reads the cause off it, to send the review again."""
    crash = {"real": False, "A1_OUTCOME": "crash", "A2_OUTCOME": "crash", "A2_WALL": "throttled"}
    before, _ = world.post(who, "", **crash)
    world.answers({**PULL, "title": WORDS}, CARD)
    after, copy = world.post(who, "", PRIVATE_CASE="private", **crash)
    assert after == before and copy is None


def test_a_verdict_held_by_the_evidence_gate_is_short_too(world):
    import held_verdict
    import verdict_evidence

    (world.tmp / "qa-evidence-hold.md").write_text(verdict_evidence.hold_message(
        [verdict_evidence.Defect("made-up", REASON, REASON)], verdict("REQUEST_CHANGES")))
    world.answers({**PULL, "title": WORDS}, CARD)
    comment, copy = world.post("critic", verdict("REQUEST_CHANGES"), real=False,
                               A1_EVIDENCE="defective", PRIVATE_CASE="private",
                               GITHUB_RUN_ID="12", GITHUB_RUN_ATTEMPT="1")
    assert REASON.encode() not in comment and REASON.encode() in copy
    assert held_verdict.read(comment.decode()).sha == SHA


# --- the merge gate --------------------------------------------------------------------


@pytest.mark.parametrize("critic", ["APPROVE", "REQUEST_CHANGES cause:defect"])
@pytest.mark.parametrize("tester", ["PASS", "FAIL", "SKIP", None])
@pytest.mark.parametrize("head", [SHA, "c" * 40])
def test_the_merge_gate_decides_as_it_does_for_the_full_comments(world, tmp_path, critic, tester, head):
    import merge_gate

    qa = "agent-bureau-qa-bot[bot]"

    def decided(name: str, **env: str) -> list:
        thread = [world.post(who, verdict(word), **env)[0].decode()
                  for who, word in (("critic", critic), ("tester", tester)) if word]
        return [name, merge_gate.decide(
            head_sha=head, qa_login=qa,
            comments=[{"user": {"login": qa}, "body": b, "created_at": f"2026-12-26T00:0{i}:00Z"}
                      for i, b in enumerate(thread)],
            check_runs=[{"name": "tests", "status": "completed", "conclusion": "success",
                         "check_suite": {"id": 1}, "app": {"slug": "github-actions"}}],
            head_content_id=CONTENT, compare_status="ahead")]

    full = decided("x")
    world.answers({**PULL, "title": WORDS}, CARD)
    assert decided("x", PRIVATE_CASE="private") == full


# --- the job's log ---------------------------------------------------------------------


@pytest.mark.parametrize("env, shown", [({}, True), ({"PRIVATE_CASE": "no"}, True),
                                        ({"PRIVATE_CASE": "private"}, False),
                                        ({"PRIVATE_CASE": "card-unread"}, False),
                                        ({"PRIVATE_CASE": ""}, False)])
def test_the_log_shows_the_reviews_words_only_on_an_ordinary_pull_request(monkeypatch, capsys, tmp_path, env, shown):
    import check_critic_result
    import verdict_evidence

    monkeypatch.delenv("PRIVATE_CASE", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(check_critic_result, "verdict_is_unfinished", lambda text: True)
    monkeypatch.setattr(verdict_evidence, "defects",
                        lambda text: [verdict_evidence.Defect("made-up", REASON, "what was missing")])
    f = tmp_path / "v.md"
    f.write_text(verdict("REQUEST_CHANGES"))
    check_critic_result._print_unfinished_verdict(str(f))
    assert (REASON in capsys.readouterr().out) is shown
    verdict_evidence.main(["check", str(f)])
    assert (REASON in capsys.readouterr().out) is shown


@pytest.mark.parametrize("case, shown", [(None, True), ("no", True), ("private", False),
                                         ("card-unread", False), ("", False)])
@pytest.mark.parametrize("died", [False, True])
def test_the_last_message_follows_the_answer(monkeypatch, capsys, tmp_path, case, shown, died):
    import death_receipt
    import execution_result

    monkeypatch.delenv("PRIVATE_CASE", raising=False)
    if case is not None:
        monkeypatch.setenv("PRIVATE_CASE", case)
    record = {"type": "result", "subtype": "success", "is_error": died, "result": REASON,
              "errors": [REASON], "num_turns": 9}
    ran, out = tmp_path / "ran.json", tmp_path / "receipt.json"
    ran.write_text(json.dumps([record]))
    death_receipt.main(["emit", "--execution-file", str(ran), "--out", str(out),
                        "--job-status", "failure", "--step-outcome", "success"])
    execution_result.print_failure_detail(record, "gate")
    said = out.read_text() + capsys.readouterr().out
    assert (REASON in said) is shown


def test_a_limit_is_still_named_so_the_recovery_can_read_it(monkeypatch, capsys):
    import execution_result

    monkeypatch.setenv("PRIVATE_CASE", "private")
    execution_result.print_failure_detail(
        {"is_error": True, "result": "You've hit your limit · resets 8:30pm (UTC)"}, "gate")
    assert "resets 8:30pm" in capsys.readouterr().out


@pytest.mark.parametrize("workflow, names", [
    ("qa-review.yml", ("Gate critic result (attempt 1)", "Gate critic result (attempt 2)",
                       "Post verdict or neutral status", "Keep the run's death-cause receipt")),
    ("verify.yml", ("Gate verifier result (attempt 1)", "Gate verifier result (attempt 2)",
                    "Post verdict or neutral status", "Keep the run's death-cause receipt"))])
def test_every_step_that_could_show_them_gets_the_answer(workflow, names):
    for name in names:
        assert step(workflow, name)["env"]["PRIVATE_CASE"] == "${{ steps.private.outputs.case }}"
    settles = step(workflow, "Is this a private fix?")
    assert settles["continue-on-error"] is True and settles["timeout-minutes"] == 5


@pytest.mark.parametrize("workflow, name", [
    ("agent-fix.yml", "Is this a private fix?"), ("medic.yml", "Is the failed run a private fix's?")])
def test_no_other_settling_step_can_hang_the_job(workflow, name):
    assert step(workflow, name)["timeout-minutes"] == 5


def test_the_tester_goes_red_when_its_verdict_cannot_be_shown(world, tmp_path):
    fails = step("verify.yml", "Fail when the verdict could not be shown")
    assert fails["if"] == "always() && !cancelled() && steps.post.outputs.held == 'true'"
    assert world.run(fails["run"]).returncode == 1
    world.post("tester", verdict("PASS"), PRIVATE_CASE="private")
    assert "held=" not in world.output.read_text()
    broken = tmp_path / "broken"
    shutil.copytree(world.pipeline, broken, symlinks=True)
    (broken / "scripts" / "private_fix.py").write_text("raise SystemExit(1)\n")
    (tmp_path / ".bureau-pipeline").unlink()
    (tmp_path / ".bureau-pipeline").symlink_to(broken)
    world.post("tester", verdict("PASS"), PRIVATE_CASE="no")
    assert "held=true" in world.output.read_text()


def test_the_tester_says_whose_comment_it_is(world):
    world.answers({**PULL, "title": WORDS}, CARD)
    assert "shorten --by tester " in step("verify.yml", "Post verdict or neutral status")["run"]


def test_the_command_keeps_an_accepted_row_it_finds_in_the_change(world):
    from test_proof_checker_acceptance import RECORD, acceptance

    (world.said / "pull.diff").write_text("\n".join("+" + line for line in RECORD.splitlines()))
    world.answers({**PULL, "title": WORDS, "head": {"ref": "agent/DRE-1-proof-record"}}, CARD)
    comment, _ = world.post("critic", verdict("APPROVE") + "\n" + acceptance() + "\n", PRIVATE_CASE="private")
    assert "🔎 proof-row-accepted:" in comment.decode() and "board versus the API" not in comment.decode()


#: Every step that writes a file or a summary, and which answer it uses. A new one
#: fails the test below until somebody has said which it is.
ASKS = "it gets the answer"
STOPPED = "the job has stopped by then, unless the answer is no"
NUMBERS = "the usage numbers alone, never a message"
FIXED = "fixed words, numbers and links"
AFTER = "it writes the medic's report, after the private step has replaced it"
PUBLIC = {
    "qa-review.yml": {
        "Select model": FIXED,
        "Write the shadow verdict": ASKS,
        "Upload the shadow verdict": ASKS,
        "Keep the critic's Claude usage reading": NUMBERS,
        "Upload the usage reading": NUMBERS,
        "Keep the run's death-cause receipt": ASKS,
        "Upload the death-cause receipt": ASKS},
    "verify.yml": {
        "Select model": FIXED,
        "Say how far each try came": FIXED,
        "Keep the tries' records": FIXED,
        "Write the shadow verdict": ASKS,
        "Upload the shadow verdict": ASKS,
        "Keep the run's Claude usage reading": NUMBERS,
        "Upload the usage reading": NUMBERS,
        "Keep the run's death-cause receipt": ASKS,
        "Upload the death-cause receipt": ASKS},
    "medic.yml": {
        "Select model": FIXED,
        "Has the pull request moved past the failed run?": FIXED,
        "Resume the failed run once": AFTER,
        "Keep the diagnosis off a waiting card": AFTER,
        "Keep the run's Claude usage reading": NUMBERS,
        "Upload the usage reading": NUMBERS,
        "Keep the run's death-cause receipt": ASKS,
        "Upload the death-cause receipt": ASKS},
    "agent-fix.yml": {
        "No work done (this dispatch could not act)": STOPPED,
        "Report the conflict stop": STOPPED,
        "Select model": STOPPED,
        "Keep the fix run's Claude usage reading": NUMBERS,
        "Upload the usage reading": NUMBERS,
        "Keep the run's death-cause receipt": STOPPED,
        "Upload the death-cause receipt": STOPPED,
        "Push rescue": STOPPED,
        "Upload rescued work": STOPPED},
}
#: Jobs that don't check a pull request.
OTHER_JOBS = {"agent-task.yml", "alarm-repair.yml", "groomer.yml", "model-trial.yml", "plan.yml",
              "proof-task.yml", "red-main-repair.yml", "triage-repair.yml"}


def runs_a_model(job: dict) -> bool:
    return any("claude-code-action" in str(s.get("uses", "")) for s in job.get("steps") or [])


def test_every_workflow_that_runs_a_model_is_sorted():
    found = {f.name for f in WORKFLOWS.glob("*.yml")
             if any(map(runs_a_model, (yaml.safe_load(f.read_text()).get("jobs") or {}).values()))}
    assert found == set(PUBLIC) | OTHER_JOBS


@pytest.mark.parametrize("workflow", sorted(PUBLIC))
def test_every_public_file_and_summary_is_accounted_for(workflow):
    jobs = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"].values()
    [steps] = [job["steps"] for job in jobs if runs_a_model(job)]
    uploads = [s for s in steps if "upload-artifact" in str(s.get("uses", ""))]
    paths = " ".join(str(s["with"]["path"]) for s in uploads)
    public = {s["name"]: s for s in steps
              if s in uploads or "GITHUB_STEP_SUMMARY" in str(s.get("run", ""))
              or (s.get("id") and f"steps.{s['id']}.outputs." in paths)}
    assert set(public) == set(PUBLIC[workflow])
    asked = {s.get("id") for s in steps
             if (s.get("env") or {}).get("PRIVATE_CASE") == "${{ steps.private.outputs.case }}"}
    names = [s.get("name") for s in steps]
    settles = next(i for i, s in enumerate(steps) if s.get("id") == "private")
    for name, why in PUBLIC[workflow].items():
        if why == ASKS and public[name] in uploads:
            assert any(f"steps.{i}.outputs." in public[name]["with"]["path"] for i in asked if i), name
        elif why == ASKS:
            assert public[name].get("id") in asked, name
        if why in (ASKS, AFTER, STOPPED):
            assert names.index(name) > settles, name


@pytest.mark.parametrize("workflow", ["qa-review.yml", "verify.yml"])
@pytest.mark.parametrize("case, shown", [("no", True), ("private", False), ("card-unread", False), ("", False)])
def test_a_replays_file_holds_the_review_only_on_an_ordinary_one(world, workflow, case, shown):
    word = "REQUEST_CHANGES" if workflow == "qa-review.yml" else "FAIL"
    file = world.tmp / ("qa-verdict.md" if workflow == "qa-review.yml" else "verify-verdict.md")
    file.write_text(f"VERDICT: {word}\n\n{REASON}\n")
    done = world.run(step(workflow, "Write the shadow verdict")["run"], PRIVATE_CASE=case, REAL="true",
                     REPLAY_PR="1", REPLAY_SHA=SHA, SHA=SHA, MODEL="a-model", IN_SCOPE="true",
                     VERDICT_FILE=str(file), GITHUB_SERVER_URL="https://github.com", GITHUB_RUN_ID="1")
    assert done.returncode == 0, done.stderr
    [text] = world.tmp.glob("shadow-verdict/*.md")
    assert (REASON in text.read_text()) is shown
    [record] = world.tmp.glob("shadow-verdict/*.json")
    assert json.loads(record.read_text())["verdict"] == word  # the replay still counts
    assert REASON not in record.read_text() + done.stdout + done.stderr


@pytest.mark.parametrize("workflow", ["qa-review.yml", "verify.yml", "agent-fix.yml"])
@pytest.mark.parametrize("pull, want", [(PULL, "case=no\n"), ({**PULL, "title": WORDS}, "case=private\n")])
def test_the_settling_step_says_which_it_is(world, workflow, pull, want):
    world.answers(pull, CARD)
    done = world.run(step(workflow, "Is this a private fix?")["run"], PR_NUMBER="1", STARTED_BY="")
    assert done.returncode == 0, done.stderr
    assert world.output.read_text() == want
    assert WORDS not in done.stdout + done.stderr


# --- the fixer, the follow-up card and the sweep --------------------------------------------


def test_the_fixer_starts_only_when_it_is_told_no():
    steps = yaml.safe_load((WORKFLOWS / "agent-fix.yml").read_text())["jobs"]["fix"]["steps"]
    names = [s.get("name") for s in steps]
    asks = names.index("Is this a private fix?")
    for later in ("Decide a comment-triggered start", "Resolve PR, mode, and attempt budget"):
        assert names.index(later) > asks
        assert "steps.private.outputs.case == 'no'" in steps[names.index(later)]["if"]
    said = [s for s in steps[:asks] if "comment" in str(s.get("run", ""))]
    assert said == []


def test_the_fixer_does_not_start_on_a_comment_without_findings(world):
    short = pf.shorten(f"🔎 QA Critic — VERDICT: REQUEST_CHANGES @{SHA}\n\n{REASON}", pf.CARD_UNREAD, RUN)
    world.run(step("agent-fix.yml", "Is this a private fix?")["run"], PR_NUMBER="1", STARTED_BY=short)
    assert world.output.read_text() == ""


@pytest.mark.parametrize("title, comment, card, unreviewed, code", [
    (WORDS, None, None, False, 0), (WORDS, None, None, True, 0),  # the pull request says it
    ("fix: x", None, WORDS, False, 0), ("fix: x", None, WORDS, True, 0),  # only the card does
    ("fix: x", "private", None, False, 0),  # the reviewer knew, and the card can't be read now
    ("fix: x", "card-unread", "an ordinary card", False, 0)])  # no findings to file
@pytest.mark.parametrize("word", ["REQUEST_CHANGES", "APPROVE"])
def test_a_follow_up_card_never_holds_a_finding(monkeypatch, capsys, title, comment, card, unreviewed, code, word):
    """After a merge, a red review files one card for a person, with fixed words."""
    import review_follow_up as rf

    qa = rf.DEFAULT_QA_LOGIN
    body = "" if unreviewed else f"🔎 QA Critic — VERDICT: {word} @{SHA}\n\n{REASON}"
    if comment:
        body = pf.shorten(body, comment, RUN)
    monkeypatch.setattr(rf, "read_pr", lambda repo, pr: {
        "number": 1, "url": "u", "state": "MERGED", "mergedAt": "2026-12-26T00:00:00Z",
        "mergeCommit": {"oid": "d" * 40}, "headRefName": "agent/DRE-1-x", "headRefOid": SHA,
        "baseRefName": "main", "title": title, "body": "text"})
    monkeypatch.setattr(rf, "read_comments", lambda repo, pr: [
        {"id": 1, "user": {"login": qa}, "body": body, "created_at": "2026-12-26T00:00:00Z"}] if body else [])
    monkeypatch.setattr(pf, "read_card", lambda c: card and {"title": card, "description": ""})
    filed, said = [], []
    monkeypatch.setattr(rf.linear_ops, "find_open", lambda named: filed[0][0] if filed else None)
    monkeypatch.setattr(rf.linear_ops, "create_card", lambda named, text, **how: (
        filed.append((named, text, how)) or {"identifier": "DRE-9", "url": "https://linear.app/DRE-9"}))
    monkeypatch.setattr(rf, "post", lambda repo, pr, detail, act=rf.ACT: said.append(detail))
    for _ in range(2):  # and one card only, however often it is asked
        assert rf.file("dreadnought-foundry/agent-bureau", "1", qa_login=qa, unreviewed=unreviewed) == code
    red = word == "REQUEST_CHANGES" or unreviewed
    assert len(filed) == (1 if red else 0) and bool(said) is red
    assert REASON not in capsys.readouterr().out + repr(filed) + repr(said)
    if red:
        assert ("review never finished" if unreviewed else "A person reads") in filed[0][1]
        assert ("never finished" if unreviewed else "asked for changes") in said[0]
        # The title and the text say the same: without a review there is none to read.
        assert ("a person reviews #1 after" if unreviewed else "a person reads the review of #1") in filed[0][0]
        assert rf.ROLE_LABEL not in filed[0][2]["labels"]
        assert {"needs-human", "no-code"} <= set(filed[0][2]["labels"])


def test_polish_of_an_approved_change_asks_no_person(monkeypatch, capsys):
    """The one case with nothing red: a sorted review that approved."""
    import review_follow_up as rf

    monkeypatch.setattr(rf, "read_pr", lambda repo, pr: {
        "number": 1, "url": "u", "state": "MERGED", "mergedAt": "2026-12-26T00:00:00Z",
        "mergeCommit": {"oid": "d" * 40}, "headRefName": "agent/DRE-1-x", "headRefOid": SHA,
        "baseRefName": "main", "title": WORDS, "body": "text"})
    monkeypatch.setattr(pf, "read_card", lambda c: {"title": WORDS, "description": ""})
    monkeypatch.setattr(rf, "read_comments", lambda repo, pr: [])
    verdict = {"body": f"🔎 QA Critic — VERDICT: APPROVE @{SHA}"}
    monkeypatch.setattr(rf, "split_of", lambda *a: (verdict, "", f"- {REASON}"))
    monkeypatch.setattr(rf.linear_ops, "find_open", lambda named: pytest.fail("a card was looked for"))
    monkeypatch.setattr(rf.linear_ops, "create_card", lambda *a, **k: pytest.fail("a card was filed"))
    monkeypatch.setattr(rf, "post", lambda *a, **k: pytest.fail("a comment was posted"))
    assert rf.file("dreadnought-foundry/agent-bureau", "1", qa_login=rf.DEFAULT_QA_LOGIN,
                   unreviewed=False) == 0
    out = capsys.readouterr().out
    assert "no red review waits on it" in out and REASON not in out


def test_every_card_the_follow_up_writes_is_behind_the_question():
    text = (ROOT / "scripts" / "review_follow_up.py").read_text()
    for name in ("def file_split(", "def file("):
        body = text.split(name, 1)[1].split("\ndef ", 1)[0]
        assert 0 < body.index("kept_back(") < body.index("create_card(")


@pytest.mark.parametrize("case, word, conflict, now, blocked, asks", [
    ("private", "REQUEST_CHANGES", False, None, True, True), ("private", "REQUEST_CHANGES", True, None, True, True),
    ("private", "APPROVE", False, None, True, True), ("private", "APPROVE", True, None, True, True),
    ("card-missing", "APPROVE", False, None, True, True),
    ("card-unread", "REQUEST_CHANGES", False, None, True, False),  # its review runs again first
    # An approval, or a conflict, is worked on once it can be read who may do it.
    ("card-unread", "REQUEST_CHANGES", True, "no", False, False), ("card-unread", "APPROVE", False, "no", False, False),
    ("pull-unread", "APPROVE", True, "private", True, True), ("card-unread", "APPROVE", False, "card-unread", True, False),
    (None, "REQUEST_CHANGES", False, None, False, False), (None, "APPROVE", True, None, False, False)])
def test_the_sweep_sends_no_fixer(monkeypatch, case, word, conflict, now, blocked, asks):
    import reconcile

    def ask(repo, pr):
        assert now is not None, "nobody needs that read"
        return now

    full = f"🔎 QA Critic — VERDICT: {word} @{SHA}\n\n{REASON}"
    monkeypatch.setattr(reconcile, "critic_comment_bodies",
                        lambda pr: ["older", pf.shorten(full, case, RUN) if case else full])
    monkeypatch.setattr(reconcile, "card_parked_for_human", lambda card: False)
    monkeypatch.setattr(pf, "case_of", ask)
    asked: list = []
    monkeypatch.setattr(reconcile, "_ask_a_person", asked.append)
    pr = {"number": 1, "headRefName": "agent/DRE-1-x", "comments": [],
          "mergeStateStatus": "DIRTY" if conflict else "BEHIND"}
    assert reconcile.fix_dispatch_blocked(pr) is blocked
    assert bool(asked) is asks
    # A refresh brings `main` in and sends no agent, so it asks nobody and waits for nothing.
    asked.clear()
    monkeypatch.setattr(pf, "case_of", lambda *a: pytest.fail("nobody needs that read"))
    assert reconcile.fix_dispatch_blocked(pr, refresh=True) is False and asked == []


# --- the medic ---------------------------------------------------------------------------------


MEDIC = "Is the failed run a private fix's?"


def medic(world, *, event="pull_request", branch="agent/DRE-1-x", target="DRE-1", question=True,
          workflow="Pipeline Tests", title="", dies=False):
    files = {n: world.pipeline / n for n in
             ("medic-report.md", "medic-question.json", "medic-question-choices.json")}
    for f in files.values():
        f.write_text(json.dumps({"finding": REASON}))
    shell = step("medic.yml", MEDIC)["run"]
    if dies:  # killed while it reads, as at a time limit
        assert "python3 scripts/private_fix.py" in shell
        shell = shell.replace("python3 scripts/private_fix.py", "kill -9 $$; false")
    done = world.run(shell, TRIGGER_EVENT=event, HEAD_BRANCH=branch,
                     DEFAULT_BRANCH="main", HEAD_SHA=SHA, TARGET=target, FAILED_WORKFLOW=workflow,
                     RUN_TITLE=title)
    assert dies or done.returncode == 0, done.stderr
    left = "".join(f.read_text() for f in files.values() if f.exists())
    for f in files.values():
        f.unlink(missing_ok=True)
    return left, done.stdout + done.stderr


def test_the_medic_says_fixed_words_on_a_private_fix(world):
    world.answers({**PULL, "title": WORDS}, CARD)
    left, log = medic(world)
    assert REASON not in left + log and "Private fix." in left and RUN in left


def test_the_medic_keeps_its_words_on_an_ordinary_one(world):
    left, _ = medic(world)
    assert left == json.dumps({"finding": REASON}) * 3


@pytest.mark.parametrize("workflow, shown", [("QA Review", False), ("Agent Task", True)])
def test_the_medic_says_fixed_words_about_a_check_nobody_named_a_pull_request_for(world, workflow, shown):
    left, log = medic(world, event="workflow_dispatch", branch="main", target="", workflow=workflow)
    assert (REASON in left) is shown and REASON not in log


def test_the_medic_keeps_its_words_when_the_title_names_an_ordinary_one(world):
    left, _ = medic(world, event="workflow_dispatch", branch="main", target="",
                    workflow="Agent Fix", title="Agent Fix #1")
    assert left == json.dumps({"finding": REASON}) * 3
    env = step("medic.yml", MEDIC)["env"]
    assert env["RUN_TITLE"] == "${{ github.event.workflow_run.display_title }}"


@pytest.mark.parametrize("stub, workflow", [("self-agent-fix.yml", "Agent Fix"), ("pr-review.yml", "QA Review")])
def test_the_calling_file_names_each_run_for_its_pull_request(stub, workflow):
    calling = yaml.safe_load((WORKFLOWS / stub).read_text())
    assert calling["name"] == workflow and calling["run-name"].startswith(f"{workflow} #${{{{")
    assert calling["run-name"].endswith("inputs.pr_number }}")


def test_a_stopped_medic_leaves_the_fixed_words(world):
    left, _ = medic(world, dies=True)
    assert REASON not in left and RUN in left
    asks = step("medic.yml", MEDIC)
    assert asks["timeout-minutes"] == 5 and asks["continue-on-error"] is True


@pytest.mark.parametrize("pull, want", [(PULL, "case=no\n"), ({**PULL, "title": WORDS}, "case=private\n")])
@pytest.mark.parametrize("wrote", [True, False])
def test_the_medics_own_receipt_gets_the_answer(world, pull, want, wrote):
    world.answers(pull, CARD)
    report = world.pipeline / "medic-report.md"
    if wrote:
        report.write_text(REASON)
    done = world.run(step("medic.yml", MEDIC)["run"], TRIGGER_EVENT="pull_request", HEAD_SHA=SHA,
                     HEAD_BRANCH="agent/DRE-1-x", DEFAULT_BRANCH="main", TARGET="", FAILED_WORKFLOW="Verify", RUN_TITLE="")
    assert done.returncode == 0, done.stderr
    assert world.output.read_text() == want
    assert report.exists() is wrote  # no report stays no report
    for left in world.pipeline.glob("medic-*"):
        left.unlink()
    receipt = step("medic.yml", "Keep the run's death-cause receipt")
    assert receipt["env"]["PRIVATE_CASE"] == "${{ steps.private.outputs.case }}"


def test_the_medic_asks_before_it_writes_anything():
    steps = yaml.safe_load((WORKFLOWS / "medic.yml").read_text())["jobs"]["diagnose"]["steps"]
    names = [s.get("name") for s in steps]
    asks = names.index(MEDIC)
    writers = [i for i, s in enumerate(steps) if i > names.index("Diagnosis agent")
               and "medic-report.md" in str(s.get("run", "")) and s.get("name") != MEDIC]
    # The verdict step only looks whether a report is there.
    assert [names[i] for i in writers if i < asks] == ["Read the diagnosis verdict"]
    assert len(writers) > 3
