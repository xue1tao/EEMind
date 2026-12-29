@echo off
setlocal
title EEMind - Offline verification
pushd "%~dp0" || exit /b 1
set "show=--open"
if /i "%~1"=="--no-browser" set "show="
set "app=EEMind-Windows-x64"
if exist "BUNDLE.json" if not exist "%app%\" goto missing
if not exist "%app%\" goto source
if not exist "%app%\runtime\python.exe" goto missing
set "out=%LOCALAPPDATA%\EEMind\artifacts"
if defined EEMIND_OUTPUT_DIR set "out=%EEMIND_OUTPUT_DIR%"
"%app%\runtime\python.exe" -B -X utf8 tools\judge.py --verify-bundle --exe "%app%\EEMind.exe" --out "%out%" %show%
goto done
:source
where py.exe >nul 2>&1
if errorlevel 1 goto python
py -3 -X utf8 -m tools.judge %show%
goto done
:python
where python.exe >nul 2>&1
if errorlevel 1 goto missing
python -X utf8 -m tools.judge %show%
goto done
:missing
echo Extract the full Windows contest bundle or install Python 3.12 for source mode.
set "rc=1"
goto finish
:done
set "rc=%errorlevel%"
:finish
popd
if defined show pause
exit /b %rc%
