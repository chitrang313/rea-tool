@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1

if not exist "src\apk_extractor\main.py" (
    echo [REA] Place start.bat in the project root beside the src folder. 1>&2
    popd
    exit /b 1
)

set "PYTHONPATH=%CD%\src"
set "PYTHONUNBUFFERED=1"
set "REA_PYTHON="
if exist ".venv\Scripts\python.exe" set "REA_PYTHON=.venv\Scripts\python.exe"
if not defined REA_PYTHON if exist "runtime\python.exe" set "REA_PYTHON=runtime\python.exe"
if not defined REA_PYTHON (
    where.exe python.exe >nul 2>&1 && set "REA_PYTHON=python.exe"
)
if not defined REA_PYTHON (
    echo [REA] Python was not found. Use the portable package or set up a Python 3.11+ virtual environment. 1>&2
    popd
    exit /b 1
)

echo [REA] Starting APK and IL2CPP Extractor with %REA_PYTHON%
if /i "%~1"=="--self-test" (
    "%REA_PYTHON%" -B -u -m apk_extractor.main --portable --self-test
) else (
    "%REA_PYTHON%" -B -u -m apk_extractor.main
)
set "REA_EXIT=%ERRORLEVEL%"
if not "%REA_EXIT%"=="0" echo [REA] Application exited with code %REA_EXIT%. See the error above. 1>&2
popd
exit /b %REA_EXIT%
