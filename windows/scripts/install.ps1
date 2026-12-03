param(
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$WindowsDir = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $WindowsDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

function Find-Python {
    $known = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:ProgramFiles "Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        (Join-Path $env:ProgramFiles "Python311\python.exe")
    )
    foreach ($candidate in $known) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $resolved = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $resolved) {
            return $resolved.Trim()
        }
        $resolved = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $resolved) {
            return $resolved.Trim()
        }
    }
    return $null
}

$Python = Find-Python
if (-not $Python) {
    Write-Host "Python 3.11+ was not found."
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Install Python from https://www.python.org/downloads/windows/ and re-run this script."
    }

    $install = $Yes
    if (-not $Yes) {
        $answer = Read-Host "Install Python 3.12 with winget now? [Y/n]"
        $install = ($answer -eq "" -or $answer -match "^[Yy]")
    }
    if (-not $install) {
        throw "Python is required. Install Python 3.12, then re-run this script."
    }

    Write-Host "Installing Python 3.12 with winget..."
    winget install --id Python.Python.3.12 --exact --accept-source-agreements --accept-package-agreements --silent --scope user
    if ($LASTEXITCODE -ne 0) {
        Write-Host "User-scope install failed; retrying without --scope user..."
        winget install --id Python.Python.3.12 --exact --accept-source-agreements --accept-package-agreements --silent
    }
    $Python = Find-Python
    if (-not $Python) {
        throw "Python was installed but could not be located. Open a new terminal and re-run this script."
    }
}

Write-Host "Using Python: $Python"
& $Python -c "import sys; assert sys.version_info >= (3, 11), sys.version; print(sys.version)"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating virtual environment at $VenvDir"
    & $Python -m venv $VenvDir
}

& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -e $WindowsDir

Write-Host "Installing the per-user autostart task..."
& $VenvPython -m warpstream install

Write-Host ""
Write-Host "Running environment checks..."
& $VenvPython -m warpstream doctor

Write-Host ""
Write-Host "WarpStream is installed and starts at logon."
Write-Host "Try: .\warpstream.cmd status"
Write-Host "     .\warpstream.cmd doctor"
