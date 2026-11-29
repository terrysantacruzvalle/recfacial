import os

from django.conf import settings
from django.db import models
from django.utils import timezone

from . import seguridad


def fecha_actual():
    return timezone.localdate()


def hora_actual():
    return timezone.localtime().time().replace(microsecond=0)


def ruta_fotos_docentes(instance, filename):
    extension = filename.split('.')[-1]
    return f'fotos_docentes/{instance.dni}.{extension}'

def ruta_fotos_lentes(instance, filename):
    extension = filename.split('.')[-1]
    return f'fotos_docentes/lentes/{instance.dni}_lentes.{extension}'

class Persona(models.Model):
    # Las sedes se definen en el archivo .env (variable SEDES), no en el código.
    SEDE_CHOICES = settings.SEDES
    TIPO_CHOICES = [('Docente', 'Docente'), ('Administrativo', 'Administrativo')]

    dni            = models.CharField(max_length=8, unique=True)
    nombres        = models.CharField(max_length=100)
    apellidos      = models.CharField(max_length=100)
    tipo_personal  = models.CharField(max_length=20, choices=TIPO_CHOICES)
    estado         = models.BooleanField(default=True)
    foto           = models.ImageField(upload_to=ruta_fotos_docentes, null=True, blank=True)
    # ── NUEVO: foto opcional con lentes ───────────────────────────────────────
    foto_con_lentes = models.ImageField(
        upload_to=ruta_fotos_lentes,
        null=True,
        blank=True,
        verbose_name='Foto con lentes',
        help_text='Sube esta foto si el trabajador usa lentes habitualmente'    
    )
    usuario_acceso = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='persona_perfil',
        verbose_name='Usuario del portal',
    )

    class Meta:
        db_table = 'persona'
        permissions = [
            ('ver_asistencias', 'Ver asistencias y bitácora del día'),
            ('ver_reportes', 'Ver y exportar reportes (individual y general)'),
            ('gestionar_personas_horarios', 'Registrar/editar personas, horarios y plantillas'),
            ('gestionar_dispositivos', 'Gestionar dispositivos y sincronizar/enviar personal'),
            ('gestionar_usuarios_permisos', 'Gestionar usuarios y grupos'),
        ]

    def __str__(self):
        return f"{self.apellidos}, {self.nombres}"


class Asistencia(models.Model):
    persona              = models.ForeignKey(Persona, on_delete=models.CASCADE)
    # fecha/hora toman "ahora" por defecto, pero se pueden asignar explícitamente
    # (los eventos importados del dispositivo traen su propia fecha y hora).
    fecha                = models.DateField(default=fecha_actual, editable=False)
    hora                 = models.TimeField(default=hora_actual, editable=False)
    sede                 = models.CharField(
        max_length=50, blank=True,
        help_text='Sede donde ocurrió la marcación (la del dispositivo que la registró).'
    )
    dispositivo          = models.ForeignKey(
        'DispositivoBiometrico', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='asistencias',
    )
    serial_evento        = models.PositiveBigIntegerField(
        null=True, blank=True,
        help_text='Número de evento del dispositivo; evita importar dos veces el mismo evento.'
    )
    foto_evidencia       = models.ImageField(upload_to='evidencias/%Y/%m/%d/', null=True, blank=True)
    distancia_biometrica = models.FloatField(null=True, blank=True)
    latencia_ms          = models.IntegerField(null=True, blank=True)
    metodo               = models.CharField(max_length=20, default='Facial')

    class Meta:
        db_table = 'asistencia'
        unique_together = [('dispositivo', 'serial_evento')]

    def __str__(self):
        return f"{self.persona.dni} - {self.fecha}"


class HorarioAsignado(models.Model):
    """Bloques de horario de una persona, usados para calcular tardanzas.

    Un docente con horario fijo tiene un bloque por cada día que trabaja
    (normalmente lunes a viernes, con la misma hora de entrada). Un
    docente por horas puede tener solo algunos días, e incluso más de un
    bloque el mismo día (ej. clase en la mañana y en la tarde); para el
    cálculo de tardanza se usa el bloque con la entrada más temprana de
    ese día, ya que solo la primera marcación del día cuenta como entrada.
    """
    DIA_CHOICES = [
        (0, 'Lunes'), (1, 'Martes'), (2, 'Miércoles'), (3, 'Jueves'),
        (4, 'Viernes'), (5, 'Sábado'), (6, 'Domingo'),
    ]

    persona            = models.ForeignKey(Persona, related_name='horarios', on_delete=models.CASCADE)
    dia_semana         = models.IntegerField(choices=DIA_CHOICES)
    hora_entrada       = models.TimeField()
    hora_salida        = models.TimeField(null=True, blank=True)
    tolerancia_minutos = models.PositiveIntegerField(
        default=10, help_text='Minutos de gracia antes de contar como tardanza.'
    )

    class Meta:
        db_table = 'horario_asignado'
        ordering = ['dia_semana', 'hora_entrada']
        unique_together = [('persona', 'dia_semana', 'hora_entrada')]

    def __str__(self):
        return f"{self.persona} · {self.get_dia_semana_display()} {self.hora_entrada:%H:%M}"


