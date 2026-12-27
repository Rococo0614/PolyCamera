@echo off
setlocal
pushd "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "EXE=.venv\Scripts\python.exe"
python -c "import sys,importlib.metadata as m; assert sys.platform=='win32' and m.version('ansys-speos-core')=='0.10.0'; import ansys.speos.core" >nul 2>&1
if not errorlevel 1 (
  set "EXE=python"
  goto run
)
if exist "%EXE%" goto deps
echo Creating a local Python environment for PySpeos. Use Python 3.11 or 3.12 if available.
py -3.12 -m venv .venv 2>nul || py -3.11 -m venv .venv 2>nul || py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist "%EXE%" goto fail
:deps
"%EXE%" -c "import sys; assert sys.version_info >= (3,10); import importlib.metadata as m; assert m.version('ansys-speos-core') == '0.10.0'; import ansys.speos.core" >nul 2>&1
if not errorlevel 1 goto run
echo Installing the PySpeos client in .venv. An Internet connection is required on first use.
"%EXE%" -m pip install ansys-speos-core==0.10.0
if errorlevel 1 goto fail
:run
"%EXE%" start.py %1
if errorlevel 1 goto fail
popd
pause
exit /b 0
:fail
echo The operation did not complete. See README.md for setup and desktop alternatives.
popd
pause
exit /b 1
