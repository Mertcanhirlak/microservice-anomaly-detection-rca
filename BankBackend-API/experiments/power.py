"""Prevent Windows idle sleep for this thread only; never change saved power settings."""
import ctypes
import platform
from contextlib import contextmanager

CONTINUOUS = 0x80000000
SYSTEM_REQUIRED = 0x00000001


def set_execution_state(flags):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    call = kernel.SetThreadExecutionState
    call.argtypes = [ctypes.c_uint32]
    call.restype = ctypes.c_uint32
    return call(flags)


@contextmanager
def keep_awake():
    if platform.system() != "Windows":
        yield {"idle_sleep_inhibited": False, "reason": "Windows-only idle sleep protection"}
        return
    previous = set_execution_state(CONTINUOUS | SYSTEM_REQUIRED)
    if not previous:
        raise OSError("Windows idle-sleep inhibition failed; collection was not started")
    try:
        yield {"idle_sleep_inhibited": True, "scope": "calling thread lifetime; display may turn off; manual sleep remains possible"}
    finally:
        if not set_execution_state(CONTINUOUS):
            raise OSError("Could not release thread idle-sleep requirement")
