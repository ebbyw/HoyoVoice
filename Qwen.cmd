@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if /i "%~1"=="setup" goto setup
if not exist "%PY%" goto missing
if /i "%~1"=="stop" goto stop
if not exist ".voice-lab\rtx\model\speech_tokenizer\model.safetensors" goto missing
if /i "%~1"=="realtime" goto realtime
if /i "%~1"=="start" goto start
if /i "%~1"=="benchmark" goto benchmark
if /i "%~1"=="scene" goto scene
if /i "%~1"=="shades" goto shades
echo Usage: Qwen.cmd setup ^| realtime ^| benchmark ^| scene ^| shades ^| start ^| stop
pause
exit /b 1

:setup
if not exist "%PY%" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\setup.ps1"
    if errorlevel 1 exit /b 1
)
"%PY%" -m voice_lab.setup_rtx
if errorlevel 1 exit /b 1
"%PY%" -u -m voice_lab.benchmark
if errorlevel 1 exit /b 1
rem Save the switch for this Windows user only after Qwen has produced speech.
rem setx reaches new terminals, not this one or a reader that is already running.
setx HOYOVOICE_DIALOGUE qwen >nul
if errorlevel 1 (
    echo Could not save HOYOVOICE_DIALOGUE. Use Qwen.cmd start instead.
    exit /b 1
)
echo Start HoyoVoice normally. Check Dialogue engine above Analytics on the dashboard.
exit /b 0

:realtime
"%PY%" -m voice_lab.setup_rtx --realtime
exit /b %errorlevel%

:benchmark
"%PY%" -u -m voice_lab.benchmark
exit /b %errorlevel%

:scene
"%PY%" -u -m voice_lab.benchmark --scene
exit /b %errorlevel%

:shades
"%PY%" -u -m voice_lab.benchmark --shades
exit /b %errorlevel%

:start
set "HOYOVOICE_DIALOGUE=qwen"
"%PY%" hoyovoice.py start
exit /b %errorlevel%

:stop
"%PY%" hoyovoice.py stop
exit /b %errorlevel%

:missing
echo Run Qwen.cmd setup in this folder first.
exit /b 1
