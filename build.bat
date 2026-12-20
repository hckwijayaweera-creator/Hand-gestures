@echo off
REM Builds HandGestureControl-Setup.exe on Windows.
REM Needs: Python 3.11 (64-bit, from python.org) and Inno Setup 6 (https://jrsoftware.org/isdl.php)
setlocal
cd /d "%~dp0"

py -3.11 --version >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 was not found. Install it from https://www.python.org/downloads/ and tick "Add to PATH".
  exit /b 1
)

py -3.11 -m venv .venv || exit /b 1
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip || exit /b 1
pip install -r requirements.txt pyinstaller || exit /b 1
python tools\make_icon.py || exit /b 1

pyinstaller --noconfirm --clean --windowed --name HandGestureControl ^
  --icon assets\icon.ico --collect-all mediapipe --add-data "assets;assets" app\main.py || exit /b 1

set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" (
  echo.
  echo Inno Setup 6 not found - install it from https://jrsoftware.org/isdl.php and run this file again.
  echo The portable app is already built in dist\HandGestureControl\HandGestureControl.exe
  exit /b 1
)
"%ISCC%" installer\HandGestureControl.iss || exit /b 1

echo.
echo DONE: Output\HandGestureControl-Setup.exe
