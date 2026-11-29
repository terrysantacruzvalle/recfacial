@echo off
cd /d "%~dp0"
title Sincronizador de dispositivos - Asistencia
echo Consultando los dispositivos biometricos cada 30 segundos.
echo (No cierres esta ventana: si se cierra, las marcaciones dejan de llegar al sistema.
echo  Las marcaciones quedan guardadas en el equipo y se importan al volver a abrirla.)
echo.
python manage.py sincronizar_dispositivos --loop
pause
