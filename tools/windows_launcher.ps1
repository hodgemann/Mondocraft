# Shared Windows PowerShell 5.1 launcher functions. Dot-source from start/stop or the mock harness.
function Find-MondocraftPython([string]$Root) {
    $candidates = @(@{File=(Join-Path $Root '.venv\Scripts\python.exe'); Args=@()},
        @{File='py'; Args=@('-3')}, @{File='python'; Args=@()}, @{File='python3'; Args=@()})
    foreach ($candidate in $candidates) {
        try {
            $candidateArgs = $candidate.Args
            $output = & $candidate.File @candidateArgs -c 'import sys; print("MONDOCRAFT_PYTHON_OK" if sys.version_info >= (3,10) else "OLD")' 2>$null
            if ($LASTEXITCODE -eq 0 -and @($output) -contains 'MONDOCRAFT_PYTHON_OK') { return $candidate }
        } catch { }
    }
    throw 'Python 3.10 or newer was not found. Install Python and the README dependencies.'
}
function Get-MondocraftProcess([int]$ProcessId) {
    Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
}
function Get-MondocraftLaunchProcesses([int]$ProcessId) {
    # py.exe and Windows venv redirectors can both put the server in a descendant.
    $p = Get-MondocraftProcess $ProcessId
    if (!$p) { return }
    $p
    foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $ProcessId" -ErrorAction SilentlyContinue)) {
        if ($child.CreationDate -ge $p.CreationDate) { Get-MondocraftLaunchProcesses $child.ProcessId }
    }
}
function New-MondocraftRecord($Process, [int]$Port) {
    if (!$Process -or !$Process.CreationDate) { return $null }
    return @{pid=$Process.ProcessId; created=$Process.CreationDate.ToUniversalTime().ToString('o'); executable=$Process.ExecutablePath; port=$Port}
}
function Test-MondocraftOwner($Record, [string]$Root) {
    try {
        if ([int]$Record.pid -lt 1 -or [int]$Record.port -lt 1 -or [int]$Record.port -gt 65535) { return $false }
        if (!$Record -or !$Record.pid -or !$Record.created -or !$Record.executable) { return $false }
        $p = Get-MondocraftProcess $Record.pid
        if (!$p -or !$p.ExecutablePath -or !$p.CreationDate) { return $false }
        $server = [regex]::Escape((Join-Path $Root 'server.py'))
        return ($p.ExecutablePath -eq $Record.executable -and
            $p.CreationDate.ToUniversalTime().ToString('o') -eq $Record.created -and
            $p.CommandLine -match ('(?:^|\s)"?' + $server + '"?(?=\s|$)') -and
            $p.CommandLine -match ('(?:^|\s)--port\s+' + $Record.port + '(?=\s|$)'))
    } catch { return $false }
}
function Read-MondocraftRecord([string]$File) {
    try { return Get-Content -LiteralPath $File -Raw | ConvertFrom-Json } catch { return $null }
}
function Get-MondocraftListener([int]$Port) {
    @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}
function Test-MondocraftReady($Record, [string]$Root) {
    if (!(Test-MondocraftOwner $Record $Root)) { return $false }
    $listeners = @(Get-MondocraftListener $Record.port)
    if (!$listeners.Count -or @($listeners | Where-Object { $_.OwningProcess -ne $Record.pid }).Count) { return $false }
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:$($Record.port)/api/batches" -TimeoutSec 2 -ErrorAction Stop
        return (Test-MondocraftOwner $Record $Root)
    } catch { return $false }
}
function Wait-MondocraftReady($Record, [string]$Root, [int]$TimeoutSeconds) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        if (Test-MondocraftReady $Record $Root) { return $true }
        if (!(Test-MondocraftOwner $Record $Root)) { return $false }
        Start-Sleep -Milliseconds 300
    }
    return $false
}
function Show-MondocraftUpcoming([string]$Url) {
    # Read the server's existing startup check; never start another check.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $upcoming = $null
    while ($timer.Elapsed.TotalSeconds -lt 10) {
        try { $upcoming = Invoke-RestMethod -Uri "$Url/api/upcoming" -TimeoutSec 2 -ErrorAction Stop } catch { }
        if ($upcoming -and $upcoming.done) { break }
        Start-Sleep -Milliseconds 400
    }
    if ($upcoming) { foreach ($note in $upcoming.notes) { Write-Host "  >> $note" } }
}
function Stop-MondocraftOwned($Record, [string]$Root) {
    if (!(Test-MondocraftOwner $Record $Root)) { return $false }
    # Obtain the process handle and compare its start time too, so a recycled PID is not killed.
    try {
        $process = Get-Process -Id $Record.pid -ErrorAction Stop
        $null = $process.Handle
        # CIM truncates creation time to microseconds; the handle keeps 100 ns ticks.
        $recordTime = [datetime]::Parse($Record.created).ToUniversalTime()
        if ([math]::Abs($process.StartTime.ToUniversalTime().Ticks - $recordTime.Ticks) -gt 9) { return $false }
        $process.Kill()
        $process.WaitForExit(5000) | Out-Null
        return $process.HasExited
    } catch { return $false }
}
