# Windows PowerShell 5.1: .\start.ps1 [-Port 9000]
[CmdletBinding()]
param([int]$Port = 0)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tools\windows_launcher.ps1')
$recordFile = Join-Path $PSScriptRoot 'mondocraft.pid'
$record = $null
$launched = $false
$launchRecords = @()
try {
    if (!$PSBoundParameters.ContainsKey('Port')) { $Port = Get-MondocraftPort $PSScriptRoot }
    if ($Port -lt 1 -or $Port -gt 65535) { throw 'Port must be between 1 and 65535.' }
    $record = Read-MondocraftRecord $recordFile
    if (!(Test-MondocraftOwner $record $PSScriptRoot)) {
        # A server of this folder already listening without a record (one an earlier start lost) is adopted, not started twice
        $record = Find-MondocraftListening $Port $PSScriptRoot
    }
    if ($record) {
        $ready = Wait-MondocraftReady $record $PSScriptRoot
        if (!$ready) { throw 'The recorded server exited before it was ready.' }
        $ready | ConvertTo-Json -Compress | Set-Content -LiteralPath $recordFile -Encoding UTF8
        Write-Host "Mondocraft is already running (pid $($ready.pid))."
        Write-Host "Open: http://127.0.0.1:$($ready.port)"
        if ($ready.port -ne $Port) { Write-Host "Stop it before starting on port $Port." }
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
    # The server opens its port only after loading the history, which checks every output file: wait for as long as
    # it runs, since it exits on a real failure. py.exe and venv redirectors start it as a descendant; the deepest
    # process running this folder's server.py is recorded from the start, so stop.ps1 finds a server still loading,
    # and the one that owns the listening socket replaces it.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $ready = $false
    $said = $false
    while ($true) {
        $candidates = @(Get-MondocraftLaunchProcesses $process.Id)
        if (!$candidates.Count) { break }
        $listeners = @(Get-MondocraftListener $Port)
        $server = $null
        $listening = $false
        foreach ($candidate in $candidates) {
            $candidateRecord = New-MondocraftRecord $candidate $Port
            if (!(Test-MondocraftOwner $candidateRecord $PSScriptRoot)) { continue }
            if (!@($launchRecords | Where-Object { $_.pid -eq $candidateRecord.pid }).Count) { $launchRecords += $candidateRecord }
            $server = $candidateRecord
            if (@($listeners | Where-Object { $_.OwningProcess -eq $candidateRecord.pid }).Count) { $listening = $true; break }
        }
        if ($server -and (!$record -or $record.pid -ne $server.pid)) {
            $record = $server
            $record | ConvertTo-Json -Compress | Set-Content -LiteralPath $recordFile -Encoding UTF8
        }
        if ($listening -and (Test-MondocraftReady $record $PSScriptRoot)) { $ready = $true; break }
        if (!$said -and $timer.Elapsed.TotalSeconds -ge 5) {
            Write-MondocraftLoading $(if ($record) { $record.pid } else { $process.Id }); $said = $true
        }
        Start-Sleep -Milliseconds 300
    }
    if (!$ready) { throw 'The server exited before it was ready.' }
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
