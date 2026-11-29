@echo off
cd /d "%~dp0"
title Instalacion del sistema de asistencia
echo ============================================================
echo   Instalacion del sistema de asistencia
echo ============================================================
echo.
echo Requisitos: Python 3.12 y PostgreSQL ya instalados.
echo.

python --version
if errorlevel 1 (
  echo No se encontro Python. Instala Python 3.12 marcando "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".env" (
  python herramientas\preparar_env.py
  echo.
  echo Se abrira el archivo .env. Completa DB_PASSWORD, el nombre del colegio,
  echo las sedes y SEDE_KIOSKO. Guarda el archivo y cierra el Bloc de notas.
  pause
  start /wait notepad ".env"
)

echo.
echo [1/5] Instalando librerias (puede tardar varios minutos)...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 goto error

echo.
echo [2/5] Creando la base de datos...
python herramientas\crear_base_datos.py
if errorlevel 1 goto error

echo.
echo [3/5] Preparando las tablas...
python manage.py migrate
if errorlevel 1 goto error

echo.
echo [4/5] Preparando archivos del panel...
python manage.py collectstatic --noinput
if errorlevel 1 goto error

echo.
echo [5/5] Crea el usuario administrador del panel:
python manage.py createsuperuser
if errorlevel 1 goto error

echo.
echo ============================================================
echo   Instalacion terminada.
echo   Usa iniciar_todo.bat para abrir el sistema. Luego registra
echo   el dispositivo Hikvision en el menu Dispositivos.
echo ============================================================
pause
exit /b 0

:error
echo.
echo Ocurrio un error. Lee el mensaje de arriba, corrigelo y vuelve a
echo ejecutar este archivo (los pasos ya hechos no se rompen).
pause
exit /b 1
