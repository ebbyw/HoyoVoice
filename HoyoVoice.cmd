@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
title HoyoVoice
:menu
echo.
echo HoyoVoice. Press one key, without Enter.
echo 1. Try the accessibility preview. No installation, game or capture card.
echo 2. Install or repair the live reader. Requires internet and about 2 GB.
echo 3. Start the live reader and open the setup guide in your browser.
echo    The reader opens configured capture devices even when paused.
echo 4. Check the reader and show recent log messages.
echo 5. Stop the live reader. Finish any recording first.
echo Q. Close this menu. A running reader stays on.
choice /c 12345HQ /n /m "Press H to repeat the menu, 1 to 5 to choose, or Q to close."
if errorlevel 7 goto done
if errorlevel 6 goto menu
if errorlevel 5 goto stop
if errorlevel 4 goto status
if errorlevel 3 goto guide
if errorlevel 2 goto install
if errorlevel 1 goto preview
goto done

:preview
if not exist "preview\index.html" goto missing
start "" "%CD%\preview\index.html"
echo If the browser did not open, open index.html inside the preview folder.
goto menu

:install
if not exist "setup.ps1" goto missing
echo Stop a running reader before setup. Setup may install Python and FFmpeg.
choice /c YN /n /m "Press Y to install or N to go back."
if errorlevel 2 goto menu
if not errorlevel 1 goto menu
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\setup.ps1"
if errorlevel 1 goto failed
echo Installation complete. Press 3 in the menu to open the live reader.
goto menu

:guide
if not exist "%PY%" goto notready
"%PY%" hoyovoice.py guide
if errorlevel 1 goto failed
goto menu

:status
if not exist "%PY%" goto notready
"%PY%" hoyovoice.py status
"%PY%" hoyovoice.py log
goto menu

:stop
if not exist "%PY%" goto notready
"%PY%" hoyovoice.py stop
if errorlevel 1 goto failed
goto menu

:notready
echo Install the live reader with option 2 first, or try the preview with 1.
goto menu
:missing
echo Files are missing. Extract the entire source ZIP before opening HoyoVoice.cmd.
goto menu
:failed
echo The previous step failed. Review the message above before retrying.
echo The offline preview is still available with 1.
goto menu
:done
popd
endlocal
