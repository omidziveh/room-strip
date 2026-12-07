<#
wled_mode.ps1 - switch the ambient engine to a named mode.

    .\wled_mode.ps1 -Mode desk
    .\wled_mode.ps1 -Mode music -PreserveStartup

Each mode is a supervised restart loop under scripts\run_<mode>.cmd, started
through a hidden .vbs so no console window appears. Only one mode runs at a time:
everything else is stopped first.

A mode is a *process*, so switching means "stop the old one, start the new one".
Nothing here talks to the strip - the director owns the single socket, and the
modes stream to it.

-Mode off      stop every mode and leave the strip to WLED's own state.
-PreserveStartup  do not make this the logon mode.

Notes
  * Killing the python process alone is not enough: run_*.cmd is a restart loop
    and would resurrect the old mode in ~3 s, so the wrapper tree is killed too.
  * 'blackwater' is not a mode in that sense - it borrows the strip through the
    director's gameplay channel while you play, and the ambient mode underneath
    keeps running. It is launched, never swapped in.
#>
param(
    [ValidateSet('music','screen','desk','attract','rainbow','gamebow','beat',
                 'game','play','dino','blackwater','off')]
    [Parameter(Mandatory=$true)][string]$Mode,
    [switch]$PreserveStartup,
    [string]$OnlyIfCurrent = ''
)

$ErrorActionPreference = 'SilentlyContinue'
$engine   = Split-Path -Parent $PSScriptRoot          # repo root
$scripts  = $PSScriptRoot
$statef   = Join-Path $engine 'current_mode.txt'

function Read-Mode {
    if (Test-Path $statef) { return (Get-Content $statef -Raw).Trim() }
    return ''
}

if ($OnlyIfCurrent -and ((Read-Mode) -ne $OnlyIfCurrent)) { return }

# --- blackwater: a game that borrows the strip, not a mode that owns it --------
if ($Mode -eq 'blackwater') {
    try {
        $running = (Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8093/state' -TimeoutSec 1).Content |
                   ConvertFrom-Json
        if ($running -and $running.game -eq 'blackwater') {
            Write-Output 'blackwater already running'
            return
        }
    } catch {}
    $cmd = 'wscript.exe "' + (Join-Path $scripts 'launch_blackwater.vbs') + '"'
    Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd } | Out-Null
    Write-Output 'blackwater launched; ambient lighting untouched'
    return
}

# --- stop whatever is running --------------------------------------------------
$pattern = 'run_(screen|dance|desk|attract|rainbow|gamebow|beat|game|play|dino)\.cmd'
# A mode switch during play wins over the game: blackwater is in this list on
# purpose, so switching to desk mid-dive hands the strip back immediately.
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -in @('python.exe','pythonw.exe') -and
     $_.CommandLine -match 'screen\.py|dance\.py|desk\.py|attract\.py|rainbow\.py|beat\.py|game\.py|dino\.py|blackwater\.py|blackwater_run\.py') -or
    ($_.Name -eq 'cmd.exe' -and $_.CommandLine -match $pattern)
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# Release the MODE's native claim: attract and rainbow let the ESP32 draw the look
# on its own clock, so the look outlives its python process by NATIVE_STALE_S and
# would outrank the mode that just started. Clearing it makes the switch instant.
# The body's claim is deliberately NOT cleared - it is not a mode.
try {
    Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8095/native/clear' -Method Post `
        -Body '{"id":"mode"}' -ContentType 'application/json' -TimeoutSec 1 | Out-Null
} catch {}

if ($Mode -eq 'off') {
    Set-Content -Path $statef -Value 'off'
    Write-Output 'engine stopped'
    return
}

# --- start the new one ---------------------------------------------------------
$launcher = switch ($Mode) {
    'music'   { 'launch_dance.vbs' }
    'desk'    { 'launch_desk.vbs' }
    'attract' { 'launch_attract.vbs' }
    'rainbow' { 'launch_rainbow.vbs' }
    'gamebow' { 'launch_gamebow.vbs' }
    'beat'    { 'launch_beat.vbs' }
    'game'    { 'launch_game.vbs' }
    'play'    { 'launch_play.vbs' }
    'dino'    { 'launch_dino.vbs' }
    default   { 'launch_screen.vbs' }
}
$cmd = 'wscript.exe "' + (Join-Path $scripts $launcher) + '"'
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd } | Out-Null

# Logon mode: a shortcut to the launcher in the user's Startup folder. Resolved
# through the shell, never hardcoded, so this works on any Windows account.
if (-not $PreserveStartup) {
    $startup = [Environment]::GetFolderPath('Startup')
    if (Test-Path $startup) {
        Copy-Item (Join-Path $scripts $launcher) (Join-Path $startup 'RoomStripMode.vbs') -Force
    }
}
Set-Content -Path $statef -Value $Mode
Write-Output ("mode -> " + $Mode)
