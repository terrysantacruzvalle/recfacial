#!/bin/sh
# Punto de entrada del contenedor.
#   web   -> prepara la base de datos y levanta el panel
#   sync  -> sincronizador de dispositivos (consulta los equipos Hikvision)
#   otro  -> ejecuta el comando tal cual (ej. python manage.py createsuperuser)
set -e
cd /app

case "$1" in
  web)
    python manage.py migrate --noinput
    exec python -m waitress --listen=0.0.0.0:8000 --threads=8 sistema_asistencia.wsgi:application
    ;;
  sync)
    exec python manage.py sincronizar_dispositivos --loop
    ;;
  *)
    exec "$@"
    ;;
esac
