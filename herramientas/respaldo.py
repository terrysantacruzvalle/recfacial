"""Respaldo completo: base de datos (pg_dump) + fotos y evidencias (carpeta media).

Genera una carpeta nueva dentro de "respaldos/" con la fecha y hora.
Para restaurar la base:  psql -U postgres -d NOMBRE_BD -f bd.sql
"""
import glob
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

base = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(base))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sistema_asistencia.settings')

from django.conf import settings

db = settings.DATABASES['default']


def buscar_pg_dump():
    ruta = shutil.which('pg_dump')
    if ruta:
        return ruta
    candidatos = glob.glob(r'C:\Program Files\PostgreSQL\*\bin\pg_dump.exe')
    if not candidatos:
        return None
    return max(candidatos, key=lambda p: int(re.search(r'PostgreSQL[\\/](\d+)', p).group(1)))


pg_dump = buscar_pg_dump()
if not pg_dump:
    print('No se encontro pg_dump. Instala PostgreSQL o agrega su carpeta "bin" al PATH de Windows.')
    sys.exit(1)

carpeta = base / 'respaldos' / datetime.now().strftime('%Y-%m-%d_%H%M')
carpeta.mkdir(parents=True, exist_ok=True)

entorno = dict(os.environ, PGPASSWORD=db['PASSWORD'])
resultado = subprocess.run(
    [pg_dump, '-h', db['HOST'], '-p', str(db['PORT']), '-U', db['USER'],
     '-f', str(carpeta / 'bd.sql'), db['NAME']],
    env=entorno, capture_output=True, text=True,
)
if resultado.returncode != 0:
    print('Fallo el respaldo de la base de datos:\n', resultado.stderr)
    sys.exit(1)

if Path(settings.MEDIA_ROOT).exists():
    shutil.make_archive(str(carpeta / 'media'), 'zip', settings.MEDIA_ROOT)

print(f'Respaldo listo en: {carpeta}')
