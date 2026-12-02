@echo off
rem Double-click launcher for Windows. All the logic is in launch.py.
setlocal
cd /d "%~dp0"
set "PY="
python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  echo Python was not found. Install Python 3 from the Microsoft Store or your company software portal, then run this file again.
  pause
  exit /b 1
)
%PY% "%~dp0launch.py" %*
if errorlevel 1 pause
