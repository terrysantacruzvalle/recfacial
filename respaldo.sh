#!/bin/sh
# Respaldo: base de datos + fotos/evidencias. Se guarda en ./respaldos/AAAA-MM-DD_HHMM/
set -e
cd "$(dirname "$0")"
carpeta="respaldos/$(date +%Y-%m-%d_%H%M)"
mkdir -p "$carpeta"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$carpeta/bd.sql"
docker compose run --rm --no-deps -T web tar czf - -C /app media > "$carpeta/media.tar.gz"
echo "Respaldo listo en: $carpeta"