class PlantillaHorario(models.Model):
    """Un horario "tipo" reutilizable (ej. 'Docentes turno mañana, fijo'
    o 'Auxiliares por horas'), que se arma una sola vez con sus bloques y
    luego se aplica a varias personas a la vez, en vez de repetir la carga
    de horario persona por persona.
    """
    nombre      = models.CharField(max_length=100, unique=True)
    descripcion = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'plantilla_horario'
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class BloquePlantilla(models.Model):
    plantilla           = models.ForeignKey(PlantillaHorario, related_name='bloques', on_delete=models.CASCADE)
    dia_semana          = models.IntegerField(choices=HorarioAsignado.DIA_CHOICES)
    hora_entrada        = models.TimeField()
    hora_salida         = models.TimeField(null=True, blank=True)
    tolerancia_minutos  = models.PositiveIntegerField(default=10)

    class Meta:
        db_table = 'bloque_plantilla'
        ordering = ['dia_semana', 'hora_entrada']
        unique_together = [('plantilla', 'dia_semana', 'hora_entrada')]

    def __str__(self):
        return f"{self.plantilla} · {self.get_dia_semana_display()} {self.hora_entrada:%H:%M}"


class DispositivoBiometrico(models.Model):
    """Terminal biométrico Hikvision (ej. DS-K1T320MFWX) del que se leen las marcaciones."""
    nombre = models.CharField(max_length=100, help_text='Ej. Puerta principal')
    sede = models.CharField(max_length=50, help_text='Sede donde está instalado el equipo.')
    ip = models.CharField(max_length=150, verbose_name='IP del equipo')
    puerto = models.PositiveIntegerField(default=80)
    usa_https = models.BooleanField(default=False, verbose_name='Usar HTTPS')
    usuario = models.CharField(max_length=100)
    contrasena_cifrada = models.TextField(blank=True)
    ruta_eventos = models.CharField(
        max_length=200, default='/ISAPI/AccessControl/AcsEvent?format=json',
        verbose_name='Ruta de eventos',
    )
    guardar_fotos = models.BooleanField(
        default=True, verbose_name='Guardar la foto de cada marcación',
        help_text='Descarga la foto que captura el equipo (si la tiene activada).',
    )
    activo = models.BooleanField(default=True)

    ultima_sincronizacion = models.DateTimeField(null=True, blank=True)
    ultimo_intento = models.DateTimeField(null=True, blank=True)
    ultimo_estado = models.CharField(max_length=255, blank=True)
    ultimo_error = models.BooleanField(default=False)
    desconocidos = models.JSONField(
        default=dict, blank=True,
        help_text='DNI que el equipo reportó pero que no estaban registrados, con la hora de su primera '
                  'marcación. Al registrar a la persona, se vuelven a importar sus marcaciones.'
    )
    credenciales_invalidas = models.BooleanField(
        default=False,
        help_text='Si el equipo rechazó el usuario/contraseña, se pausan los intentos automáticos '
                  '(para no bloquear la cuenta del equipo) hasta corregirlos.'
    )

    class Meta:
        db_table = 'dispositivo_biometrico'
        ordering = ['nombre']

    def __str__(self):
        return f"{self.nombre} ({self.ip}:{self.puerto})"

    @property
    def url_base(self):
        esquema = 'https' if self.usa_https else 'http'
        return f"{esquema}://{self.ip}:{self.puerto}"

    @property
    def url_eventos(self):
        ruta = self.ruta_eventos if self.ruta_eventos.startswith('/') else '/' + self.ruta_eventos
        return self.url_base + ruta

    def establecer_contrasena(self, texto):
        self.contrasena_cifrada = seguridad.cifrar(texto)

    def obtener_contrasena(self):
        return seguridad.descifrar(self.contrasena_cifrada) if self.contrasena_cifrada else ''


class EnvioDispositivo(models.Model):
    """Registra qué personas ya se enviaron a cada dispositivo, y con qué datos.

    'firma' resume el nombre, el estado y la foto enviados; si algo de eso cambia,
    la persona vuelve a figurar como pendiente.
    """
    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name='envios')
    dispositivo = models.ForeignKey(DispositivoBiometrico, on_delete=models.CASCADE, related_name='envios')
    firma = models.CharField(max_length=64, blank=True)
    enviado_en = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'envio_dispositivo'
        unique_together = [('persona', 'dispositivo')]
