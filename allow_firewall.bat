@echo off
title Allow Port 8000 in Windows Firewall
echo Adding Inbound Rule for Port 8000...
netsh advfirewall firewall add rule name="SmartWaste_Port8000" dir=in action=allow protocol=TCP localport=8000
echo.
echo Done! Port 8000 is now allowed through Windows Firewall.
pause
