# Windows PowerShell 5.1: .\stop.ps1
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\windows_launcher.ps1')
$recordFile = Join-Path $PSScriptRoot 'mondocraft.pid'
$record = Read-MondocraftRecord $recordFile
$hadRecord = Test-Path -LiteralPath $recordFile
# This folder's server listening on the port: found by its port when the record was lost, and stopped as well when
# the record names the py.exe or venv launcher that started it.
$port = if (Test-MondocraftOwner $record $PSScriptRoot) { [int]$record.port } else { $null }
if (!$port) { try { $port = Get-MondocraftPort $PSScriptRoot } catch { $port = $null } }
$listening = if ($port) { Find-MondocraftListening $port $PSScriptRoot } else { $null }
$targets = @(@($record, $listening) | Where-Object { Test-MondocraftOwner $_ $PSScriptRoot })
if ($targets.Count -eq 2 -and $targets[0].pid -eq $targets[1].pid) { $targets = @($targets[0]) }
if ($targets.Count) {
    # The listening server first, then the launcher that waits on it
    for ($i = $targets.Count - 1; $i -ge 0; $i--) {
        # one that has already gone (a launcher exits with its server) counts as stopped
        if (!(Stop-MondocraftOwned $targets[$i] $PSScriptRoot) -and (Test-MondocraftOwner $targets[$i] $PSScriptRoot)) {
            [Console]::Error.WriteLine('Mondocraft could not be stopped. The PID record was kept.')
            exit 1
        }
    }
    Remove-Item -LiteralPath $recordFile -Force -ErrorAction SilentlyContinue
    Write-Host 'Mondocraft stopped.'
} else {
    Remove-Item -LiteralPath $recordFile -Force -ErrorAction SilentlyContinue
    if ($hadRecord) { Write-Host 'Removed a stale PID record. No process was stopped.' }
    else { Write-Host 'Mondocraft is not running.' }
}
