"""Crea la base de datos de PostgreSQL (si todavía no existe) usando los datos del .env."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sistema_asistencia.settings')

import psycopg2
from django.conf import settings
from psycopg2 import sql

db = settings.DATABASES['default']

try:
    conexion = psycopg2.connect(
        dbname='postgres', user=db['USER'], password=db['PASSWORD'],
        host=db['HOST'], port=db['PORT'],
    )
except psycopg2.OperationalError as error:
    print('\nNo se pudo conectar a PostgreSQL.')
    print('Revisa que PostgreSQL este encendido y que DB_USER, DB_PASSWORD, DB_HOST y DB_PORT')
    print('del archivo .env sean correctos.\n')
    print('Detalle tecnico:', str(error).strip())
    sys.exit(1)

conexion.autocommit = True
cursor = conexion.cursor()
cursor.execute('SELECT 1 FROM pg_database WHERE datname = %s', (db['NAME'],))
if cursor.fetchone():
    print(f"La base de datos '{db['NAME']}' ya existe.")
else:
    cursor.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(db['NAME'])))
    print(f"Base de datos '{db['NAME']}' creada.")
conexion.close()
