@echo off
setlocal
set "HERE=%~dp0"
if not exist "%HERE%.venv\Scripts\python.exe" (
    echo WarpStream is not installed. Run "%HERE%scripts\install.ps1" first.
    exit /b 1
)
"%HERE%.venv\Scripts\python.exe" -m warpstream %*
