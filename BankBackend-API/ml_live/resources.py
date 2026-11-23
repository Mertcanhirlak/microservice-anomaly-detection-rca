"""Cheap read-only process accounting; no subprocesses in measurement windows."""

import ctypes
from ctypes import wintypes
import os
import time


def sample(pid):
    if os.name != "nt":
        return {"pid": pid, "available": False, "reason": "Windows process accounting required"}
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid)
    if not handle:
        return {"pid": pid, "available": False, "reason": "process unavailable"}
    class Memory(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    *[(name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize",
                      "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                      "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]]
    try:
        values = [wintypes.FILETIME() for _ in range(4)]
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
        kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Memory), wintypes.DWORD]
        memory = Memory()
        memory.cb = ctypes.sizeof(memory)
        if not kernel.GetProcessTimes(handle, *[ctypes.byref(v) for v in values]) or not kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb):
            return {"pid": pid, "available": False, "reason": "accounting read failed"}
        ticks = lambda v: (v.dwHighDateTime << 32) | v.dwLowDateTime
        return {"pid": pid, "available": True, "observed_unix_ns": str(time.time_ns()),
                "created_100ns": str(ticks(values[0])), "cpu_seconds": (ticks(values[2]) + ticks(values[3])) / 1e7,
                "working_set_bytes": memory.WorkingSetSize, "peak_working_set_bytes": memory.PeakWorkingSetSize}
    finally:
        kernel.CloseHandle(handle)
