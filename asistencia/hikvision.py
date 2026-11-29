"""Conexión con terminales biométricos Hikvision (API ISAPI) para traer las marcaciones.

Funciona igual que el servicio de referencia en Java:

    POST {url del equipo}/ISAPI/AccessControl/AcsEvent?format=json
    {"AcsEventCond": {"searchID", "searchResultPosition", "maxResults",
                      "major": 0, "minor": 0, "startTime", "endTime"}}

La respuesta trae "AcsEvent" con "InfoList" (los eventos), "numOfMatches" y
"responseStatusStrg" ("MORE" cuando hay más páginas). Solo se toman los eventos
que traen "employeeNoString": el número de empleado configurado en el equipo,
que en este sistema es el DNI de la persona.
"""
import re
import time
import uuid
import warnings
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from requests.auth import HTTPBasicAuth, HTTPDigestAuth

from .models import Asistencia, Persona

TIMEOUT = (5, 25)          # segundos: conexión, lectura
POR_PAGINA = 24            # eventos por consulta (igual que el servicio Java)
MAX_PAGINAS = 500          # tope de seguridad
MAX_FOTO_BYTES = 3 * 1024 * 1024

warnings.filterwarnings('ignore', message='Unverified HTTPS request')


class HikvisionError(Exception):
    """Error al hablar con el dispositivo.

    credenciales: el equipo rechazó usuario/contraseña.
    conexion: no se pudo ni llegar al equipo (apagado, IP/puerto mal, red).
    """

    def __init__(self, mensaje, credenciales=False, conexion=False):
        super().__init__(mensaje)
        self.credenciales = credenciales
        self.conexion = conexion


def detalle_respuesta(respuesta):
    """Texto corto con lo que dijo el equipo (estado/subestado/mensaje), para mostrarlo al usuario."""
    try:
        datos = respuesta.json()
    except ValueError:
        datos = None
    if isinstance(datos, dict):
        partes = [str(datos[k]) for k in ('statusString', 'subStatusCode', 'errorMsg', 'errorCode') if datos.get(k)]
        if partes:
            return ' / '.join(dict.fromkeys(partes))
    texto = (respuesta.text or '').strip()
    xml = re.search(r'<statusString>(.*?)</statusString>', texto)
    sub = re.search(r'<subStatusCode>(.*?)</subStatusCode>', texto)
    if xml or sub:
        return ' / '.join(x.group(1) for x in (xml, sub) if x)
    return texto[:150]


def _zona():
    return ZoneInfo(settings.TIME_ZONE)


def _iso_local(momento):
    """Fecha/hora en el formato que pide el equipo: 2026-11-12T07:30:00-05:00"""
    if timezone.is_naive(momento):
        momento = momento.replace(tzinfo=_zona())
    return momento.astimezone(_zona()).isoformat(timespec='seconds')


def _enviar(dispositivo, metodo, url, **kwargs):
    """Hace la petición con autenticación Digest (la que usan estos equipos) y,
    si el equipo solo acepta Basic, reintenta con Basic."""
    usuario = dispositivo.usuario
    try:
        clave = dispositivo.obtener_contrasena()
    except ValueError as error:
        raise HikvisionError(str(error), credenciales=True)

    verificar = not dispositivo.usa_https   # los equipos suelen traer certificado propio
    destino = f"{dispositivo.ip}:{dispositivo.puerto}"
    try:
        respuesta = requests.request(
            metodo, url, auth=HTTPDigestAuth(usuario, clave),
            timeout=TIMEOUT, verify=verificar, **kwargs,
        )
        if respuesta.status_code == 401 and 'basic' in respuesta.headers.get('WWW-Authenticate', '').lower():
            respuesta = requests.request(
                metodo, url, auth=HTTPBasicAuth(usuario, clave),
                timeout=TIMEOUT, verify=verificar, **kwargs,
            )
    except requests.exceptions.ConnectTimeout:
        raise HikvisionError(f"No hay respuesta de {destino} (tiempo agotado). Revisa que el equipo esté encendido y en la red.", conexion=True)
    except requests.exceptions.ConnectionError:
        raise HikvisionError(f"No se pudo conectar con {destino}. Revisa la IP, el puerto y que el equipo esté encendido.", conexion=True)
    except requests.exceptions.ReadTimeout:
        raise HikvisionError(f"El equipo {destino} tardó demasiado en responder.", conexion=True)
    except requests.exceptions.RequestException as error:
        raise HikvisionError(f"Error de comunicación con {destino}: {error}", conexion=True)

    if respuesta.status_code == 401:
        raise HikvisionError("El equipo rechazó el usuario o la contraseña.", credenciales=True)
    if respuesta.status_code == 404:
        raise HikvisionError("El equipo no reconoce esa ruta (error 404). Revisa la ruta configurada o si tu modelo/firmware la soporta.")
    if respuesta.status_code >= 400:
        detalle = detalle_respuesta(respuesta)
        raise HikvisionError(f"El equipo respondió con el error {respuesta.status_code}" + (f": {detalle}" if detalle else '.'))
    return respuesta


