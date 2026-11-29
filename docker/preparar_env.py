"""Crea el archivo .env para Docker con claves aleatorias.

Uso:
    python docker/preparar_env.py            (servidor: luego edita ALLOWED_HOSTS, nombre y sedes)
    python docker/preparar_env.py --local    (prueba en tu PC: panel en http://localhost:8080)
    python docker/preparar_env.py --imagen   (servidor donde cargas la imagen ya construida, sin construirla allí)
"""
import secrets
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
destino = base / '.env'

if destino.exists():
    print('El archivo .env ya existe. No se modifica.')
    sys.exit(0)

texto = (base / '.env.docker.example').read_text(encoding='utf-8')
texto = texto.replace('SECRET_KEY=\n', f'SECRET_KEY={secrets.token_hex(32)}\n', 1)
texto = texto.replace('DB_PASSWORD=\n', f'DB_PASSWORD={secrets.token_hex(16)}\n', 1)
if '--local' in sys.argv:
    texto = texto.replace('ALLOWED_HOSTS=\n', 'ALLOWED_HOSTS=localhost\n', 1)
    texto = texto.replace('#PUERTO_WEB=80', 'PUERTO_WEB=8080', 1)
if '--imagen' in sys.argv:
    texto = texto.rstrip('\n') + '\n\n# Usa la imagen ya cargada (docker load) en vez de construirla\nCOMPOSE_FILE=docker-compose.imagen.yml\n'
destino.write_text(texto, encoding='utf-8', newline='\n')
print('Se creo el archivo .env con claves nuevas.')
