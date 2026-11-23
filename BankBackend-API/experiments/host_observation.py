"""Read-only host snapshots taken outside measurement intervals."""

from datetime import datetime, timezone
import json
import os
import subprocess

QUERY = r"""
$ErrorActionPreference = 'Stop'
$taskCpu = Get-CimInstance Win32_Processor
$taskOs = Get-CimInstance Win32_OperatingSystem
[pscustomobject]@{
    cpu_load_percent = ($taskCpu | Measure-Object LoadPercentage -Average).Average
    logical_processors = ($taskCpu | Measure-Object NumberOfLogicalProcessors -Sum).Sum
    total_memory_bytes = [long]$taskOs.TotalVisibleMemorySize * 1024
    free_memory_bytes = [long]$taskOs.FreePhysicalMemory * 1024
} | ConvertTo-Json -Compress
"""


def observe():
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(["rtk", "proxy", "powershell", "-NoProfile", "-Command", QUERY],
                                capture_output=True, text=True, encoding="utf-8", timeout=15, creationflags=flags)
        if result.returncode:
            return {"observed_at_utc": timestamp, "available": False, "error": "Host resource query failed"}
        values = json.loads(result.stdout)
        if not (0 <= values["cpu_load_percent"] <= 100 and
                0 <= values["free_memory_bytes"] <= values["total_memory_bytes"]):
            raise ValueError("Invalid host resource values")
        return {"observed_at_utc": timestamp, "available": True, **values}
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
        return {"observed_at_utc": timestamp, "available": False, "error": type(error).__name__}
