@echo off
cd /d "%~dp0"
start "Sincronizador de dispositivos" cmd /k "cd /d %~dp0 && python manage.py sincronizar_dispositivos --loop"
title Panel web - Asistencia
echo Panel disponible en: http://localhost:8000
echo (No cierres esta ventana ni la del sincronizador mientras uses el sistema)
echo.
python -m waitress --listen=127.0.0.1:8000 sistema_asistencia.wsgi:application
pause
