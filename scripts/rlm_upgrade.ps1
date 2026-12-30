# Upgrades the rlm-tools-bsl Windows service: stop -> uv tool upgrade -> start. Run elevated.
param([string]$UvExe = "$env:USERPROFILE\.local\bin\uv.exe", [string]$Log = "C:\Tools\tmp\stats\rlm_upgrade.log")
$ErrorActionPreference = "Stop"
function L($m) { ("{0} {1}" -f (Get-Date -Format s), $m) | Out-File -Append -Encoding utf8 $Log; Write-Host $m }
try {
  L "stop"
  Stop-Service rlm-tools-bsl -Force
  (Get-Service rlm-tools-bsl).WaitForStatus("Stopped", "00:01:00")
  L "stopped"
  L "upgrade via $UvExe"
  $out = & $UvExe tool upgrade rlm-tools-bsl 2>&1 | Out-String
  L $out.Trim()
  L "start"
  Start-Service rlm-tools-bsl
  (Get-Service rlm-tools-bsl).WaitForStatus("Running", "00:01:00")
  L "running"
} catch {
  L ("ERROR " + $_.Exception.Message)
}
