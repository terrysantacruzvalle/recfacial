"""Lógica de negocio compartida (fuera de las vistas) para no repetirla
entre el dashboard, el historial de asistencias y los reportes.
"""
from collections import defaultdict
from datetime import datetime, timedelta

from django.db.models import Min

from .models import Asistencia, HorarioAsignado


def anotar_tardanzas(lista_asistencias):
    """Añade a cada Asistencia los atributos:

      - es_entrada: True si es la primera marcación de esa persona ese día.
      - horario_programado: hora de entrada esperada ese día (o None si no
        tiene horario asignado).
      - minutos_tardanza: None si no aplica (no es la entrada del día, o no
        tiene horario asignado), 0 si llegó a tiempo, o los minutos de
        tardanza si se pasó de la tolerancia.

    Solo la PRIMERA marcación del día de cada persona se evalúa como
    entrada; las siguientes marcaciones del mismo día (si las hubiera)
    quedan sin evaluar, ya que se asume que corresponden a otra cosa
    (ej. una segunda lectura accidental o una salida).
    """
    lista = list(lista_asistencias)
    if not lista:
        return lista

    personas_ids = {a.persona_id for a in lista}
    fechas = {a.fecha for a in lista}

    primeras = {}
    filas = (
        Asistencia.objects
        .filter(persona_id__in=personas_ids, fecha__in=fechas)
        .values('persona_id', 'fecha')
        .annotate(primera_hora=Min('hora'))
    )
    for fila in filas:
        primeras[(fila['persona_id'], fila['fecha'])] = fila['primera_hora']

    horarios_por_persona_dia = defaultdict(list)
    for h in HorarioAsignado.objects.filter(persona_id__in=personas_ids):
        horarios_por_persona_dia[(h.persona_id, h.dia_semana)].append(h)

    for a in lista:
        clave = (a.persona_id, a.fecha)
        a.es_entrada = primeras.get(clave) == a.hora
        a.horario_programado = None
        a.minutos_tardanza = None

        if not a.es_entrada:
            continue

        dia_semana = a.fecha.weekday()
        bloques = sorted(
            horarios_por_persona_dia.get((a.persona_id, dia_semana), []),
            key=lambda h: h.hora_entrada,
        )
        if not bloques:
            continue

        horario = bloques[0]
        a.horario_programado = horario.hora_entrada

        entrada_programada = datetime.combine(a.fecha, horario.hora_entrada)
        limite_tolerancia = entrada_programada + timedelta(minutes=horario.tolerancia_minutos)
        marcado = datetime.combine(a.fecha, a.hora)

        if marcado <= limite_tolerancia:
            a.minutos_tardanza = 0
        else:
            a.minutos_tardanza = int((marcado - entrada_programada).total_seconds() // 60)

    return lista
