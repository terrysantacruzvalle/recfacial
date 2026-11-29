#!/bin/sh
# Crea el archivo .env con una SECRET_KEY y una contraseña de base de datos aleatorias.
#   ./docker/preparar_env.sh            -> normal (el servidor construye la imagen)
#   ./docker/preparar_env.sh --imagen   -> el servidor usa una imagen ya cargada con 'docker load'
set -e
cd "$(dirname "$0")/.."
if [ -f .env ]; then
  echo "El archivo .env ya existe. No se modifica."
  exit 0
fi
cp .env.docker.example .env
clave=$(head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n')
claveBD=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=${clave}|; s|^DB_PASSWORD=.*|DB_PASSWORD=${claveBD}|" .env
if [ "$1" = "--imagen" ]; then
  printf '\n# Usa la imagen ya cargada (docker load) en vez de construirla\nCOMPOSE_FILE=docker-compose.imagen.yml\n' >> .env
fi
echo "Se creó .env con claves nuevas. Ahora edítalo (nano .env) y completa ALLOWED_HOSTS, nombre del colegio y sedes."
