"""Runs the reading of a file from outside in a process of its own.

Files are only ever read, never run. But the libraries that read them are large, and
one made to exploit a mistake in them could take over the process that opens it. So
that process has none of Datalyst's keys or addresses, and ends when it takes too
long. Whatever it does to itself, the server goes on."""

import contextlib
import json
import os
import re
import subprocess
import sys

REFUSED = 3  # the exit code when the file was refused with a reason
# What programs need to run at all. Everything else stays here: whoever set up the
# server may keep secrets under any name.
_NEEDED = re.compile(
    r"PATH|HOME|USER|LOGNAME|SHELL|LANG|LC_\w+|TZ|TMPDIR|TEMP|TMP|SYSTEMROOT"
    r"|VIRTUAL_ENV|PYTHON\w+|LD_LIBRARY_PATH|DYLD_\w+|\w+_NUM_THREADS"
)


def harmless_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if _NEEDED.fullmatch(k.upper())}


def run(
    module: str, args: list[str], options: dict, seconds: float
) -> subprocess.CompletedProcess[bytes]:
    """Runs a module of ours, which reads ``options`` as JSON from its input. Raises
    ``subprocess.TimeoutExpired``, after ending it, when it takes too long."""
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        input=json.dumps(options).encode(),
        capture_output=True,
        timeout=seconds,
        check=False,
        env=harmless_environment(),
    )


def places(errors: bytes) -> list[tuple[str, str]]:
    """Where it failed, without the rest: that may hold what the file says."""
    return re.findall(
        r'File ".*?(\w+\.py)", line (\d+)', errors.decode("utf-8", "replace")
    )


def limit(memory_bytes: int | None = None) -> None:
    """Called in the process itself, before the file is opened."""
    with contextlib.suppress(ImportError):
        import resource

        # A crash must not leave a copy of the data on the disk.
        wanted = {resource.RLIMIT_CORE: 0}
        if memory_bytes:
            wanted[resource.RLIMIT_AS] = memory_bytes  # not on macOS, which refuses it
        for kind, most in wanted.items():
            with contextlib.suppress(ValueError, OSError):
                resource.setrlimit(kind, (most, most))


def hide_from_others() -> None:
    """Called by the server itself. On Linux, programs of the same user can otherwise
    look up each other's environment and memory, so also the keys."""
    if sys.platform != "linux":
        return
    import ctypes

    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
