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
function Get-MondocraftPort([string]$Root) {
    # PORT, else the port saved in Options, else 8765: the same order as start.sh and stop.sh.
    if ($env:PORT) { return [int]$env:PORT }
    $configFile = Join-Path $Root 'config.json'
    if (Test-Path -LiteralPath $configFile) {
        $config = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($null -ne $config.listen_port) { return [int]$config.listen_port }
    }
    return 8765
}
function Find-MondocraftListening([int]$Port, [string]$Root) {
    # The server.py of this folder listening on the port, as a record: one whose PID record was lost or names its launcher.
    foreach ($listener in @(Get-MondocraftListener $Port)) {
        $candidate = New-MondocraftRecord (Get-MondocraftProcess $listener.OwningProcess) $Port
        if ($candidate -and (Test-MondocraftOwner $candidate $Root)) { return $candidate }
    }
    return $null
}
function Write-MondocraftLoading([int]$ProcessId) {
    Write-Host "Mondocraft is loading its history (pid $ProcessId)..."
}
function Wait-MondocraftReady($Record, [string]$Root) {
    # The server opens its port only after loading the history, which checks every output file, so this waits for as
    # long as the recorded process lives: it exits on a real failure. Returns the ready server's record, which is the
    # listening child when the record names a py.exe or venv launcher, or $null once the process has gone.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $said = $false
    while ($true) {
        if (Test-MondocraftReady $Record $Root) { return $Record }
        $listening = Find-MondocraftListening $Record.port $Root
        if ($listening -and (Test-MondocraftReady $listening $Root)) { return $listening }
        if (!(Test-MondocraftOwner $Record $Root)) { return $null }
        if (!$said -and $timer.Elapsed.TotalSeconds -ge 5) { Write-MondocraftLoading $Record.pid; $said = $true }
        Start-Sleep -Milliseconds 300
    }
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
        # Kill ends it at once; waiting until it has gone means its port is free when this returns
        $process.WaitForExit() | Out-Null
        return $process.HasExited
    } catch { return $false }
}
