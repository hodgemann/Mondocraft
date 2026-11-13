# Windows PowerShell 5.1: .\stop.ps1
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\windows_launcher.ps1')
$recordFile = Join-Path $PSScriptRoot 'mondocraft.pid'
$record = Read-MondocraftRecord $recordFile
if (Test-MondocraftOwner $record $PSScriptRoot) {
    if (!(Stop-MondocraftOwned $record $PSScriptRoot)) {
        [Console]::Error.WriteLine('Mondocraft could not be stopped. The PID record was kept.')
        exit 1
    }
    Remove-Item -LiteralPath $recordFile -Force -ErrorAction SilentlyContinue
    Write-Host 'Mondocraft stopped.'
} else {
    $hadRecord = Test-Path -LiteralPath $recordFile
    Remove-Item -LiteralPath $recordFile -Force -ErrorAction SilentlyContinue
    if ($hadRecord) { Write-Host 'Removed a stale PID record. No process was stopped.' }
    else { Write-Host 'Mondocraft is not running.' }
}
