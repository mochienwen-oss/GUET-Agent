@echo off
setlocal
set "GUET_RUNNER=%~dp0runtime\service\scripts\runtime\start-campus-full.py"
if not defined GUET_FULL_PYTHON if exist "D:\condaenvs\agent\python.exe" set "GUET_FULL_PYTHON=D:\condaenvs\agent\python.exe"
if not defined GUET_FULL_PYTHON goto missing
if not exist "%GUET_FULL_PYTHON%" goto missing
if not exist "%GUET_RUNNER%" goto missing
if /I "%~1"=="--verify-only" goto verify
if /I "%~1"=="--test-dashscope" goto probe
if not "%~1"=="" exit /b 2
"%GUET_FULL_PYTHON%" -I -B "%GUET_RUNNER%"
if errorlevel 1 goto failed
exit /b 0
:verify
"%GUET_FULL_PYTHON%" -I -B "%GUET_RUNNER%" --verify-only
exit /b %errorlevel%
:probe
"%GUET_FULL_PYTHON%" -I -B "%GUET_RUNNER%" --test-dashscope
if errorlevel 1 goto failed
exit /b 0
:missing
echo Missing the prepared full-backend Python environment or the matching 0.9.1 package.
echo Keep win-unpacked and runtime beside the launcher. See README-0.9.1.txt.
if /I not "%~1"=="--verify-only" pause
exit /b 1
:failed
echo The 0.9.1 desktop preview could not start. See README-0.9.1.txt.
pause
exit /b 1
