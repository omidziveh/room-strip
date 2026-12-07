<#
launch_blackwater.ps1 - start the Blackwater HUD/game exactly once.

Deliberately not a logon item: it is a game you launch, and it borrows the strip
through the director's gameplay channel rather than owning it. The ambient mode
running underneath is never stopped, and Escape gives the strip straight back.

Single-instance is enforced twice: a named mutex serialises a rapid double
launch, and the game's own /state endpoint proves whether it is already up.
Nothing is reserved when the launch fails, and no lighting is changed.
#>
$ErrorActionPreference = 'Stop'

$here   = $PSScriptRoot
$engine = Split-Path -Parent $here
$mutex  = New-Object System.Threading.Mutex($false, 'Local\RoomStripBlackwaterLauncher')
$held   = $false
$client = New-Object System.Net.WebClient
$client.Proxy = $null

try {
    $held = $mutex.WaitOne(12000)
    if (-not $held) { throw 'Another Blackwater launch is still starting.' }

    $existing = $null
    try { $existing = $client.DownloadString('http://127.0.0.1:8093/state') | ConvertFrom-Json } catch {}
    if ($existing -and $existing.game -eq 'blackwater') { return }
    if ($existing) { throw 'Port 8093 belongs to another application. No lights were changed.' }

    # pythonw: no console window. Resolved from the venv if one exists next to the
    # repo, otherwise from PATH - the repo is not tied to a particular machine.
    $venvPy = Join-Path $engine '..\venv\Scripts\pythonw.exe'
    $python = if (Test-Path $venvPy) { (Resolve-Path $venvPy).Path } else { 'pythonw.exe' }
    $entry  = Join-Path $engine 'engine\blackwater_run.py'
    if (-not (Test-Path $entry)) { throw 'Blackwater entry point is missing from engine\.' }

    $command = '"' + $python + '" "' + $entry + '"'
    $launched = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$command}
    if ($launched.ReturnValue -ne 0) { throw ('Windows could not start Blackwater: ' + $launched.ReturnValue) }

    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 200
        try {
            $live = $client.DownloadString('http://127.0.0.1:8093/state') | ConvertFrom-Json
            if ($live.game -eq 'blackwater' -and $live.frames_sent -gt 0) { return }
        } catch {}
    }
    throw 'The controller did not become ready. See logs\blackwater.log.'
}
catch {
    $message = $_.Exception.Message
    $logDir = Join-Path $engine 'logs'
    if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
    Add-Content (Join-Path $logDir 'blackwater.log') -Value ('[launch] ' + $message)
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($message, 'Blackwater could not start') | Out-Null
    exit 1
}
finally {
    $client.Dispose()
    if ($held) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
