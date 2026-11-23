import os
import subprocess
import unittest

from experiments.protocol import REPO


@unittest.skipUnless(os.name == "nt", "PowerShell launcher regression is Windows-specific")
class BalancedLauncherTests(unittest.TestCase):
    def test_stderr_diagnostic_does_not_override_exit_status_or_leak_error_preference(self):
        path = str(REPO / "scripts/Collect-BalancedData.ps1").replace("'", "''")
        query = f"""
$ErrorActionPreference = 'Stop'
$taskTokens=$null; $taskParseErrors=$null
$taskAst=[System.Management.Automation.Language.Parser]::ParseFile('{path}',[ref]$taskTokens,[ref]$taskParseErrors)
if ($taskParseErrors.Count) {{ throw 'Launcher syntax failed' }}
$taskFunction=$taskAst.Find({{ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Test-BalancedDocker' }},$true)
Invoke-Expression $taskFunction.Extent.Text
function rtk {{ Write-Error 'diagnostic with successful exit'; $global:LASTEXITCODE=0 }}
if (-not (Test-BalancedDocker)) {{ throw 'Stderr incorrectly classified success as failure' }}
if ($ErrorActionPreference -ne 'Stop') {{ throw 'Error preference leaked' }}
function rtk {{ Write-Error 'failed native command'; $global:LASTEXITCODE=1 }}
if (Test-BalancedDocker) {{ throw 'Failed exit incorrectly classified as success' }}
if ($ErrorActionPreference -ne 'Stop') {{ throw 'Error preference leaked after failure' }}
Write-Output 'launcher native-status checks passed'
"""
        result = subprocess.run(["rtk", "proxy", "powershell", "-NoProfile", "-Command", query],
            cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(0, result.returncode, result.stdout+result.stderr)
        self.assertIn("launcher native-status checks passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
