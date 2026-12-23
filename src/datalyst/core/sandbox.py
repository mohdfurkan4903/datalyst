"""Takes from a process, for good, what reading a file does not need: the network,
starting programs, other processes, and all files but the ones it is given. Whatever a
file made to take the process over does, it can't get further than that process.

Uses two parts of Linux that need no rights: Landlock (kernel 5.13 and later) for files
and seccomp for the rest. On other systems this does nothing."""

import ctypes
import os
import platform
import struct
import sys
from collections.abc import Iterable
from pathlib import Path

EPERM, ENOSYS = 1, 38
# Numbers of the system calls, on x86_64 and on arm64. None: does not exist there.
_CALLS: dict[str, tuple[int | None, int | None]] = {
    # the network, also through io_uring, which would get around the rest
    "socket": (41, 198), "connect": (42, 203), "bind": (49, 200),
    "io_uring_setup": (425, 425), "io_uring_enter": (426, 426),
    "io_uring_register": (427, 427),
    # programs
    "execve": (59, 221), "execveat": (322, 281), "fork": (57, None),
    "vfork": (58, None),
    # other processes
    "ptrace": (101, 117), "process_vm_readv": (310, 270),
    "process_vm_writev": (311, 271), "pidfd_open": (434, 434),
    "pidfd_getfd": (438, 438), "pidfd_send_signal": (424, 424), "tkill": (200, 130),
    "rt_sigqueueinfo": (129, 138), "rt_tgsigqueueinfo": (297, 240),
    # the system
    "mount": (165, 40), "umount2": (166, 39), "pivot_root": (155, 41),
    "chroot": (161, 51), "unshare": (272, 97), "setns": (308, 268),
    "open_tree": (428, 428), "move_mount": (429, 429), "fsopen": (430, 430),
    "mount_setattr": (442, 442), "bpf": (321, 280), "perf_event_open": (298, 241),
    "userfaultfd": (323, 282), "init_module": (175, 105), "finit_module": (313, 273),
    "keyctl": (250, 219), "add_key": (248, 217), "request_key": (249, 218),
    "open_by_handle_at": (304, 265),
    # who may use a file, which Landlock leaves alone
    "chmod": (90, None), "fchmod": (91, 52), "fchmodat": (268, 53),
    "fchmodat2": (452, 452), "chown": (92, None), "fchown": (93, 55),
    "lchown": (94, None), "fchownat": (260, 54), "setxattr": (188, 5),
    "lsetxattr": (189, 6), "fsetxattr": (190, 7), "removexattr": (197, 14),
    "lremovexattr": (198, 15), "fremovexattr": (199, 16),
}  # fmt: skip
_KILL, _TGKILL, _PRLIMIT = (62, 129), (234, 131), (302, 261)
_CLONE, _CLONE3, _SECCOMP = (56, 220), (435, 435), (317, 277)
_MACHINES = {"x86_64": (0, 0xC000003E), "aarch64": (1, 0xC00000B7)}
_CLONE_THREAD = 0x10000

# Landlock's rights
_READ_FILE, _READ_DIR = 1 << 2, 1 << 3
_ON_FILES = 1 << 1 | _READ_FILE | 1 << 14  # write, read, truncate
# write, read, list, remove and make folders and files, truncate
_WRITE = _ON_FILES | _READ_DIR | 1 << 4 | 1 << 5 | 1 << 7 | 1 << 8
_NEW_RIGHTS = {2: 1 << 13, 3: 1 << 14, 5: 1 << 15}  # by version
# What Python and the libraries read for themselves.
_SYSTEM = (
    "/usr", "/lib", "/lib64", "/etc/ld.so.cache", "/etc/localtime", "/etc/fonts",
    # Python's mimetypes, which openpyxl uses, stops at one it sees but can't open.
    "/etc/mime.types", "/etc/httpd", "/etc/apache2/mime.types",
    # Whole: what is below comes and goes, and with it the right to read it. Landlock
    # still keeps the environment and memory of other processes from being read.
    "/proc", "/sys/devices/system/cpu", "/sys/fs/cgroup",
    "/dev/urandom",
)  # fmt: skip


def missing() -> list[str]:
    """What this system can't take away, in words."""
    if sys.platform != "linux" or platform.machine() not in _MACHINES:
        return ["the network and other programs", "other files"]
    libc = ctypes.CDLL(None, use_errno=True)
    found = []
    if prctl(libc, 21) < 0:  # PR_GET_SECCOMP
        found.append("the network and other programs")
    if _landlock_version(libc) < 1:
        found.append("other files")
    return found


def lock(read: Iterable[Path | str], write: Iterable[Path | str]) -> None:
    """From here on this process reads and writes these files and folders only. Has to
    be called while it has a single thread. Leaves out what the system can't do."""
    if sys.platform != "linux":
        return
    libc = ctypes.CDLL(None, use_errno=True)
    prctl(libc, 38, 1)  # PR_SET_NO_NEW_PRIVS
    _lock_files(libc, [*_own_code(), *map(Path, read)], list(map(Path, write)))
    _lock_calls(libc)


