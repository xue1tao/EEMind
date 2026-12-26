@echo off
setlocal
title EEMind - local workbench
pushd "%~dp0" || exit /b 1
echo EEMind - leave this window open. Press Ctrl+C to stop.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 -m eemind ui %*
    goto done
)
where py.exe >nul 2>&1
if not errorlevel 1 (
    py -3 -X utf8 -m eemind ui %*
    goto done
)
where python.exe >nul 2>&1
if not errorlevel 1 (
    python -X utf8 -m eemind ui %*
    goto done
)
rem Optional local fallback when the desktop runtime is already installed.
for /f "usebackq delims=" %%P in (`powershell.exe -NoProfile -Command "(Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*').InstallLocation"`) do (
    if exist "%%P\dependencies\python\python.exe" (
        "%%P\dependencies\python\python.exe" -X utf8 -m eemind ui %*
        goto done
    )
)
echo No Python interpreter found. Install Python 3.12 and try again.
pause
popd
exit /b 1

:done
set "code=%errorlevel%"
if not "%code%"=="0" pause
popd
exit /b %code%
