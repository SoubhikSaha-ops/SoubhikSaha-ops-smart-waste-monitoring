@echo off
title Smart Waste Monitoring Mobile GIS Server
cd /d "%~dp0"

echo ====================================================================
echo        SMART WASTE MONITORING MOBILE GIS - SERVER (saves to bins.csv)
echo ====================================================================
echo.
set "PCIP="
for /f "tokens=4" %%a in ('route print ^| findstr 0.0.0.0.*0.0.0.0 ^| findstr /v "127.0.0.1"') do (
    if not defined PCIP set "PCIP=%%a"
)
if defined PCIP (
    echo    ^>^>^> Open this URL on your Mobile:  http://%PCIP%:8000/index.html
) else (
    echo    Could not find IP. Run ipconfig and use the IPv4 Address of your Wi-Fi.
)
echo.
echo - Keep this window OPEN while using the app.
echo - Every bin update from any phone is saved in bins.csv
echo - If mobile cannot connect: run allow_firewall.bat as Administrator,
echo   or connect both PC and phone to the same hotspot.
echo ====================================================================
echo.
start "" /min cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8000/index.html"
python server.py
pause