def _own_code() -> list[Path]:
    package = Path(__file__).resolve().parents[1]
    places = [Path(p) for p in (*_SYSTEM, sys.prefix, sys.base_prefix)]
    # The folders modules come from. The one the server was started in may be among
    # them, and can hold its settings: that one is left out.
    modules = [Path(p) for p in sys.path if p.endswith(("-packages", ".zip"))]
    return [*places, *modules, package]


def _call(libc: ctypes.CDLL, number: int, *args: int | bytes | None) -> int:
    """A system call. The kernel reads whole registers, but ctypes fills only half of
    one for a plain number: what was in the other half would count too."""
    whole = [ctypes.c_long(a) if isinstance(a, int) else a for a in args]
    libc.syscall.restype = ctypes.c_long
    return libc.syscall(ctypes.c_long(number), *whole)


def prctl(libc: ctypes.CDLL, option: int, value: int = 0) -> int:
    return libc.prctl(option, *(ctypes.c_ulong(v) for v in (value, 0, 0, 0)))


def _landlock_version(libc: ctypes.CDLL) -> int:
    return _call(libc, 444, None, 0, 1)


def _lock_files(libc: ctypes.CDLL, read: list[Path], write: list[Path]) -> None:
    version = _landlock_version(libc)
    if version < 1:
        return
    handled = (1 << 13) - 1
    for since, right in _NEW_RIGHTS.items():
        handled |= right if version >= since else 0
    network = 3 if version >= 4 else 0  # TCP, in and out
    scoped = 3 if version >= 6 else 0  # sockets and signals of other processes
    rules = struct.pack("QQQ", handled, network, scoped)
    size = 8 if version < 4 else 16 if version < 6 else 24
    ruleset = _call(libc, 444, rules, size, 0)
    if ruleset < 0:
        raise OSError(ctypes.get_errno(), "Landlock could not be set up")
    try:
        for paths, rights in ((read, _READ_FILE | _READ_DIR), (write, _WRITE)):
            for path in paths:
                _allow(libc, ruleset, path, rights & handled)
        if _call(libc, 446, ruleset, 0) != 0:
            raise OSError(ctypes.get_errno(), "Landlock could not be turned on")
    finally:
        os.close(ruleset)


def _allow(libc: ctypes.CDLL, ruleset: int, path: Path, rights: int) -> None:
    try:
        opened = os.open(path, os.O_PATH | os.O_CLOEXEC)
    except OSError:
        return  # not on this system
    try:
        if not path.is_dir():
            rights &= _ON_FILES
        rule = struct.pack("=Qi", rights, opened)
        if _call(libc, 445, ruleset, 1, rule, 0) != 0:
            raise OSError(ctypes.get_errno(), f"Landlock refused {path}")
    finally:
        os.close(opened)


def _lock_calls(libc: ctypes.CDLL) -> None:
    if platform.machine() not in _MACHINES:
        return
    column, machine = _MACHINES[platform.machine()]
    code = b"".join(_filter(column, machine, os.getpid()))
    buffer = ctypes.create_string_buffer(code, len(code))
    program = struct.pack("HxxxxxxP", len(code) // 8, ctypes.addressof(buffer))
    # 1: a filter. 1: for every thread there is.
    if _call(libc, _SECCOMP[column], 1, 1, program) != 0:
        raise OSError(ctypes.get_errno(), "seccomp could not be turned on")


def _filter(column: int, machine: int, own: int) -> list[bytes]:
    """The filter as a small program (BPF) the kernel runs on every system call."""

    def step(code: int, value: int, yes: int = 0, no: int = 0) -> bytes:
        return struct.pack("HBBI", code, yes, no, value)

    def load(offset: int) -> bytes:
        return step(0x20, offset)

    def equal(value: int, yes: int = 0, no: int = 0) -> bytes:
        return step(0x15, value, yes, no)

    allow = step(0x06, 0x7FFF0000)
    refuse, unknown = step(0x06, 0x50000 | EPERM), step(0x06, 0x50000 | ENOSYS)
    end = step(0x06, 0x80000000)  # ends the process
    first = load(16)  # the first argument, its lower half
    program = [load(4), equal(machine, yes=1), end, load(0)]
    if column == 0:  # the same calls again, under other numbers
        program += [step(0x35, 0x40000000, no=1), refuse]
    for numbers in _CALLS.values():
        if numbers[column] is not None:
            program += [equal(numbers[column], no=1), refuse]
    # The C library then makes threads with clone, whose purpose can be seen.
    program += [equal(_CLONE3[column], no=1), unknown]
    program += [
        equal(_CLONE[column], no=4), first,
        step(0x45, _CLONE_THREAD, yes=1), refuse, allow,
    ]  # fmt: skip
    for numbers in (_KILL, _TGKILL):  # itself only, to end after a crash
        program += [
            equal(numbers[column], no=4),
            first,
            equal(own, yes=1),
            refuse,
            allow,
        ]
    program += [
        equal(_PRLIMIT[column], no=5), first, equal(own, yes=2), equal(0, yes=1),
        refuse, allow,
    ]  # fmt: skip
    return [*program, allow]
