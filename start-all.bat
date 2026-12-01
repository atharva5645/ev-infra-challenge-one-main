@echo off
echo Starting EV Infra Map India (Backend + Frontend)...
cd /d "%~dp0"
start "EV Infra Backend" cmd /k "run-backend.bat"
start "EV Infra Frontend" cmd /k "run-frontend.bat"

