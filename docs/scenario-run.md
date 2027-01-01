# A scenario run — `.github/bureau/scenarios.json`

A scenario run plays a product the way the people who use it do, on the
product's own test sandbox, and writes down what was seen. The product says in
one file how that sandbox starts, who can sign in to it, and which changes are
worth a run. `scripts/scenario_sandbox.py` is the file's one reader, and the
one place the sandbox is started and stopped (DRE-15423).

**The result is a record and never a gate.** Every record ends with the
sentence `This is a record. It holds no merge and no release.` A scenario that
failed, or a sandbox that never came up, stops nothing.

## The schema

```json
{
  "start": "python3 scripts/test_sandbox.py",
  "start_seconds": 180,
  "people": [
    {"key": "picker", "kind": "a fruit picker, who sees only their own rows"},
    {"key": "owner", "kind": "the orchard's owner"}
  ],
  "paths": ["web/", "api/**/*.py"],
  "guide": "docs/tour.md"
}
```

| Key | Required | What it is |
|---|---|---|
| `start` | yes | The command that starts the sandbox and keeps running. It runs from the repository's root. It is split into words as a shell would split it and run with no shell, so a pipe, an `&&` or a `$NAME` belongs in a script it calls. |
| `start_seconds` | yes | How long the sandbox may take to come up: a whole number from 1 to 900. The run's own time limit is worked out from it. |
| `people` | yes | Who a scenario can sign in as, at least one. Each has a `key`, used once, and a `kind`, in plain words. |
| `paths` | yes | Which changed files put a change in scope, at least one. They are read as the release train reads a surface's `paths`: a plain path is a file or everything under a folder, and a `*` crosses `/`. |
| `guide` | no | A file in the repository that tells the agent how to get around. |

`paths` and `guide` are written from the repository's root, with no leading
`/`, `.` or `..`. Any other key is refused, and so is a missing one.

## What the start prints

Zero or more web lines, one for each address a person opens, and then the up
line, last, once the sandbox answers:

```
test-sandbox: web <url>
test-sandbox: up <url>
```

- **Every address is this machine.** The host is `localhost` or `127.0.0.1`.
  Any other host stops the sandbox, and the failure names it.
- **Flush each line.** The output goes to a file, and many languages hold
  lines back when they are not writing to a screen.
- **Keep running after the up line.** A start that exits has failed, whatever
  it printed.
- **Make a new database each time.** A restart is how the agent gets fresh
  data between scenarios.
- **Clean up on SIGTERM.** The sandbox has 10 seconds before it is killed.

## What the sandbox sees

Five variables and nothing else of the job's environment — no GitHub, Linear
or Claude credential:

| Variable | Value |
|---|---|
| `PATH`, `LANG` | the job's own |
| `HOME` | a fresh temporary folder, removed when the sandbox stops |
| `TEST_SANDBOX_PORT` | `0`, so the sandbox takes any free port and prints it |
| `KEEL_FIND_LINKS` | the `--packages` folder, and absent when none is given |

**This covers the environment, not the disk.** The sandbox runs as the job's
own user, so it can read any file the job can. The workflow that calls `start`
checks out with `persist-credentials: false` and leaves no credential in a file.

## The commands

All but `restart` and `stop` are run from the repository's root. Each exits 0
when it did what was asked, and 1 with the reason on stderr when it did not.

```
scenario_sandbox.py check   [--file PATH]
scenario_sandbox.py scope   --changed FILE
scenario_sandbox.py start   [--packages DIR] --state FILE
scenario_sandbox.py restart --state FILE
scenario_sandbox.py stop    --state FILE
```

- **`check`** validates the file and names the first thing wrong.
- **`scope`** reads a file of changed paths, one a line, and prints
  `in_scope=true` or `in_scope=false`. A list that is missing or empty is
  refused, never read as out of scope.
- **`start`** returns once the sandbox is up, with it still running. The state
  file then holds `up`, the up line's address, and `web`, a list of the web
  lines' addresses. When the start fails, its last lines are printed and
  nothing is left running.
- **`restart`** ends the sandbox and starts it again. The addresses may
  change, so read the state file again after it.
- **`stop`** ends every process the start made: SIGTERM, then SIGKILL for what
  is left. It is safe to run twice, and after a start that was cut off.
