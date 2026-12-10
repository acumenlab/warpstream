param(
    [switch]$Purge
)

$ErrorActionPreference = "Continue"

$WindowsDir = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $WindowsDir ".venv\Scripts\python.exe"
$BinDir = Join-Path $env:LOCALAPPDATA "warpstream\bin"
$Shim = Join-Path $BinDir "warpstream.cmd"

. (Join-Path $PSScriptRoot "path-helpers.ps1")

# Remove the shim and PATH entry first: -Purge deletes %LOCALAPPDATA%\warpstream,
# which contains the bin directory.
if (Test-Path $Shim) {
    Remove-Item $Shim -Force
}
if (Test-Path $BinDir) {
    if (-not (Get-ChildItem -Path $BinDir -Force)) {
        Remove-Item $BinDir -Force
    }
}
try {
    Remove-UserPathEntry $BinDir
    Send-EnvironmentChanged
} catch {
    Write-Warning "Could not remove warpstream from your PATH: $($_.Exception.Message)"
}

if (Test-Path $VenvPython) {
    & $VenvPython -m warpstream uninstall
} else {
    schtasks /Delete /TN WarpStream /F 2>$null
}

$shortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\WarpStream.lnk"
if (Test-Path $shortcut) {
    Remove-Item $shortcut -Force
}

$stateDir = Join-Path $env:LOCALAPPDATA "warpstream"
$configDir = Join-Path $env:APPDATA "warpstream"
$venvDir = Join-Path $WindowsDir ".venv"

if ($Purge) {
    if (Test-Path $stateDir) { Remove-Item $stateDir -Recurse -Force }
    if (Test-Path $configDir) { Remove-Item $configDir -Recurse -Force }
    if (Test-Path $venvDir) { Remove-Item $venvDir -Recurse -Force }
}

Write-Host "WarpStream autostart removed."
if ($Purge) {
    Write-Host "Configuration, state, logs, and the local virtual environment were removed."
}
