@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 -m contest --open-browser
  goto done
)
for %%V in (3.13 3.12) do (
  py -%%V -V >nul 2>&1
  if not errorlevel 1 (
    py -%%V -X utf8 -m contest --open-browser
    goto done
  )
)
python -c "import sys; sys.exit(sys.version_info[:2] not in ((3,12),(3,13)))" >nul 2>&1
if errorlevel 1 (
  echo Please install Python 3.12 or 3.13 and reopen this launcher.
  pause
  exit /b 1
)
python -X utf8 -m contest --open-browser
:done
if errorlevel 1 pause
