"""Standalone inherited socket-family restriction for the engine and all tools.

The trusted relay remains outside this filter. Children can create IPv4/IPv6
sockets only, within their isolated network namespace. In particular they cannot
connect to host pathname Unix sockets shared accidentally through the workspace.
"""

import ctypes
import errno
import os
import platform
import sys


class Filter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]


class Program(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]


def restrict_sockets():
    # Linux audit architecture values and native socket syscall numbers.
    architectures = {"aarch64": (0xC00000B7, 198), "x86_64": (0xC000003E, 41)}
    if platform.machine() not in architectures:
        raise RuntimeError("Assessment modes support Linux ARM64 and x86-64; no execution was started.")
    architecture, socket_call = architectures[platform.machine()]
    instructions = [
        (0x20, 0, 0, 4),                   # LD seccomp_data.arch
        (0x15, 1, 0, architecture),        # JEQ native arch; reject compat ABI
        (0x06, 0, 0, 0x80000000),          # RET KILL_PROCESS
        (0x20, 0, 0, 0),                  # LD syscall number
        (0x54, 0, 0, 0x3FFFFFFF),          # Normalize x86 x32 syscall bit
        # io_uring can create sockets without issuing the socket syscall.
        # These numbers are shared by Linux ARM64 and x86-64.
        (0x15, 0, 1, 425),
        (0x06, 0, 0, 0x00050000 | errno.EPERM),
        (0x15, 0, 1, 426),
        (0x06, 0, 0, 0x00050000 | errno.EPERM),
        (0x15, 0, 1, 427),
        (0x06, 0, 0, 0x00050000 | errno.EPERM),
        (0x15, 0, 4, socket_call),         # Only restrict socket(); private socketpair is OK
        (0x20, 0, 0, 16),                 # LD first argument (socket domain)
        (0x15, 2, 0, 2),                  # AF_INET
        (0x15, 1, 0, 10),                 # AF_INET6
        (0x06, 0, 0, 0x00050000 | errno.EPERM),
        (0x06, 0, 0, 0x7FFF0000),          # RET ALLOW
    ]
    filters = (Filter * len(instructions))(*(Filter(*entry) for entry in instructions))
    program = Program(len(filters), filters)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise OSError(ctypes.get_errno(), "Could not lock privilege escalation")
    if libc.prctl(22, 2, ctypes.byref(program), 0, 0) != 0:  # PR_SET_SECCOMP, FILTER
        raise OSError(ctypes.get_errno(), "Could not enforce assessment socket restrictions")


if __name__ == "__main__":
    try:
        restrict_sockets()
        os.execvpe(sys.argv[1], sys.argv[1:], os.environ)
    except (OSError, RuntimeError) as error:
        print("Assessment mode could not isolate execution: " + str(error), file=sys.stderr)
        sys.exit(1)