def _parsear_evento(item):
    """Convierte un evento del equipo a un diccionario simple. None si no sirve."""
    empleado = item.get('employeeNoString')
    if not empleado:
        return None          # intentos fallidos / eventos sin persona identificada
    try:
        momento = datetime.fromisoformat(item['time'])
    except (KeyError, ValueError, TypeError):
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=_zona())
    serial = item.get('serialNo')
    return {
        'serial': int(serial) if serial is not None else None,
        'momento': momento.astimezone(_zona()),
        'empleado': str(empleado).strip(),
        'nombre': item.get('name', ''),
        'foto_url': item.get('pictureURL') or '',
    }


def consultar_eventos(dispositivo, desde, hasta, pausa=0.5, max_paginas=MAX_PAGINAS):
    """Trae todos los eventos entre 'desde' y 'hasta', recorriendo las páginas."""
    cuerpo = {'AcsEventCond': {
        'searchID': str(uuid.uuid4()),
        'searchResultPosition': 0,
        'maxResults': POR_PAGINA,
        'major': 0,
        'minor': 0,
        'startTime': _iso_local(desde),
        'endTime': _iso_local(hasta),
    }}
    eventos = []
    for pagina in range(max_paginas):
        respuesta = _enviar(dispositivo, 'POST', dispositivo.url_eventos, json=cuerpo)
        try:
            datos = respuesta.json()
        except ValueError:
            raise HikvisionError("El equipo respondió algo que no se entiende. Revisa la ruta de eventos y que sea el equipo correcto.")

        acs = datos.get('AcsEvent') if isinstance(datos, dict) else None
        if acs is None:
            detalle = ''
            if isinstance(datos, dict):
                detalle = datos.get('statusString') or datos.get('subStatusCode') or ''
            raise HikvisionError(f"El equipo no devolvió eventos. {detalle}".strip())

        lista = acs.get('InfoList') or []
        for item in lista:
            evento = _parsear_evento(item)
            if evento:
                eventos.append(evento)

        if acs.get('responseStatusStrg') == 'MORE' and lista:
            avance = acs.get('numOfMatches') or len(lista)
            cuerpo['AcsEventCond']['searchResultPosition'] += avance
            time.sleep(pausa)      # el equipo se satura si se le piden páginas sin pausa
        else:
            break
    return eventos


def obtener_info(dispositivo):
    """Modelo y número de serie del equipo (opcional; si falla devuelve {})."""
    try:
        respuesta = _enviar(dispositivo, 'GET', dispositivo.url_base + '/ISAPI/System/deviceInfo')
        raiz = ET.fromstring(respuesta.content)
    except (HikvisionError, ET.ParseError):
        return {}
    datos = {}
    for nodo in raiz.iter():
        etiqueta = nodo.tag.split('}')[-1]
        if etiqueta in ('model', 'serialNumber', 'deviceName') and nodo.text:
            datos[etiqueta] = nodo.text.strip()
    return datos


def probar_conexion(dispositivo):
    """Verifica IP, puerto, usuario y contraseña con la misma consulta que usa el sincronizador."""
    ahora = timezone.now()
    consultar_eventos(dispositivo, ahora - timedelta(minutes=1), ahora, max_paginas=1)
    return obtener_info(dispositivo)


def _guardar_foto(dispositivo, asistencia, foto_url):
    """Descarga la foto del evento. Cualquier falla se ignora: la marcación ya está guardada."""
    try:
        partes = urlsplit(foto_url)
        # La URL de la foto trae la IP interna del equipo; se reemplaza por la configurada.
        destino = dispositivo.url_base + partes.path + (f"?{partes.query}" if partes.query else '')
        respuesta = _enviar(dispositivo, 'GET', destino)
        contenido = respuesta.content
        if not contenido or len(contenido) > MAX_FOTO_BYTES:
            return
        if 'image' not in respuesta.headers.get('Content-Type', 'image'):
            return
        nombre = f"evento_{asistencia.serial_evento or asistencia.pk}.jpg"
        asistencia.foto_evidencia.save(nombre, ContentFile(contenido), save=True)
    except Exception:
        return


def _dentro_de_espera(persona, fecha, hora, espera):
    """True si la persona ya tiene una marcación hace menos de 'espera' (evita repeticiones)."""
    previa = (
        Asistencia.objects.filter(persona=persona)
        .filter(Q(fecha__lt=fecha) | Q(fecha=fecha, hora__lte=hora))
        .order_by('-fecha', '-hora').first()
    )
    if previa is None:
        return False
    return datetime.combine(previa.fecha, previa.hora) > datetime.combine(fecha, hora) - espera


