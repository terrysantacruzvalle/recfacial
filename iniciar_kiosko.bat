@echo off
cd /d "%~dp0"
title Kiosko de camara web (opcional)
python -c "import deepface" 2>nul
if errorlevel 1 (
  echo El kiosko con camara web es opcional y necesita librerias adicionales.
  echo Instalandolas ahora (tarda varios minutos)...
  python -m pip install -r requirements-kiosko.txt
  if errorlevel 1 (
    echo No se pudieron instalar. Revisa el mensaje de arriba.
    pause
    exit /b 1
  )
)
echo Iniciando el kiosko... (la primera vez descarga modelos y tarda unos minutos)
echo Para salir, presiona la tecla Q en la ventana de la camara.
echo.
python kiosko_asistencia.py
pause
