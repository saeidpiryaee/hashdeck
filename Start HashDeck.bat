@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem A packaged build placed next to this file always wins.
if exist "HashDeck.exe" (
  start "" "HashDeck.exe"
  exit /b 0
)

set "VENV=.venv"
set "PYEXE="

if exist "%VENV%\Scripts\python.exe" goto have_venv

rem Find Python 3: the py launcher first, then python on PATH.
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -m venv "%VENV%"
) else (
  where python >nul 2>&1
  if errorlevel 1 goto no_python
  python -m venv "%VENV%"
)
if not exist "%VENV%\Scripts\python.exe" goto venv_failed

echo First run: installing HashDeck dependencies. This can take a minute...
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip >nul
"%VENV%\Scripts\python.exe" -m pip install -r requirements.txt

:have_venv
if exist "%VENV%\Scripts\pythonw.exe" (
  start "" "%VENV%\Scripts\pythonw.exe" app.py
) else (
  start "" "%VENV%\Scripts\python.exe" app.py
)
exit /b 0

:no_python
echo.
echo Python 3 was not found on this computer.
echo Install it from https://www.python.org/downloads/windows/ and tick
echo "Add python.exe to PATH" during setup, then double-click this file again.
echo.
pause
exit /b 1

:venv_failed
echo.
echo Could not create the Python environment in "%VENV%".
echo Delete the .venv folder and try again.
echo.
pause
exit /b 1