def sincronizar_dispositivo(dispositivo, ahora=None):
    """Trae los eventos nuevos del equipo y los guarda como asistencias.

    Devuelve un resumen: nuevos, duplicados, omitidos (por espera mínima),
    desconocidos (DNI del equipo que no existen en el sistema) y error.
    """
    ahora = ahora or timezone.now()
    resumen = {'nuevos': 0, 'duplicados': 0, 'omitidos': 0, 'desconocidos': set(), 'error': None}

    if dispositivo.ultima_sincronizacion:
        desde = dispositivo.ultima_sincronizacion
    else:
        desde = timezone.localtime(ahora).replace(hour=0, minute=0, second=0, microsecond=0)
    desde = desde - timedelta(minutes=settings.SYNC_TOLERANCIA_MINUTOS)

    dispositivo.ultimo_intento = ahora
    try:
        eventos = consultar_eventos(dispositivo, desde, ahora)
    except HikvisionError as error:
        dispositivo.ultimo_estado = str(error)[:255]
        dispositivo.ultimo_error = True
        if error.credenciales:
            dispositivo.credenciales_invalidas = True
        dispositivo.save(update_fields=['ultimo_intento', 'ultimo_estado', 'ultimo_error', 'credenciales_invalidas'])
        resumen['error'] = str(error)
        return resumen

    eventos.sort(key=lambda e: e['momento'])
    personas = {p.dni: p for p in Persona.objects.filter(dni__in={e['empleado'] for e in eventos})}
    seriales = [e['serial'] for e in eventos if e['serial'] is not None]
    existentes = set(
        Asistencia.objects.filter(dispositivo=dispositivo, serial_evento__in=seriales)
        .values_list('serial_evento', flat=True)
    )
    espera = timedelta(minutes=settings.COOLDOWN_MINUTOS)
    pendientes = dict(dispositivo.desconocidos or {})

    for evento in eventos:
        persona = personas.get(evento['empleado'])
        if persona is None:
            resumen['desconocidos'].add(evento['empleado'])
            # Se anota la primera marcación de ese DNI para recuperarla cuando se registre a la persona.
            primera = evento['momento'].isoformat(timespec='seconds')
            previa = pendientes.get(evento['empleado'])
            if previa is None or datetime.fromisoformat(primera) < datetime.fromisoformat(previa):
                pendientes[evento['empleado']] = primera
            continue
        pendientes.pop(evento['empleado'], None)

        fecha = evento['momento'].date()
        hora = evento['momento'].time().replace(microsecond=0)

        if evento['serial'] is not None:
            repetido = evento['serial'] in existentes
        else:
            repetido = Asistencia.objects.filter(
                persona=persona, dispositivo=dispositivo, fecha=fecha, hora=hora).exists()
        if repetido:
            resumen['duplicados'] += 1
            continue

        if espera and _dentro_de_espera(persona, fecha, hora, espera):
            resumen['omitidos'] += 1
            continue

        asistencia = Asistencia(
            persona=persona, fecha=fecha, hora=hora, sede=dispositivo.sede,
            dispositivo=dispositivo, serial_evento=evento['serial'], metodo='Hikvision',
        )
        try:
            with transaction.atomic():
                asistencia.save()
        except IntegrityError:
            resumen['duplicados'] += 1
            continue
        resumen['nuevos'] += 1
        if dispositivo.guardar_fotos and evento['foto_url']:
            _guardar_foto(dispositivo, asistencia, evento['foto_url'])

    partes = [f"{resumen['nuevos']} marcación(es) nueva(s)"]
    if resumen['desconocidos']:
        lista = sorted(resumen['desconocidos'])
        mostrados = ', '.join(lista[:5]) + ('…' if len(lista) > 5 else '')
        partes.append(f"sin registrar en Personas: {mostrados}")
    dispositivo.ultimo_estado = ' · '.join(partes)[:255]
    dispositivo.ultimo_error = False
    dispositivo.credenciales_invalidas = False
    dispositivo.desconocidos = pendientes
    dispositivo.ultima_sincronizacion = ahora
    dispositivo.save(update_fields=[
        'ultimo_intento', 'ultimo_estado', 'ultimo_error', 'credenciales_invalidas',
        'ultima_sincronizacion', 'desconocidos',
    ])
    return resumen


def reabrir_pendientes(dni):
    """Se llama al registrar una persona nueva: si algún equipo ya había reportado marcaciones
    con ese DNI, se retrocede su punto de partida para importarlas en la próxima sincronización.
    (Las marcaciones ya importadas no se duplican.)"""
    from .models import DispositivoBiometrico
    for equipo in DispositivoBiometrico.objects.all():
        pendientes = dict(equipo.desconocidos or {})
        if dni not in pendientes:
            continue
        primera = datetime.fromisoformat(pendientes.pop(dni))
        if equipo.ultima_sincronizacion is None or equipo.ultima_sincronizacion > primera:
            equipo.ultima_sincronizacion = primera
        equipo.desconocidos = pendientes
        equipo.save(update_fields=['ultima_sincronizacion', 'desconocidos'])


def registrar_fallo(dispositivo, error):
    """Anota en el dispositivo que la última operación falló (y pausa si fue por credenciales)."""
    dispositivo.ultimo_estado = str(error)[:255]
    dispositivo.ultimo_error = True
    if getattr(error, 'credenciales', False):
        dispositivo.credenciales_invalidas = True
    dispositivo.save(update_fields=['ultimo_estado', 'ultimo_error', 'credenciales_invalidas'])
