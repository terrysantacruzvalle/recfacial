"""Envío de personas (datos + rostro) desde el sistema al terminal Hikvision.

Llamadas ISAPI que usa (las documentadas por Hikvision para terminales de control de acceso):

    PUT  /ISAPI/AccessControl/UserInfo/SetUp?format=json                       crea o actualiza la persona
    PUT  /ISAPI/Intelligent/FDLib/FDSearch/Delete?format=json&FDID=1&faceLibType=blackFD   borra su rostro anterior
    POST /ISAPI/Intelligent/FDLib/FaceDataRecord?format=json   (multipart)     sube el rostro

El ID de empleado en el equipo es el DNI de la persona. Si el equipo rechaza algo, el
mensaje que devuelve se muestra tal cual, para poder corregirlo.
"""
import hashlib
import io
import json

from django.utils import timezone
from PIL import Image, ImageOps

from .hikvision import HikvisionError, _enviar, detalle_respuesta, registrar_fallo
from .models import EnvioDispositivo, Persona

MAX_BYTES = 195 * 1024        # los equipos suelen aceptar fotos de rostro de hasta ~200 KB
LADO_MAXIMO = 1280


def _leer_foto(persona):
    """Bytes originales de la foto de la persona, o None si no tiene."""
    if not persona.foto:
        return None
    try:
        with open(persona.foto.path, 'rb') as archivo:
            return archivo.read()
    except OSError:
        return None


def _firma(persona, contenido):
    datos = f"{persona.dni}|{persona.nombres}|{persona.apellidos}|{int(bool(persona.estado))}|".encode('utf-8')
    return hashlib.sha256(datos + contenido).hexdigest()


def _comprimir(contenido):
    """Devuelve la foto como JPEG liviano (con la orientación corregida) apto para el equipo."""
    try:
        with Image.open(io.BytesIO(contenido)) as original:
            imagen = ImageOps.exif_transpose(original).convert('RGB')
    except Exception:
        raise ValueError('La foto no se puede leer como imagen.')
    imagen.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
    calidad = 90
    while True:
        buffer = io.BytesIO()
        imagen.save(buffer, 'JPEG', quality=calidad, optimize=True)
        if buffer.tell() <= MAX_BYTES:
            return buffer.getvalue()
        if calidad > 55:
            calidad -= 10
        else:
            imagen = imagen.resize((int(imagen.width * 0.85), int(imagen.height * 0.85)))
            if min(imagen.size) < 200:
                return buffer.getvalue()


def _cuerpo_usuario(persona):
    return {'UserInfo': {
        'employeeNo': persona.dni,
        'name': f"{persona.nombres} {persona.apellidos}".strip()[:32],
        'userType': 'normal',
        'Valid': {
            'enable': bool(persona.estado),
            'beginTime': '2020-01-01T00:00:00',
            'endTime': '2037-12-31T23:59:59',
            'timeType': 'local',
        },
        'doorRight': '1',
        'RightPlan': [{'doorNo': 1, 'planTemplateNo': '1'}],
    }}


def _verificar(respuesta, accion):
    """Algunos equipos responden HTTP 200 con un 'statusCode' distinto de 1 cuando rechazan algo."""
    try:
        datos = respuesta.json()
    except ValueError:
        return
    if isinstance(datos, dict) and 'statusCode' in datos:
        try:
            codigo = int(datos['statusCode'])
        except (TypeError, ValueError):
            return
        if codigo != 1:
            raise HikvisionError(f"El equipo rechazó {accion}: {detalle_respuesta(respuesta)}")


