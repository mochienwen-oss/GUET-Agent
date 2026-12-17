@echo off
setlocal
set "GUET_PY=%~dp0runtime\python\python.exe"
set "GUET_RUNNER=%~dp0runtime\service\scripts\runtime\start-campus-full.py"
if not exist "%GUET_PY%" exit /b 2
if not exist "%GUET_RUNNER%" exit /b 2
set "PATH=%~dp0runtime\python;%PATH%"
"%GUET_PY%" -I -B "%GUET_RUNNER%" %*
exit /b %errorlevel%
