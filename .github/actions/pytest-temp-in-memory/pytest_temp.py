#!/usr/bin/env python3
"""Put pytest's temp folder in memory on a runner that has a usable one (DRE-10849).

DeltaSolv measured pytest's temporary files on a network disk making its
backend suite about three times slower (1,459 s against 493 s with the temp
folder on `/dev/shm`, DRE-10844). The fleet's RunsOn runners write to a
network disk too, and some self-hosted machines have no usable `/dev/shm`, so
this decides on the runner, as the job runs.

The in-memory folder is used only when every one of these holds:

* `--shm-dir` is a directory;
* the last `--mounts` line whose mount point is `realpath(--shm-dir)` has file
  system type `tmpfs`, and its options do not include `noexec` (a test that
  runs a fake binary from `tmp_path` would break);
* `<shm-dir>/pytest-temp` can be created (mode 0700) or already is a
  directory this user can write;
* `--shm-dir` has at least `--min-free-mb` free;
* `PYTEST_DEBUG_TEMPROOT` is not already set.

Then `PYTEST_DEBUG_TEMPROOT=<shm-dir>/pytest-temp` is appended to `--env-file`
(`$GITHUB_ENV` on a runner) and `in-memory=true` goes to `--output-file`.
Otherwise nothing goes to the env file and `in-memory=false` to the output.

Why the environment variable and not `--basetemp`: only pytest reads it, so a
suite that is not pytest sees nothing change; pytest still makes its own
numbered folder per session under it and keeps only the last three; and a
suite that starts a child pytest would hand a fixed `--basetemp` to the child,
which empties it — the parent's folder, mid-run. A command that passes its own
`--basetemp` still wins.

Either way it prints exactly one line, `<TAG> in-memory root=<dir> free_mb=<n>`
or `<TAG> on-disk reason=<reason>`, and exits 0: the step never fails a job,
and any error it meets is reported as reason `error`. The tag is spelled once,
as `TAG`, because `config/proof-reach.json` declares it and the epic's proof
quotes the line from job logs (`scripts/proof_reach.py check` holds the two
together).

Stdlib only: it runs on the runner's own `python3`, before any setup step.
"""

import argparse
import os
import sys

TAG = "pytest-temp:"
ENV_VAR = "PYTEST_DEBUG_TEMPROOT"
SUBDIR = "pytest-temp"
REASONS = ("no-dev-shm", "not-tmpfs", "noexec", "not-writable", "too-small",
           "already-set", "error")


def in_memory_line(root, free_mb):
    return f"{TAG} in-memory root={root} free_mb={free_mb}"


def on_disk_line(reason):
    return f"{TAG} on-disk reason={reason}"


class _ArgError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    # argparse exits 2 on a bad flag; this step must exit 0 in every case.
    def error(self, message):
        raise _ArgError(message)


def parse_args(argv):
    p = _Parser(description="Keep pytest's temp folder in memory when the runner can.")
    p.add_argument("--shm-dir", default="/dev/shm")
    p.add_argument("--mounts", default="/proc/mounts")
    p.add_argument("--env-file", default=None)
    p.add_argument("--output-file", default=None)
    p.add_argument("--min-free-mb", type=int, default=1024)
    return p.parse_args(argv)


def _unescape(field):
    # /proc/mounts writes a space in a mount point as \040 (and tab, newline,
    # backslash the same way, in octal).
    out, i = [], 0
    while i < len(field):
        digits = field[i + 1:i + 4]
        if field[i] == "\\" and len(digits) == 3 and digits.isdigit():
            out.append(chr(int(field[i + 1:i + 4], 8)))
            i += 4
        else:
            out.append(field[i])
            i += 1
    return "".join(out)


def _mount_entry(mounts_path, mount_point):
    """(fstype, options) of the last line mounted on `mount_point`, or None.
    The last wins because a later mount on the same point shadows the earlier."""
    found = None
    with open(mounts_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            fields = line.split()
            if len(fields) >= 4 and _unescape(fields[1]) == mount_point:
                found = (fields[2], fields[3].split(","))
    return found


def _make_root(root):
    """True when `root` is, or now is, a directory this user can write."""
    try:
        os.mkdir(root, 0o700)
    except FileExistsError:
        pass
    except OSError:
        return False
    return os.path.isdir(root) and os.access(root, os.W_OK | os.X_OK)


def _free_mb(path):
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize // (1024 * 1024)


def decide(shm_dir, mounts_path, min_free_mb, environ, make_root=_make_root,
           free_mb=_free_mb):
    """(True, root, free_mb) when pytest's temp folder can go in memory,
    otherwise (False, reason, None). Raises on an error it cannot judge; the
    caller turns that into reason `error`."""
    if environ.get(ENV_VAR):
        return False, "already-set", None
    if not os.path.isdir(shm_dir):
        return False, "no-dev-shm", None
    entry = _mount_entry(mounts_path, os.path.realpath(shm_dir))
    if entry is None or entry[0] != "tmpfs":
        return False, "not-tmpfs", None
    if "noexec" in entry[1]:
        return False, "noexec", None
    root = os.path.join(shm_dir, SUBDIR)
    if not make_root(root):
        return False, "not-writable", None
    free = free_mb(shm_dir)
    if free < min_free_mb:
        return False, "too-small", None
    return True, root, free


def _append(path, line):
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def _raw_flag(argv, name):
    """A flag's value read without argparse, so the output still reaches the
    right file when another flag is what argparse refused."""
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith(name + "="):
            return arg[len(name) + 1:]
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    output_file = _raw_flag(argv, "--output-file") or os.environ.get("GITHUB_OUTPUT") or None
    try:
        args = parse_args(argv)
        output_file = args.output_file or output_file
        env_file = args.env_file or os.environ.get("GITHUB_ENV") or None
        in_memory, what, free = decide(args.shm_dir, args.mounts,
                                       args.min_free_mb, os.environ)
        if in_memory:
            _append(env_file, f"{ENV_VAR}={what}")
            line = in_memory_line(what, free)
        else:
            line = on_disk_line(what)
    except Exception as exc:  # noqa: BLE001 — the step never fails a job
        in_memory, line = False, on_disk_line("error")
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
    try:
        _append(output_file, f"in-memory={'true' if in_memory else 'false'}")
    except Exception as exc:  # noqa: BLE001
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
