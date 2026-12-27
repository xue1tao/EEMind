@echo off
setlocal
if not exist "%~dp0EEMind-Windows-x64\" goto source
"%~dp0EEMind-Windows-x64\EEMind.exe" ui %*
exit /b %errorlevel%
:source
call "%~dp0EEMind.cmd" %*
exit /b %errorlevel%
