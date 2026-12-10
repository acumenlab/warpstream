param(
    [switch]$Yes,
    [switch]$NoPath
)

$ErrorActionPreference = "Stop"
$WindowsDir = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $WindowsDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$BinDir = Join-Path $env:LOCALAPPDATA "warpstream\bin"
$Shim = Join-Path $BinDir "warpstream.cmd"
$Wrapper = Join-Path $WindowsDir "warpstream.cmd"

. (Join-Path $PSScriptRoot "path-helpers.ps1")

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

function Install-Shim {
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
    $lines = @(
        "@echo off",
        "call `"$Wrapper`" %*",
        "exit /b %ERRORLEVEL%"
    )
    Set-Content -Path $Shim -Value $lines -Encoding ASCII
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

$PathReady = $false
if ($NoPath) {
    Write-Host ""
    Write-Host "Skipping the user PATH shim because -NoPath was passed."
} else {
    Write-Host ""
    Write-Host "Adding the warpstream command to your user PATH..."
    try {
        Install-Shim
        Add-UserPathEntry $BinDir
        if ($env:PATH) {
            $env:PATH = "$env:PATH;$BinDir"
        } else {
            $env:PATH = $BinDir
        }
        Send-EnvironmentChanged
        $PathReady = $true
        Write-Host "Installed the shim at $Shim"

        $resolved = Get-Command warpstream -ErrorAction SilentlyContinue
        $venvScripts = Join-Path $VenvDir "Scripts"
        if (
            $resolved -and
            $resolved.Source -and
            $resolved.Source -ine $Shim -and
            -not $resolved.Source.StartsWith($venvScripts, [System.StringComparison]::OrdinalIgnoreCase)
        ) {
            Write-Warning "Another 'warpstream' command is already on your PATH at $($resolved.Source); it may take precedence."
        }
    } catch {
        Write-Warning "Could not add warpstream to your user PATH: $($_.Exception.Message)"
    }
}

Write-Host ""
Write-Host "Running environment checks..."
& $VenvPython -m warpstream doctor

Write-Host ""
Write-Host "WarpStream is installed and starts at logon."
Write-Host "The background service is already running; use 'run' only for foreground debugging."
Write-Host ""
if ($PathReady) {
    Write-Host "The 'warpstream' command is on your user PATH. Check it any time with:"
    Write-Host "  warpstream doctor"
    Write-Host "  warpstream status"
    Write-Host ""
    Write-Host "New terminals pick it up automatically. The wrapper also works directly:"
    Write-Host "  & `"$Wrapper`" doctor"
    Write-Host ""
    Write-Host "If you move the repository, re-run this installer to refresh the shim."
} else {
    Write-Host "Run commands with the wrapper's full path:"
    Write-Host "  & `"$Wrapper`" doctor"
    Write-Host "  & `"$Wrapper`" status"
    Write-Host ""
    Write-Host "Or change to the install folder first:"
    Write-Host "  cd `"$WindowsDir`""
    Write-Host "  .\warpstream.cmd doctor"
}
