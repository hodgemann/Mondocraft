# Mock harness, Windows PowerShell 5.1: powershell -NoProfile -File tools\test_windows_launcher.ps1
# No real server, HTTP requests, private files or process termination.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_launcher.ps1')
function Assert($Condition, $Message) { if (!$Condition) { throw $Message } }
$root = 'C:\Mondocraft space\project'
$created = [datetime]'2026-11-10T12:00:00Z'
$record = @{pid=123; created=$created.ToUniversalTime().ToString('o'); executable='C:\Python space\python.exe'; port=9000}
$script:fake = [pscustomobject]@{ExecutablePath=$record.executable; CreationDate=$created; CommandLine='"C:\Python space\python.exe" "C:\Mondocraft space\project\server.py" --port 9000'}
function Get-MondocraftProcess { param($ProcessId) return $script:fake }
Assert (Test-MondocraftOwner $record $root) 'Quoted paths with spaces must match.'
$script:fake.CommandLine = 'python C:\other\server.py --port 9000'
Assert (!(Test-MondocraftOwner $record $root)) 'Another server must not match.'
$script:fake.CommandLine = 'python "C:\Mondocraft space\project\server.py" --port 90000'
Assert (!(Test-MondocraftOwner $record $root)) 'A different port must not match.'
$script:fake.CommandLine = 'python "C:\Mondocraft space\project\server.py" --port 9000'
$script:fake.CreationDate = $created.AddSeconds(1)
Assert (!(Test-MondocraftOwner $record $root)) 'A reused PID must not match.'
Assert (!(Test-MondocraftOwner @{pid='invalid'} $root)) 'Malformed PID records must be stale.'
Assert (!(Stop-MondocraftOwned $record $root)) 'A reused PID must never reach Kill.'
$script:fake.CreationDate = $created
function Get-MondocraftListener { param($Port) return [pscustomobject]@{OwningProcess=999} }
function Invoke-RestMethod { throw 'HTTP must not be reached for an unrelated listener.' }
Assert (!(Test-MondocraftReady $record $root)) 'An unrelated HTTP service must not count as ready.'
function Get-MondocraftListener { param($Port) return [pscustomobject]@{OwningProcess=123} }
# No timeout: a server still loading its history is waited for, and one that exits stops the wait.
$script:tries = 0
function Invoke-RestMethod { $script:tries++; if ($script:tries -lt 3) { throw 'Mock: still loading' }; return @{} }
$ready = Wait-MondocraftReady $record $root
Assert ($ready -and $ready.pid -eq 123 -and $script:tries -eq 3) 'A slow server must be waited for until it is ready.'
function Invoke-RestMethod { $script:fake.CommandLine = 'python C:\other\server.py --port 9000'; throw 'Mock readiness failure' }
Assert (!(Wait-MondocraftReady $record $root)) 'A server that exits before it is ready must not count as ready.'
$script:fake.CommandLine = 'python "C:\Mondocraft space\project\server.py" --port 9000'
# A listening server of this folder is found by its port when the PID record was lost; another folder's is not.
$script:fake | Add-Member NoteProperty ProcessId 123
$found = Find-MondocraftListening 9000 $root
Assert ($found -and $found.pid -eq 123 -and $found.port -eq 9000) 'A listening server of this folder must be found without a record.'
$script:fake.CommandLine = 'python C:\other\server.py --port 9000'
Assert (!(Find-MondocraftListening 9000 $root)) 'Another folder''s server must not be found.'
$script:fake.CommandLine = 'python "C:\Mondocraft space\project\server.py" --port 9000'
$script:fake.PSObject.Properties.Remove('ProcessId')
# The port: PORT first, then Options (config.json), then 8765.
$savedPort = $env:PORT
$env:PORT = '9100'
Assert ((Get-MondocraftPort 'C:\nonexistent mock root') -eq 9100) 'PORT must win.'
Remove-Item Env:\PORT
Assert ((Get-MondocraftPort 'C:\nonexistent mock root') -eq 8765) 'Without PORT or config.json the port must be 8765.'
if ($null -ne $savedPort) { $env:PORT = $savedPort }
function Invoke-RestMethod { return @{} }
Assert (Test-MondocraftReady $record $root) 'Owned listener and successful HTTP must be ready.'
# Stop uses a process handle and checks its start time before invoking Kill.
$script:killCalled = $false
$script:handleProcess = [pscustomobject]@{Handle=42; StartTime=$created; HasExited=$true}
$script:handleProcess | Add-Member ScriptMethod Kill { $script:killCalled = $true }
$script:handleProcess | Add-Member ScriptMethod WaitForExit { param($Milliseconds) return $true }
function Get-Process { param($Id) return $script:handleProcess }
Assert (Stop-MondocraftOwned $record $root) 'An owned process must stop.'
Assert $script:killCalled 'An owned handle must receive Kill.'
$script:killCalled = $false
$script:handleProcess.StartTime = $created.AddSeconds(1)
Assert (!(Stop-MondocraftOwned $record $root)) 'PID reuse between CIM and handle lookup must be rejected.'
Assert (!$script:killCalled) 'A reused process handle must never receive Kill.'
Remove-Item Function:\Get-Process
# Mock command names take precedence over PATH executables; exercise all Python fallback probes.
$script:calls = @()
function global:python { $script:calls += 'python'; $global:LASTEXITCODE = 0; 'Store alias' }
function global:python3 { $script:calls += 'python3'; $global:LASTEXITCODE = 0; 'MONDOCRAFT_PYTHON_OK' }
function global:py { $script:calls += "py $($args[0])"; $global:LASTEXITCODE = 0; 'OLD' }
$selected = Find-MondocraftPython 'C:\nonexistent mock root'
Assert ($selected.File -eq 'python3') 'Old Python and aliases must be rejected.'
Assert ($script:calls[0] -eq 'py -3') 'The py launcher must receive -3.'
function global:py { $global:LASTEXITCODE = 0; 'MONDOCRAFT_PYTHON_OK' }
$selected = Find-MondocraftPython 'C:\nonexistent mock root'
Assert ($selected.File -eq 'py' -and $selected.Args[0] -eq '-3') 'A valid py launcher must win over global python.'
Remove-Item Function:\python, Function:\python3, Function:\py
Write-Host 'Windows launcher mock checks passed.'
# Parse entry scripts without executing them, and check native CIM/start-time precision read-only.
foreach ($name in @('start.ps1', 'stop.ps1')) {
    $tokens = $null; $errors = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path (Split-Path $PSScriptRoot) $name), [ref]$tokens, [ref]$errors)
    Assert (!$errors.Count) "PowerShell parse failure: $name $errors"
}
$native = Get-CimInstance Win32_Process -Filter "ProcessId = $PID"
$nativeProcess = Get-Process -Id $PID
Assert ([math]::Abs($native.CreationDate.ToUniversalTime().Ticks - $nativeProcess.StartTime.ToUniversalTime().Ticks) -le 9) 'Native timestamps must agree to CIM microsecond precision.'
Write-Host 'Entry scripts parse in PowerShell 5.1; native process creation timestamps agree.'
