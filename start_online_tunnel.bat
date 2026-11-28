@echo off
title Smart Waste Mobile GIS Online Tunnel (Mobile Access)
cd /d "%~dp0"

echo ====================================================================
echo        SMART WASTE MONITORING MOBILE GIS - ONLINE MOBILE ACCESS
echo ====================================================================
echo.
echo IMPORTANT: Run this file by DOUBLE-CLICKING it in File Explorer.
echo            Do NOT run it from VS Code (Run Code / Code Runner).
echo.
echo 1. Starting Smart Waste server on Port 8000 in a new window...
start "Smart Waste Local Server" cmd /k python server.py
timeout /t 3 /nobreak >nul

echo.
echo 2. Creating secure public link for your mobile...
echo    (Works on any mobile 4G / 5G / Wi-Fi, no firewall changes needed)
echo.
echo ====================================================================
echo Wait a few seconds. Open the https link shown below on your phone.
echo ====================================================================
echo.
ssh -p 443 -R0:localhost:8000 -o StrictHostKeyChecking=no -o ServerAliveInterval=30 a.pinggy.io
pause
