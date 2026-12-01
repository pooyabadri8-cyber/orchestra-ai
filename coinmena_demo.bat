@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo ORCHESTRA is not installed in this folder yet: run setup.bat first.
  echo.
  pause
  exit /b 1
)
rem Build the CoinMENA demo from the saved data capture. For fresh data (VPN on): coinmena_demo.bat --live
".venv\Scripts\python.exe" -m orchestra.demo.coinmena build %*
if errorlevel 1 ( pause & exit /b 1 )
start "" "demo\coinmena\index.html"
echo.
echo To approve everything:  .venv\Scripts\python.exe -m orchestra.demo.coinmena approve --by "Your name"
pause
