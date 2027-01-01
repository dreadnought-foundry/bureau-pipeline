# A local run of the released commit — `.github/bureau/proof-local.json`

A proof card's on-screen step is written as two observations (`briefs/planner.md`):
the request it makes, observed live, and its screen, observed in a browser on
a local run of the released commit. That second half needs the repo to say
three things nothing in the pipeline can guess:

- how the checked-out commit is served locally,
- which release surface decides what "the released commit" is,
- which page a `Local screen:` criterion opens.

The repo says them in `.github/bureau/proof-local.json`, beside the
`setup.sh` and `release.json` the proof workflow already reads from that
directory. `scripts/proof_local.py` is the file's one reader (DRE-6024). A
repo with no file is a normal answer — most repos have no on-screen steps. When
a card there does have a `Local screen:` criterion, its row stays
`Not observed.` and the run ends red — see
[When no app was started](#when-no-app-was-started).

This page is the contract. The browser runtime and the workflow steps that act
on it are the sibling cards' work: DRE-6025's `scripts/proof_browser.py`
serves the released commit and installs the browser (Playwright, in a virtual
environment of its own) — see [Standing the run up](#standing-the-run-up) —
DRE-6047's `scripts/proof_session.py` signs in and opens the pages, and
DRE-6027 adds the `proof-task.yml` steps that call them. The reader itself
starts no process and opens no browser.

## The schema

```json
{
  "surface": "<a key of .github/bureau/release.json's surfaces>",
  "node_dir": "<dir inside the released worktree naming the node version; optional>",
  "python_dir": "<dir inside the released worktree whose .python-version names the Python; optional>",
  "setup": "<shell command run once in the released worktree before start; optional>",
  "start": "<shell command that serves the app from the released worktree, kept running>",
  "ready_url": "http://127.0.0.1:<port>/<path>",
  "ready_timeout_seconds": 180,
  "pages": {"<key>": "/<path>"},
  "login": {
    "command": "<shell command, run from the root of the default-branch checkout>",
    "form": {"username": "<css selector>", "password": "<css selector>", "submit": "<css selector>"}
  }
}
```

`login` is one of two kinds. The one above, `form`, fills a username and
password form. The other, `session`, fills no form: it plants a session the
command obtained into the browser ([The `session` kind](#the-session-kind)):

```json
"login": {
  "command": "<shell command, run from the root of the default-branch checkout>",
  "session": {
    "local_storage": [{"key": "<localStorage key>", "from": "<field>"}],
    "cookies": [{"name": "<cookie name>", "from": "<field>"}]
  }
}
```

`surface`, `start`, `ready_url` and `pages` are required; `node_dir`,
`python_dir`, `setup`, `ready_timeout_seconds` and `login` are optional. Any other key is refused, so a
typo is named rather than ignored.

| Key | Rule | What the proof run does with it |
| --- | --- | --- |
| `surface` | A key of `release_train.surfaces()` over the repo's `.github/bureau/release.json`. | Resolves the released commit: the newest tag across the surface's `tag_series`. |
| `node_dir` | A directory inside the released worktree — relative, no `..`. | The workflow installs the node version that directory's `.nvmrc`, `.node-version` or `package.json` `engines` names. |
| `python_dir` | A directory inside the released worktree — relative, no `..`, refused in `node_dir`'s words. Its `.python-version` names the version: major.minor, digits and dots, an optional trailing `.x`. | The workflow installs that Python and `setup` and `start` find it on PATH as `python<major>.<minor>` — see [The declared Python](#the-declared-python). |
| `setup` | A one-line shell command. | Runs once in the released worktree before `start` — a dependency install, say. |
| `start` | A one-line shell command. | Runs in the released worktree and is kept running while the pages are opened. |
| `ready_url` | `http://127.0.0.1:<port>/<path>` — plain http, the loopback address, an explicit port, a path. `localhost` is refused: it can resolve to `::1` while the app listens on 127.0.0.1. | Polled until it answers; the local run is local. |
| `ready_timeout_seconds` | A positive whole number; 180 when absent. | How long `ready_url` is polled before the run gives up. |
| `pages` | A non-empty object of page key → path. Keys are letters, digits, `_`, `-` or `.`; every path opens with `/` and never with `//` or `/\`. | A `Local screen:` criterion names a page by its key; the run opens `ready_url`'s origin plus that path. |
| `login` | Optional. `command` and exactly one of `form` or `session`. A `form` has all three of `username`, `password`, `submit` as CSS selectors; a `session` is described in [The `session` kind](#the-session-kind). Both is refused as `` `login` carries both `form` and `session` — declare one ``, neither as `` `login` must carry one of `form` or `session` beside `command` ``. | Runs `command` for a throwaway sign-in, then fills and submits the form, or plants the session. |

## Two trees, and which command runs in which

A proof run holds two checkouts of the repo:

- **The default-branch checkout** — the workflow's own checkout,
  `$GITHUB_WORKSPACE`, the working directory of every step, where
  `.github/bureau/setup.sh` has already run and where the run writes its
  record.
- **The released worktree** — the one `proof_browser.py prepare` (DRE-6025)
  adds at `$RUNNER_TEMP/proof-local-run` for the released commit.

`setup` and `start` run in the released worktree, because they serve the
released commit, and `node_dir` and `python_dir` name directories inside it.

`login.command` runs from the root of the default-branch checkout, with the
job's environment — the AWS session the workflow assumed — plus
`PROOF_LOGIN_FILE`. Never in the released worktree: the released tag does not
have to carry the login script, and the script a repo declares is the one on
its default branch beside its other proof scripts.

The command brings its own runner and dependencies. The workflow installs node
for `node_dir` and Python for `python_dir`'s `setup` and `start` only, so a command that needs more — a TypeScript runner, a
package install — names it in the command itself, or relies on what the repo's
`setup.sh` already installed.

## What `login.command` writes and prints

It writes one JSON object to the path in `$PROOF_LOGIN_FILE`. For the `form`
kind:

```json
{"username": "…", "password": "…", "identity": "<name>",
 "ration": {"spent": 1, "cap": 5, "remaining": 4, "date": "<YYYY-MM-DD, Pacific>"}}
```

The `session` kind's file carries `session` in place of `username` and
`password` — see [The `session` kind](#the-session-kind).

What it prints is one rule: the run takes **the last non-empty line of its
standard output** as the product's status line when the command succeeds, and
as its refusal line when it exits non-zero. Earlier lines are ignored — a
command that begins with `npm ci` is within the contract — and standard error
is never quoted. Nothing secret goes on either stream. For Portico (DRE-6033)
the line reads `hosted sign-in ration: <spent> of <cap> spent today
(<YYYY-MM-DD> PT), <remaining> remaining`, and the refusal is the same shape
with `<cap> of <cap>` and `0 remaining`. `scripts/proof_session.py login`
(DRE-6047) runs the command with exactly that working directory and reads
exactly that line.

## The `session` kind

A repo declares `login.session` in place of `login.form` when its own sign-in
page offers no password path — an emailed one-time code, a single sign-on
button, nothing a script can type a password into. The product's sign-in page
is never changed for the sake of a proof identity (the operator's decision,
2026-10-09, DRE-6536): a customer would see a password option that exists only
so a script can use it. The proof run adapts instead. `login.command` obtains a
session for the scripted proof identity by whatever path the identity provider
allows it, and the declaration says, as data, where in the browser that session
goes.

- `login.session` is an object whose only keys are `local_storage` and
  `cookies`. Either may be absent, and an absent one reads as `[]`; each
  present one is a list. At least one entry must exist across the two lists.
- A `local_storage` entry is an object with exactly `key` and `from`. A
  `cookies` entry is an object with exactly `name` and `from`. `key` and
  `name` are non-empty one-line strings, and no two entries in one list share
  one.
- `from` names a field of the session file's `session` object: letters,
  digits and `_`, not opening with a digit (`[A-Za-z_][A-Za-z0-9_]*`). An
  entry with no `from`, or a `from` of any other shape, is refused, and the
  refusal names the entry — `login.session.cookies[0].from`, say.

`login.command` writes, for this kind, one JSON object to `$PROOF_LOGIN_FILE`:

```json
{"identity": "<name>",
 "ration": {"spent": 1, "cap": 5, "remaining": 4, "date": "<YYYY-MM-DD, Pacific>"},
 "session": {"<field>": "<string value>", "…": "…"}}
```

Every `from` in the declaration names a key of that `session` object, and
every value there is a string. `identity` and `ration` mean what they mean for
the `form` kind; `username` and `password` are not part of this file. The
reader checks the declaration alone — the shape of each `from`, and that each
entry has one. Whether the file the command writes carries every named field
is checked at run time by the step that plants the session, which refuses a
file short a named field and names the field.

The file's rules do not loosen for this kind: it is written 0600, never
printed, never put on a command line, and removed at the end of the run —
`proof_browser.py stop` (DRE-6025) overwrites and deletes the file at
`PROOF_LOGIN_FILE`, whichever kind wrote it. The sign-in ration is still drawn
once per sign-in: `command` is what draws it, and it runs once.

What the run step does with it: `screenshot --signed-in` of
`scripts/proof_session.py` (DRE-6047, DRE-6818), while the browser has no saved
state yet, reads the login file `login` wrote and hands chromium each declared
`local_storage` entry on the local run's own origin — the scheme, host and port
of `PROOF_LOCAL_URL` — and each declared cookie on that origin's host, filled
from the file's `session` values. They are set before the first declared page
is opened, so the page's first request already carries them, and no form is
filled. A cookie has no port, so a planted cookie is a host-only cookie on the
local run's host and on no other. The values go to the browser as data: never
on a command line, never in a third file. Then the step opens the page, shoots
it and writes the request sidecar exactly as for the `form` kind, saves the
browser's state (0600), and overwrites and deletes the login file; a second
`screenshot --signed-in` in the same run reuses the saved state. A file whose
`session` lacks a field the declaration names is refused before any page is
opened, in one line naming the entry and the field and never a value —
`` proof-screenshot: the login file's session has no string `id_token`, which
login.session.local_storage[0] (app_id_token) is filled from — no page was
opened ``.

`proof_session.py login` checks first that the screen can be drawn: the
declared kind is one the browser step applies (`BROWSER_LOGIN_KINDS` in
`scripts/proof_session.py`, which holds every kind `proof_local.LOGIN_KINDS`
accepts), `PROOF_LOCAL_URL` is set, and the browser's interpreter exists at
`$PROOF_PYTHON`. When one is not so, it runs no command, writes no marker,
exits 1 and prints one line,
`proof-login: not run — <reason>; no hosted sign-in was spent`. The same run
may call it again once the cause is fixed.

`proof_local.load()` returns `login` for this kind as `{"command": …,
"session": {"local_storage": [...], "cookies": [...]}}`, both lists present,
entries in declared order — the shape the run step reads. For the `form` kind
it returns `{"command": …, "form": {...}}`, as it always has.

### A worked example: a portal that signs in by emailed code

A portal whose sign-in page offers an emailed one-time code and a single
sign-on button, and which keeps its session in two `localStorage` keys and one
cookie. The names below are placeholders; a repo writes its own.

```json
{
  "surface": "portal",
  "node_dir": "app",
  "setup": "npm ci --prefix app",
  "start": "npm run dev --prefix app -- --host 127.0.0.1 --port 5173 --strictPort",
  "ready_url": "http://127.0.0.1:5173/",
  "pages": {
    "home": "/"
  },
  "login": {
    "command": "node scripts/proof/session.mjs",
    "session": {
      "local_storage": [
        {"key": "app_id_token", "from": "id_token"},
        {"key": "app_refresh_token", "from": "refresh_token"}
      ],
      "cookies": [
        {"name": "app_session", "from": "session_cookie"}
      ]
    }
  }
}
```

Its `session.mjs` signs the proof identity in against the identity provider
directly, and writes `{"identity": …, "ration": …, "session": {"id_token": …,
"refresh_token": …, "session_cookie": …}}` to `$PROOF_LOGIN_FILE`.

## The released commit

The released commit is read, never assumed, in the release train's own terms:
the newest tag across the declared surface's `tag_series`
(`release_train.newest_tag`, on the checkout `proof-task.yml` fetches at depth
0), with the commit it points at. `main` is not released — a surface with no
tag resolves to nothing and the reader says `no release yet for surface
<name>`; it never falls back to the default branch.

## The reader

`scripts/proof_local.py` runs on the runner's own `python3` — the interpreter
every other `python3 .bureau-pipeline/scripts/…` step in `proof-task.yml` runs
on. The workflow's one setup-python step is for the local run's `setup` and
`start` ([The declared Python](#the-declared-python)) and leaves that
`python3` alone, so the reader imports the standard library and
`release_train` and nothing pip-installed.

- `python3 scripts/proof_local.py check [--declaration .github/bureau/proof-local.json]`
  — exit 0 and `proof-local: ok — surface <name>, <k> page(s), login <declared|none>`
  when valid; exit 0 and `proof-local: none — no .github/bureau/proof-local.json`
  when absent; exit 1 and `proof-local: invalid — <reason>` otherwise, the
  reason naming the key that is wrong.
- `python3 scripts/proof_local.py read [--declaration …] --github-output <path>`
  — appends exactly `declared=true|false`, `node_dir=<dir or empty>`,
  `surface=<name>` and `python_dir=<dir or empty>` to the GitHub output file. An invalid declaration writes
  nothing and exits 1; no value can carry a second line.
- `python3 scripts/proof_local.py resolve [--declaration …] [--repo-root .]`
  — prints `proof-local: released — <surface> at <full sha> (<tag>)` and exits
  0, or `proof-local: no release yet for surface <name>` and exits 2. A repo
  with no declaration prints the `none` line and also exits 2 — there is no
  released commit to run. An invalid declaration exits 1.

From Python: `proof_local.load(path) -> Declaration` (attributes `surface`,
`node_dir`, `python_dir`, `setup`, `start`, `ready_url`,
`ready_timeout_seconds`, `pages`, `login`), `proof_local.released(repo_root, declaration) -> Released(sha, tag,
surface) | None`, and `proof_local.DECLARATION`.

## Standing the run up

`scripts/proof_browser.py` (DRE-6025) is the workflow's half of the runtime,
on the same runner `python3`; it never imports Playwright.

- `python3 scripts/proof_browser.py prepare --github-output <path> --summary <path>`
  runs before the agent. It resolves the released commit, adds the released
  worktree, creates a venv at `$RUNNER_TEMP/proof-venv` from that `python3`,
  installs the version of Playwright `requirements-dev.txt` pins into it with
  the venv's own pip, installs chromium with `--with-deps`, puts the declared
  Python on PATH when there is one ([The declared
  Python](#the-declared-python)), runs `setup`,
  starts `start` detached (pid in `$RUNNER_TEMP/proof-local-run.pid`, output
  in `proof-local-run.log` beside it) and polls `ready_url` for a 200. It
  writes `status` (`up`|`none`|`failed`), `note`, `url` (`ready_url`'s
  origin), `commit`, `tag`, `pid_file` and `python` (the venv's interpreter)
  and appends one summary line: `proof local run: up — <surface> at <sha7>
  (<tag>) serving <ready_url>`, `proof local run: none, no
  .github/bureau/proof-local.json`, or `proof local run: failed — <note>`.
  Every failure is a status and exit 0, never an exception.
- `python3 scripts/proof_browser.py stop` runs after the agent, `always()`.
  It ends the process group, prints the last 20 lines of the start log, and
  overwrites then deletes the files at `PROOF_BROWSER_STATE` and
  `PROOF_LOGIN_FILE`, so no credential outlives the run.

### When no app was started

Nothing above stops the run: the proof reads its other rows, the record is
pushed and the card is told. Then `scripts/proof_run_ending.py` (DRE-13670)
reads the card's acceptance criteria. When one opens `Local screen:` and
`status` is not `up`, the run ends red and names the reason: the missing
`.github/bureau/proof-local.json`, or the note `prepare` left. The medic
re-runs it once and then diagnoses it, as it does any red run. A card with no
such criterion ends as it would without this check.

The same check fails when the proof's reading was canceled or skipped, and the
card says which. A reading is canceled only with its job, and GitHub reports
that run as `cancelled`, so the medic neither re-runs nor diagnoses it. A
reading skipped because an earlier step failed ends the run red, and that run
keeps its one re-run.

## The declared Python

A local run whose `setup` or `start` needs a particular Python — a backend
that builds its venv on `python3.14`, say — declares `python_dir` (DRE-9467),
and its `.python-version` names the version:

```json
{
  "surface": "console",
  "python_dir": "api",
  "setup": "make -C api deps",
  "start": "make -C api serve PORT=8000",
  "ready_url": "http://127.0.0.1:8000/health",
  "pages": {"home": "/"}
}
```

Without it the run used whatever the machine carried, so the same proof passed
on a runner whose image had the version and failed on one without it:
`python3.14: not found`, then `` `setup` exited 2 in the released worktree ``.

- **Resolve.** `Resolve the consumer's Python for the local run` reads the
  first non-blank line of `<python_dir>/.python-version` in the default-branch
  checkout. A missing file, an empty one, or a value that is not a version —
  major.minor, digits and dots, an optional trailing `.x` — sets up nothing
  and prints one line saying which: `proof local python: nothing set up —
  <file> is missing`, `… is empty` or `… names no version …`. The value is
  never echoed, and only `version=` reaches the step outputs.
- **Set up.** `Set up the consumer's Python for the local run` runs
  `actions/setup-python` at the sha the shared Python action pins, with that
  version and `update-environment: false`. setup-python's default would put
  its interpreter first on PATH as `python3` for every later step; with
  `false` the pipeline's scripts and the browser's venv keep the runner's own
  `python3`.
- **On PATH for the local run only.** The workflow hands `prepare`
  `PROOF_PYTHON_VERSION`, `PROOF_PYTHON_SETUP` (the set-up step's outcome)
  and `PROOF_PYTHON_PATH` (its `python-path`). `prepare` links that
  interpreter as `python<major>.<minor>` in `$RUNNER_TEMP/proof-python-bin`
  and puts the directory first on PATH for `setup` and `start`. Nothing named
  `python3` is linked there.
- **When it could not be set up.** Both steps are `continue-on-error` and the
  run goes on, so a machine that already carries the version still serves it.
  When `setup`, `start` or `ready_url` then fails, the note opens with the
  declared Python — `` proof local run: failed — the declared Python 3.14
  could not be set up — `setup` exited 2 in the released worktree `` — so the
  record's row quotes the cause. A `.python-version` that names no version
  reads `the declared Python could not be set up — no version was read from
  <python_dir>/.python-version`. A run that comes up anyway reads `up`, as
  before.

A repo that declares no `python_dir` runs neither step.

## A worked example

Portico's web app, served by Vite from `web/`, with a hosted sign-in:

```json
{
  "surface": "portals",
  "node_dir": "web",
  "setup": "npm ci --prefix web",
  "start": "npm run dev --prefix web -- --host 127.0.0.1 --port 5173 --strictPort",
  "ready_url": "http://127.0.0.1:5173/",
  "ready_timeout_seconds": 180,
  "pages": {
    "home": "/",
    "documents": "/documents"
  },
  "login": {
    "command": "npm ci --prefix scripts/proof && node scripts/proof/sign-in.mjs",
    "form": {
      "username": "input[name=username]",
      "password": "input[name=password]",
      "submit": "button[type=submit]"
    }
  }
}
```

A criterion on that repo's proof card reads `Local screen: on the documents
page of a local run of the released commit, …`; one naming a page the file
does not declare is `Not observed.`
