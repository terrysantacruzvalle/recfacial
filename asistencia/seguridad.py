"""Cifrado de la contraseña de los dispositivos biométricos.

La contraseña del dispositivo hay que poder leerla (para conectarse a él), así
que no se puede guardar "hasheada" como la de un usuario. Se guarda cifrada con
una clave derivada de SECRET_KEY (archivo .env). Si cambias SECRET_KEY, hay que
volver a escribir la contraseña de cada dispositivo.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    clave = hashlib.sha256(('dispositivos|' + settings.SECRET_KEY).encode('utf-8')).digest()
    return Fernet(base64.urlsafe_b64encode(clave))


def cifrar(texto):
    return _fernet().encrypt(texto.encode('utf-8')).decode('ascii')


def descifrar(token):
    try:
        return _fernet().decrypt(token.encode('ascii')).decode('utf-8')
    except (InvalidToken, ValueError):
        raise ValueError(
            'No se pudo leer la contraseña guardada del dispositivo (¿cambió la SECRET_KEY?). '
            'Edita el dispositivo y vuelve a escribir su contraseña.'
        )
