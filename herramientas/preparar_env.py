"""Crea el archivo .env a partir de .env.example, con una SECRET_KEY nueva."""
import secrets
from pathlib import Path

base = Path(__file__).resolve().parent.parent
destino = base / '.env'

if destino.exists():
    print('El archivo .env ya existe. No se modifica.')
else:
    texto = (base / '.env.example').read_text(encoding='utf-8')
    texto = texto.replace('SECRET_KEY=\n', f'SECRET_KEY={secrets.token_urlsafe(50)}\n', 1)
    destino.write_text(texto, encoding='utf-8')
    print('Se creo el archivo .env con una SECRET_KEY nueva.')