def enviar_persona(dispositivo, persona, forzar=False):
    """Envía una persona al equipo. Devuelve {'estado': enviado|sin_cambios|sin_foto|error, 'mensaje': ...}.

    Los problemas de conexión o de usuario/contraseña se propagan como HikvisionError
    (no tiene sentido seguir intentando con las demás personas).
    """
    contenido = _leer_foto(persona)
    if contenido is None:
        return {'estado': 'sin_foto', 'mensaje': 'No tiene foto en el sistema.'}

    firma = _firma(persona, contenido)
    envio, _ = EnvioDispositivo.objects.get_or_create(persona=persona, dispositivo=dispositivo)
    if not forzar and envio.firma == firma and not envio.error:
        return {'estado': 'sin_cambios', 'mensaje': 'Ya estaba actualizado en el equipo.'}

    try:
        imagen = _comprimir(contenido)
    except ValueError as error:
        envio.firma, envio.error = '', str(error)
        envio.save()
        return {'estado': 'error', 'mensaje': str(error)}

    base = dispositivo.url_base
    try:
        respuesta = _enviar(dispositivo, 'PUT', base + '/ISAPI/AccessControl/UserInfo/SetUp?format=json',
                            json=_cuerpo_usuario(persona))
        _verificar(respuesta, 'los datos de la persona')

        # Se borra el rostro anterior (si lo hay) para poder subir el nuevo sin conflicto.
        try:
            _enviar(dispositivo, 'PUT',
                    base + '/ISAPI/Intelligent/FDLib/FDSearch/Delete?format=json&FDID=1&faceLibType=blackFD',
                    json={'FPID': [{'value': persona.dni}]})
        except HikvisionError as error:
            if error.credenciales or error.conexion:
                raise

        respuesta = _enviar(
            dispositivo, 'POST', base + '/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json',
            files={
                'FaceDataRecord': (None, json.dumps({'faceLibType': 'blackFD', 'FDID': '1', 'FPID': persona.dni}),
                                   'application/json'),
                'FaceImage': ('rostro.jpg', imagen, 'image/jpeg'),
            },
        )
        _verificar(respuesta, 'el rostro')
    except HikvisionError as error:
        if error.credenciales or error.conexion:
            raise
        envio.firma, envio.error = '', str(error)[:255]
        envio.save()
        return {'estado': 'error', 'mensaje': str(error)}

    envio.firma, envio.enviado_en, envio.error = firma, timezone.now(), ''
    envio.save()
    return {'estado': 'enviado', 'mensaje': 'Enviado al equipo.'}


def personas_para_enviar(dispositivo):
    """Personas activas con foto, más las ya enviadas antes (para poder desactivarlas en el equipo)."""
    from django.db.models import Q
    return (
        Persona.objects.filter(Q(estado=True) | Q(envios__dispositivo=dispositivo))
        .filter(foto__isnull=False).exclude(foto='')
        .distinct().order_by('apellidos', 'nombres')
    )


def enviar_personal(dispositivo, personas=None, forzar=False):
    """Envía varias personas (por defecto todas las pendientes). Devuelve un resumen."""
    personas = personas if personas is not None else personas_para_enviar(dispositivo)
    resumen = {'enviados': 0, 'sin_cambios': 0, 'sin_foto': 0, 'errores': [], 'abortado': None}
    for persona in personas:
        try:
            resultado = enviar_persona(dispositivo, persona, forzar=forzar)
        except HikvisionError as error:
            registrar_fallo(dispositivo, error)
            resumen['abortado'] = str(error)
            break
        if resultado['estado'] == 'enviado':
            resumen['enviados'] += 1
        elif resultado['estado'] == 'sin_cambios':
            resumen['sin_cambios'] += 1
        elif resultado['estado'] == 'sin_foto':
            resumen['sin_foto'] += 1
        else:
            resumen['errores'].append(f"{persona.dni} {persona.apellidos}: {resultado['mensaje']}")
    if resumen['abortado'] is None:
        from django.db.models import Q
        resumen['sin_foto'] += Persona.objects.filter(estado=True).filter(
            Q(foto='') | Q(foto__isnull=True)).count()
    return resumen


def estado_personas(personas, dispositivos):
    """Estado de envío de cada persona respecto a los dispositivos activos.

    Devuelve {persona.pk: ('sin_foto'|'enviado'|'pendiente'|'error', detalle)}.
    """
    personas = list(personas)
    dispositivos = list(dispositivos)
    if not dispositivos:
        return {}
    envios = {}
    for e in EnvioDispositivo.objects.filter(persona__in=personas, dispositivo__in=dispositivos):
        envios[(e.persona_id, e.dispositivo_id)] = e

    resultado = {}
    for persona in personas:
        contenido = _leer_foto(persona)
        if contenido is None:
            resultado[persona.pk] = ('sin_foto', '')
            continue
        firma = _firma(persona, contenido)
        estado, detalle = 'enviado', ''
        for dispositivo in dispositivos:
            envio = envios.get((persona.pk, dispositivo.pk))
            if envio is not None and envio.error:
                estado, detalle = 'error', f"{dispositivo.nombre}: {envio.error}"
                break
            if envio is None or envio.firma != firma:
                estado = 'pendiente'
        resultado[persona.pk] = (estado, detalle)
    return resultado
