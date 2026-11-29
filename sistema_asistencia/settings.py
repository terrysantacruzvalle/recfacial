"""
Configuración del sistema de asistencia.

Los valores que cambian de un colegio a otro (claves, base de datos, nombre
de la institución, sedes, parámetros del kiosko) NO se editan aquí: se
escriben en el archivo ".env" que está junto a manage.py.
Para empezar, copia ".env.example" como ".env" y complétalo.
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# ── Lectura del archivo .env (sin dependencias externas) ────────────────────
def _cargar_env(ruta):
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding='utf-8').splitlines():
        linea = linea.strip()
        if not linea or linea.startswith('#') or '=' not in linea:
            continue
        clave, valor = linea.split('=', 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


_cargar_env(BASE_DIR / '.env')


def _env(nombre, defecto=''):
    return os.environ.get(nombre, defecto)


def _env_bool(nombre, defecto=False):
    return _env(nombre, str(defecto)).strip().lower() in ('1', 'true', 'si', 'sí', 'yes')


# ── Seguridad ───────────────────────────────────────────────────────────────
DEBUG = _env_bool('DEBUG', False)

SECRET_KEY = _env('SECRET_KEY')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'clave-solo-para-desarrollo-no-usar-en-produccion'
    else:
        raise ImproperlyConfigured(
            'Falta SECRET_KEY. Copia el archivo ".env.example" como ".env" '
            'y completa los valores antes de iniciar el sistema.'
        )

ALLOWED_HOSTS = [h.strip() for h in _env('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]


# ── Identidad de la institución ─────────────────────────────────────────────
INSTITUCION_NOMBRE = _env('INSTITUCION_NOMBRE', 'Mi Colegio')
INSTITUCION_SIGLAS = _env('INSTITUCION_SIGLAS', 'EDU')


# ── Sedes y parámetros del kiosko ───────────────────────────────────────────
def _parsear_sedes(texto):
    """'PRINCIPAL:Sede principal|DEPORTIVA:Sede deportiva' -> [(codigo, etiqueta), ...]"""
    sedes = []
    for item in texto.split('|'):
        if ':' in item:
            codigo, etiqueta = item.split(':', 1)
            if codigo.strip():
                sedes.append((codigo.strip(), etiqueta.strip() or codigo.strip()))
    return sedes


SEDES = _parsear_sedes(_env('SEDES', 'PRINCIPAL:Sede principal')) or [('PRINCIPAL', 'Sede principal')]
SEDE_KIOSKO = _env('SEDE_KIOSKO', SEDES[0][0])          # sede donde está instalado ESTE kiosko
COOLDOWN_MINUTOS = int(_env('COOLDOWN_MINUTOS', '5'))      # minutos mínimos entre dos marcaciones de la misma persona
UMBRAL_DISTANCIA = float(_env('UMBRAL_DISTANCIA', '0.50'))  # distancia coseno máxima para aceptar un rostro


# ── Sincronización con los dispositivos biométricos ─────────────────────────
SYNC_INTERVALO_SEGUNDOS = int(_env('SYNC_INTERVALO_SEGUNDOS', '30'))   # cada cuánto se consultan los equipos
SYNC_TOLERANCIA_MINUTOS = int(_env('SYNC_TOLERANCIA_MINUTOS', '10'))   # se vuelve a mirar este margen hacia atrás (los duplicados se descartan)


# ── Aplicaciones ────────────────────────────────────────────────────────────
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'asistencia',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'sistema_asistencia.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'asistencia.context_processors.institucion',
            ],
        },
    },
]

WSGI_APPLICATION = 'sistema_asistencia.wsgi.application'


# ── Base de datos ───────────────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': _env('DB_NAME', 'RecFacial'),
        'USER': _env('DB_USER', 'postgres'),
        'PASSWORD': _env('DB_PASSWORD'),
        'HOST': _env('DB_HOST', '127.0.0.1'),
        'PORT': _env('DB_PORT', '5432'),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# ── Idioma y zona horaria ───────────────────────────────────────────────────
LANGUAGE_CODE = 'es-pe'
TIME_ZONE = _env('TIME_ZONE', 'America/Lima')
USE_I18N = True
USE_TZ = True


# ── Archivos estáticos y fotos ──────────────────────────────────────────────
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'
