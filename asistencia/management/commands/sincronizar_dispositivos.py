import time
import traceback

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from asistencia.hikvision import sincronizar_dispositivo
from asistencia.models import DispositivoBiometrico


class Command(BaseCommand):
    help = 'Trae las marcaciones de los dispositivos biométricos Hikvision. Con --loop se queda corriendo.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', action='store_true', help='Repetir sin parar (para dejarlo siempre encendido).')
        parser.add_argument('--intervalo', type=int, default=settings.SYNC_INTERVALO_SEGUNDOS,
                            help='Segundos entre consultas cuando se usa --loop.')
        parser.add_argument('--dispositivo', type=int, help='Sincronizar solo el dispositivo con este ID.')

    def handle(self, *args, **opciones):
        self._escribir(f"Sincronizador iniciado ({'cada %s s' % opciones['intervalo'] if opciones['loop'] else 'una vez'}). Ctrl+C para salir.")
        try:
            while True:
                close_old_connections()
                self._ejecutar(opciones.get('dispositivo'))
                if not opciones['loop']:
                    break
                time.sleep(max(5, opciones['intervalo']))
        except KeyboardInterrupt:
            self._escribir('Sincronizador detenido.')

    def _ejecutar(self, dispositivo_id):
        equipos = DispositivoBiometrico.objects.all()
        if dispositivo_id:
            equipos = equipos.filter(pk=dispositivo_id)
        else:
            # Los equipos con credenciales rechazadas se saltan: reintentar con una
            # contraseña mala varias veces seguidas puede bloquear la cuenta del equipo.
            equipos = equipos.filter(activo=True, credenciales_invalidas=False)

        for equipo in equipos:
            try:
                r = sincronizar_dispositivo(equipo)
            except Exception:
                self._escribir(f"[{equipo.nombre}] error inesperado:\n{traceback.format_exc()}")
                continue
            if r['error']:
                self._escribir(f"[{equipo.nombre}] ERROR: {r['error']}")
            elif r['nuevos'] or r['desconocidos']:
                extra = f" | DNI sin registrar: {', '.join(sorted(r['desconocidos']))}" if r['desconocidos'] else ''
                self._escribir(f"[{equipo.nombre}] {r['nuevos']} nueva(s), {r['duplicados']} ya existían, "
                               f"{r['omitidos']} omitida(s) por espera mínima{extra}")

    def _escribir(self, texto):
        marca = timezone.localtime().strftime('%d/%m/%Y %H:%M:%S')
        self.stdout.write(f"{marca}  {texto}")
        self.stdout.flush()
