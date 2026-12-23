"""As if a file had already taken over the process that reads it: what it can still do."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from datalyst.core import sandbox

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux only")
NO_FILES = "other files" in sandbox.missing()
needs_landlock = pytest.mark.skipif(NO_FILES, reason="needs Landlock")

START = """
import ctypes, json, os, signal, socket, subprocess, sys, threading
from pathlib import Path
from datalyst.core import sandbox
home, parent = Path(sys.argv[1]), os.getppid()
assert len(os.listdir("/proc/self/task")) == 1
sandbox.lock([home / "given.csv"], [home / "out"])
libc = ctypes.CDLL(None, use_errno=True)
def tried(do):
    try:
        return f"did it: {do()!r}"
    except BaseException as e:
        return type(e).__name__
"""


@pytest.fixture
def home(tmp_path) -> Path:
    (tmp_path / "out").mkdir()
    (tmp_path / "given.csv").write_text("a\n1\n")
    (tmp_path / "secret.env").write_text("KEY=1")
    return tmp_path


def taken_over(home: Path, code: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-c", START + textwrap.dedent(code), str(home)],
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr.decode()
    return json.loads(done.stdout)


def all_refused(results: dict) -> None:
    assert results
    assert {k: v for k, v in results.items() if v.startswith("did it")} == {}


def test_it_has_no_network(home):
    all_refused(
        taken_over(
            home,
            """
            print(json.dumps({
                "tcp": tried(lambda: socket.create_connection(("127.0.0.1", 5432), 1)),
                "udp": tried(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
                "unix": tried(lambda: socket.socket(socket.AF_UNIX)),
                "raw": tried(lambda: socket.socket(socket.AF_NETLINK, socket.SOCK_RAW)),
            }))
            """,
        )
    )


def test_it_cannot_start_programs(home):
    results = taken_over(
        home,
        """
        print(json.dumps({
            "run": tried(lambda: subprocess.run(["/bin/sh", "-c", "id"])),
            "spawn": tried(lambda: os.posix_spawn("/bin/sh", ["sh"], {})),
            "exec": tried(lambda: os.execv("/bin/sh", ["sh", "-c", "id"])),
            "fork": tried(os.fork),
            "system": "did it" if os.system("true") == 0 else "refused",
            "memfd": tried(lambda: os.execve(os.memfd_create("x"), ["x"], {})),
        }))
        """,
    )
    all_refused(results)


def test_it_cannot_reach_other_processes(home):
    numbers = {k: v for k, v in sandbox._CALLS.items() if "process_vm" in k}
    results = taken_over(
        home,
        f"""
        import platform
        column = sandbox._MACHINES[platform.machine()][0]
        def call(numbers, *args):
            if libc.syscall(numbers[column], *args) < 0:
                raise OSError(ctypes.get_errno(), "refused")
        import resource
        print(json.dumps({{
            "kill": tried(lambda: os.kill(parent, 0)),
            "kill all": tried(lambda: os.kill(-1, 0)),
            "tgkill": tried(lambda: call((234, 131), parent, parent, 0)),
            "ptrace": tried(lambda: call((101, 117), 16, parent, 0, 0)),
            "read memory": tried(
                lambda: call({numbers["process_vm_readv"]}, parent, 0, 0, 0, 0, 0)),
            "limits": tried(lambda: resource.prlimit(parent, resource.RLIMIT_NOFILE)),
            "io_uring": tried(lambda: call((425, 425), 1, 0)),
            "new namespace": tried(lambda: call((272, 97), 0x10000000)),
        }}))
        """,
    )
    all_refused(results)
    assert set(results.values()) == {"PermissionError"}


@needs_landlock
def test_it_sees_only_the_files_it_was_given(home):
    all_refused(
        taken_over(
            home,
            """
            print(json.dumps({
                "secret": tried(lambda: (home / "secret.env").read_text()),
                "by link": tried(lambda: (
                    os.symlink(home / "secret.env", home / "out" / "l"),
                    (home / "out" / "l").read_text())),
                "around": tried(lambda: (home / "out" / ".." / "secret.env").read_text()),
                "list": tried(lambda: os.listdir(home)),
                "passwords": tried(lambda: Path("/etc/passwd").read_text()),
                "keys": tried(lambda: Path(f"/proc/{parent}/environ").read_bytes()),
                "change given": tried(lambda: (home / "given.csv").write_text("x")),
                "new": tried(lambda: (home / "new").write_text("x")),
                "delete": tried(lambda: (home / "secret.env").unlink()),
                "move": tried(lambda: os.rename(home / "secret.env", home / "out" / "s")),
                "rights": tried(lambda: os.chmod(home / "secret.env", 0o777)),
                "own code": tried(lambda: Path(sandbox.__file__).open("a")),
                "home": tried(lambda: Path("~/.x").expanduser().write_text("x")),
            }))
            """,
        )
    )
    assert (home / "secret.env").read_text() == "KEY=1"
    assert (home / "given.csv").read_text() == "a\n1\n"


def test_it_can_still_do_its_work(home):
    results = taken_over(
        home,
        """
        done = []
        threads = [threading.Thread(target=done.append, args=(i,)) for i in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        pending = home / "out" / "pending"
        pending.write_text("x")
        os.replace(pending, home / "out" / "done")
        print(json.dumps({
            "threads": len(done), "given": (home / "given.csv").read_text(),
            "out": os.listdir(home / "out"),
        }))
        """,
    )
    assert results == {"threads": 4, "given": "a\n1\n", "out": ["done"]}


def test_a_crash_still_ends_it(home):
    done = subprocess.run(
        [sys.executable, "-c", START + "os.abort()", str(home)],
        capture_output=True,
        check=False,
        timeout=20,
    )
    assert done.returncode == -6


def test_the_lock_is_complete_here():
    """GitHub's machines and Docker have both parts; a gap would go unnoticed."""
    if os.getenv("GITHUB_ACTIONS"):
        assert sandbox.missing() == []
