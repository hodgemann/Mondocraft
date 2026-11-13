# Windows PowerShell 5.1: .\start.ps1 [-Port 9000] [-TimeoutSeconds 30]
[CmdletBinding()]
param([int]$Port = 0, [ValidateRange(1,120)][int]$TimeoutSeconds = 30)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\windows_launcher.ps1')
$recordFile = Join-Path $PSScriptRoot 'mondocraft.pid'
$record = $null
$launched = $false
$launchRecords = @()
try {
    if (!$PSBoundParameters.ContainsKey('Port')) {
        if ($env:PORT) { $Port = [int]$env:PORT }
        else {
            $Port = 8765
            $configFile = Join-Path $PSScriptRoot 'config.json'
            if (Test-Path -LiteralPath $configFile) {
                $config = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($null -ne $config.listen_port) { $Port = [int]$config.listen_port }
            }
        }
    }
    if ($Port -lt 1 -or $Port -gt 65535) { throw 'Port must be between 1 and 65535.' }
    $record = Read-MondocraftRecord $recordFile
    if (Test-MondocraftOwner $record $PSScriptRoot) {
        if (!(Wait-MondocraftReady $record $PSScriptRoot $TimeoutSeconds)) { throw 'The recorded server is running but did not become ready.' }
        Write-Host "Mondocraft is already running (pid $($record.pid))."
        Write-Host "Open: http://127.0.0.1:$($record.port)"
        if ($record.port -ne $Port) { Write-Host "Stop it before starting on port $Port." }
        exit 0
    }
    Remove-Item -LiteralPath $recordFile -Force -ErrorAction SilentlyContinue
    if (@(Get-MondocraftListener $Port).Count) { throw "Port $Port is in use. Stop that service or choose another port." }
    $python = Find-MondocraftPython $PSScriptRoot
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $arguments = @($python.Args) + @(('"' + (Join-Path $PSScriptRoot 'server.py') + '"'), '--port', "$Port")
    $process = Start-Process -FilePath $python.File -ArgumentList $arguments -WorkingDirectory $PSScriptRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'mondocraft.log') -RedirectStandardError (Join-Path $PSScriptRoot 'mondocraft.err.log')
    $launched = $true
    # Resolve py/venv descendants to the process that owns the listening socket.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $ready = $false
    while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        $candidates = @(Get-MondocraftLaunchProcesses $process.Id)
        $listeners = @(Get-MondocraftListener $Port)
        foreach ($candidate in $candidates) {
            $candidateRecord = New-MondocraftRecord $candidate $Port
            if (!(Test-MondocraftOwner $candidateRecord $PSScriptRoot)) { continue }
            if (!@($launchRecords | Where-Object { $_.pid -eq $candidateRecord.pid }).Count) { $launchRecords += $candidateRecord }
            if (@($listeners | Where-Object { $_.OwningProcess -eq $candidateRecord.pid }).Count) {
                $record = $candidateRecord
                $record | ConvertTo-Json -Compress | Set-Content -LiteralPath $recordFile -Encoding UTF8
                $ready = Test-MondocraftReady $record $PSScriptRoot
                if ($ready) { break }
            }
        }
        if ($ready -or !$candidates.Count) { break }
        Start-Sleep -Milliseconds 300
    }
    if (!$ready) { throw 'The server exited or did not become ready before the timeout.' }
    Write-Host "Mondocraft is running (pid $($record.pid))."
    $url = "http://127.0.0.1:$Port"
    Write-Host "Open: $url"
    Show-MondocraftUpcoming $url
} catch {
    if ($launched) {
        for ($i = $launchRecords.Count - 1; $i -ge 0; $i--) {
            $null = Stop-MondocraftOwned $launchRecords[$i] $PSScriptRoot
        }
        Remove-Item -LiteralPath $recordFile -Force -ErrorAction SilentlyContinue
    }
    [Console]::Error.WriteLine("Mondocraft failed to start: $($_.Exception.Message)")
    foreach ($log in @('mondocraft.log', 'mondocraft.err.log')) {
        $file = Join-Path $PSScriptRoot $log
        if (Test-Path -LiteralPath $file) { Get-Content -LiteralPath $file -Tail 15 -Encoding UTF8 | ForEach-Object { [Console]::Error.WriteLine($_) } }
    }
    exit 1
}
