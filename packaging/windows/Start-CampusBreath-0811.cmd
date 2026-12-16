@echo off
setlocal
set "LOCAL_RUNNER=%~dp0runtime\service\scripts\runtime\start-campus-real.ps1"
set "LOCAL_APP=%~dp0win-unpacked\GUET-Campus-Breath-0811.exe"
set "LOCAL_PYTHON=%~dp0runtime\python\python.exe"
if not exist "%LOCAL_RUNNER%" goto missing
if not exist "%LOCAL_PYTHON%" goto missing
if not exist "%LOCAL_APP%" goto missing
if /I "%~1"=="--verify-only" goto verify
if not "%~1"=="" exit /b 2
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%LOCAL_RUNNER%" -Python "%LOCAL_PYTHON%" -DesktopExe "%LOCAL_APP%"
if errorlevel 1 goto failed
exit /b 0
:verify
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%LOCAL_RUNNER%" -Python "%LOCAL_PYTHON%" -VerifyOnly
exit /b %errorlevel%
:missing
echo Missing files in the 0.8.11 folder. Keep runtime and win-unpacked next to this launcher.
if /I not "%~1"=="--verify-only" pause
exit /b 1
:failed
echo GUET campus desktop 0.8.11 did not start. See RELEASE-NOTES.md.
pause
exit /b 1
