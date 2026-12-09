@echo off
rem Double-click to open the Munimji share research app in your browser.
rem Keep this window open while you use the app; close it to stop.
cd /d "%~dp0"
python -m nse web
pause
