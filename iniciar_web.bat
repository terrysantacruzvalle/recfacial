@echo off
cd /d "%~dp0"
title Panel web - Asistencia
echo Panel disponible en: http://localhost:8000
echo (No cierres esta ventana mientras uses el sistema)
echo.
python -m waitress --listen=127.0.0.1:8000 sistema_asistencia.wsgi:application
pause
