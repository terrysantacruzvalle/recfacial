from datetime import datetime, time

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group, Permission, User
from django.utils import timezone
from django.contrib.contenttypes.models import ContentType
from .models import DispositivoBiometrico, HorarioAsignado, PlantillaHorario, Persona

def _permisos_portal_queryset():
    ct_persona = ContentType.objects.get_for_model(Persona)
    return Permission.objects.filter(content_type=ct_persona).order_by('name')

PORTAL_PERMISSION_CODENAMES = [
    'ver_asistencias',
    'ver_reportes',
    'gestionar_personas_horarios',
    'gestionar_dispositivos',
    'gestionar_usuarios_permisos',
]


def _permisos_sistema_queryset():
    ct_persona = ContentType.objects.get_for_model(Persona)
    return Permission.objects.filter(
        content_type=ct_persona,
        codename__in=PORTAL_PERMISSION_CODENAMES,
    ).order_by('id')

class GrupoForm(forms.ModelForm):
    permissions = forms.ModelMultipleChoiceField(
        queryset=Permission.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Permisos del grupo',
    )

    class Meta:
        model = Group
        fields = ['name', 'permissions']
        labels = {'name': 'Nombre del grupo'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['permissions'].queryset = _permisos_portal_queryset()


class AsignarGrupoPersonasForm(forms.Form):
    personas = forms.ModelMultipleChoiceField(
        queryset=Persona.objects.filter(usuario_acceso__isnull=False).order_by('apellidos', 'nombres'),
        widget=forms.CheckboxSelectMultiple,
        label='Seleccionar personas con acceso al portal',
    )

class GrupoEditForm(GrupoForm):
    pass

class PersonaForm(forms.ModelForm):
    habilitar_acceso = forms.BooleanField(
        required=False,
        label='Habilitar acceso al portal (usuario y contraseña)',
    )
    acceso_username = forms.CharField(
        required=False,
        max_length=150,
        label='Usuario',
        widget=forms.TextInput(attrs={'placeholder': 'Ej. jgalvez', 'autocomplete': 'off'}),
    )
    acceso_password = forms.CharField(
        required=False,
        label='Contraseña',
        widget=forms.PasswordInput(
            render_value=False,
            attrs={'placeholder': 'Contraseña de acceso', 'autocomplete': 'new-password'},
        ),
    )
    acceso_permisos = forms.ModelMultipleChoiceField(
        required=False,
        queryset=Permission.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label='Permisos del sistema',
    )

    class Meta:
        model = Persona
        fields = ['dni', 'nombres', 'apellidos', 'tipo_personal', 'estado', 'foto', 'foto_con_lentes']
        widgets = {
            'dni': forms.TextInput(attrs={'placeholder': 'Ej. 12345678', 'maxlength': 8}),
            'nombres': forms.TextInput(attrs={'placeholder': 'Nombres'}),
            'apellidos': forms.TextInput(attrs={'placeholder': 'Apellidos'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ct = ContentType.objects.get_for_model(Persona)
        codenames = [
            'ver_asistencias',
            'ver_reportes',
            'gestionar_personas_horarios',
            'gestionar_dispositivos',
            'gestionar_usuarios_permisos',
        ]
        self.fields['acceso_permisos'].queryset = Permission.objects.filter(
            content_type=ct, codename__in=codenames
        ).order_by('id')

        self.fields['acceso_grupo'] = forms.ModelChoiceField(
            queryset=Group.objects.all().order_by('name'),
            required=False,
            empty_label='— Sin grupo / solo permisos individuales —',
            label='Perfil o grupo de acceso',
        )

        usuario = getattr(self.instance, 'usuario_acceso', None) if self.instance and self.instance.pk else None
        if not self.is_bound:
            if usuario:
                self.fields['habilitar_acceso'].initial = usuario.is_active
                self.fields['acceso_username'].initial = usuario.username
                self.fields['acceso_grupo'].initial = usuario.groups.first()
                self.fields['acceso_permisos'].initial = usuario.user_permissions.filter(
                    content_type=ct, codename__in=codenames
                )
                self.fields['acceso_password'].help_text = 'Déjala en blanco para mantener la contraseña actual.'
            else:
                self.fields['acceso_password'].help_text = 'Obligatoria si activas el acceso al portal.'

    def clean(self):
        cleaned = super().clean()
        habilitar = cleaned.get('habilitar_acceso')
        username = (cleaned.get('acceso_username') or '').strip()
        password = cleaned.get('acceso_password') or ''
        usuario_actual = getattr(self.instance, 'usuario_acceso', None) if self.instance and self.instance.pk else None

        if habilitar:
            if not username:
                self.add_error('acceso_username', 'Ingresa un nombre de usuario.')
            else:
                qs = User.objects.filter(username__iexact=username)
                if usuario_actual:
                    qs = qs.exclude(pk=usuario_actual.pk)
                if qs.exists():
                    self.add_error('acceso_username', 'Ese usuario ya existe.')

            if not usuario_actual and not password:
                self.add_error('acceso_password', 'Ingresa una contraseña para el nuevo usuario.')
        return cleaned

    def save(self, commit=True):
        persona = super().save(commit=False)
        habilitar = self.cleaned_data.get('habilitar_acceso')
        username = (self.cleaned_data.get('acceso_username') or '').strip()
        password = self.cleaned_data.get('acceso_password') or ''
        permisos = self.cleaned_data.get('acceso_permisos')
        usuario = persona.usuario_acceso
        grupo = self.cleaned_data.get('acceso_grupo')

        if habilitar:
            if usuario is None:
                usuario = User(username=username)
            else:
                usuario.username = username
            usuario.first_name = persona.nombres
            usuario.last_name = persona.apellidos
            usuario.is_active = bool(persona.estado)
            if password:
                usuario.set_password(password)
            usuario.save()
            if grupo:
                usuario.groups.set([grupo])
            else:
                usuario.groups.clear()
            if permisos is not None:
                usuario.user_permissions.set(permisos)
            persona.usuario_acceso = usuario
        elif usuario is not None:
            usuario.is_active = False
            usuario.save()
        if commit:
            persona.save()
            self.save_m2m()
        return persona


class CargaMasivaForm(forms.Form):
    archivo_excel = forms.FileField(
        label='Plantilla Excel completada',
        help_text='Descarga la plantilla, complétala y súbela aquí (.xlsx).',
    )
    archivo_fotos_zip = forms.FileField(
        label='ZIP de fotos (opcional)',
        required=False,
        help_text='Un .zip con las fotos, nombradas como el DNI: 12345678.jpg (normal) '
                   'y 12345678_lentes.jpg (con lentes, opcional).',
    )


class UsuarioCreateForm(UserCreationForm):
    grupo = forms.ModelChoiceField(
        queryset=Group.objects.none(),
        required=False,
        empty_label='— Sin grupo / solo permisos individuales —',
        label='Perfil o grupo de acceso',
    )
    permisos = forms.ModelMultipleChoiceField(
        queryset=Permission.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Permisos del sistema',
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ['username', 'first_name', 'last_name', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['grupo'].queryset = Group.objects.all().order_by('name')
        self.fields['permisos'].queryset = _permisos_sistema_queryset()

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.is_staff = False
        if commit:
            usuario.save()
            self.save_m2m()

        if usuario.pk:
            grupo = self.cleaned_data.get('grupo')
            if grupo:
                usuario.groups.set([grupo])
            else:
                usuario.groups.clear()

            permisos_sel = self.cleaned_data.get('permisos')
            if permisos_sel is not None:
                usuario.user_permissions.set(permisos_sel)

        return usuario


class UsuarioEditForm(forms.ModelForm):
    nueva_password = forms.CharField(
        required=False,
        label='Nueva contraseña',
        widget=forms.PasswordInput(
            render_value=False,
            attrs={'placeholder': 'Déjala en blanco para no cambiarla', 'autocomplete': 'new-password'},
        ),
    )
    grupo = forms.ModelChoiceField(
        queryset=Group.objects.none(),
        required=False,
        empty_label='— Sin grupo / solo permisos individuales —',
        label='Perfil o grupo de acceso',
    )
    permisos = forms.ModelMultipleChoiceField(
        queryset=Permission.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Permisos del sistema',
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'is_active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['grupo'].queryset = Group.objects.all().order_by('name')
        self.fields['permisos'].queryset = _permisos_sistema_queryset()

        if not self.is_bound and self.instance and self.instance.pk:
            self.fields['grupo'].initial = self.instance.groups.first()
            self.fields['permisos'].initial = self.instance.user_permissions.filter(
                pk__in=_permisos_sistema_queryset().values_list('pk', flat=True)
            )

    def save(self, commit=True):
        usuario = super().save(commit=False)
        nueva_password = (self.cleaned_data.get('nueva_password') or '').strip()
        if nueva_password:
            usuario.set_password(nueva_password)

        if commit:
            usuario.save()
            self.save_m2m()

        if usuario.pk:
            grupo = self.cleaned_data.get('grupo')
            if grupo:
                usuario.groups.set([grupo])
            else:
                usuario.groups.clear()

            permisos_sel = self.cleaned_data.get('permisos')
            if permisos_sel is not None:
                portal_pks = set(_permisos_sistema_queryset().values_list('pk', flat=True))
                otros_permisos = usuario.user_permissions.exclude(pk__in=portal_pks)
                usuario.user_permissions.set(list(otros_permisos) + list(permisos_sel))

        return usuario

class BloqueMultiDiaForm(forms.Form):
    """Formulario para agregar un bloque de horario a VARIOS días a la vez
    (ej. marcar Lunes+Martes+Miércoles+Jueves+Viernes con una sola hora),
    en vez de tener que repetir el alta un día a la vez. Se usa tanto para
    el horario individual de una persona como para las plantillas.
    """
    dias_semana = forms.MultipleChoiceField(
        choices=HorarioAsignado.DIA_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        label='Días de la semana',
    )
    hora_entrada = forms.TimeField(
        widget=forms.TimeInput(attrs={'type': 'time'}), label='Hora de entrada',
    )
    hora_salida = forms.TimeField(
        required=False, widget=forms.TimeInput(attrs={'type': 'time'}), label='Hora de salida (opcional)',
    )
    tolerancia_minutos = forms.IntegerField(
        min_value=0, initial=10, label='Tolerancia (minutos)',
    )


class PlantillaHorarioForm(forms.ModelForm):
    class Meta:
        model = PlantillaHorario
        fields = ['nombre', 'descripcion']
        widgets = {
            'nombre': forms.TextInput(attrs={'placeholder': 'Ej. Docentes turno mañana (fijo)'}),
            'descripcion': forms.TextInput(attrs={'placeholder': 'Opcional: a quién aplica, notas, etc.'}),
        }


class AplicarPlantillaForm(forms.Form):
    personas = forms.ModelMultipleChoiceField(
        queryset=Persona.objects.all().order_by('apellidos', 'nombres'),
        widget=forms.CheckboxSelectMultiple,
        label='Aplicar este horario a',
    )


class DispositivoForm(forms.ModelForm):
    sede = forms.ChoiceField(choices=Persona.SEDE_CHOICES, label='Sede donde está instalado')
    contrasena = forms.CharField(
        label='Contraseña del equipo', required=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}),
    )
    importar_desde = forms.DateField(
        label='Importar marcaciones desde', required=False,
        widget=forms.DateInput(attrs={'type': 'date'}),
        help_text='Solo al registrar el equipo. Si lo dejas vacío, se importa desde hoy.',
    )

    class Meta:
        model = DispositivoBiometrico
        fields = ['nombre', 'sede', 'ip', 'puerto', 'usa_https', 'usuario', 'contrasena',
                  'guardar_fotos', 'activo', 'ruta_eventos']
        widgets = {
            'nombre': forms.TextInput(attrs={'placeholder': 'Ej. Puerta principal'}),
            'ip': forms.TextInput(attrs={'placeholder': 'Ej. 192.168.1.64'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.es_nuevo = self.instance.pk is None
        if self.es_nuevo:
            self.fields['contrasena'].required = True
        else:
            self.fields['contrasena'].help_text = 'Déjala vacía para conservar la actual.'
            self.fields['importar_desde'].label = 'Volver a importar desde'
            self.fields['importar_desde'].help_text = (
                'Opcional. Útil después de registrar en Personas a alguien que faltaba: se vuelven a '
                'leer las marcaciones del equipo desde esa fecha (las ya importadas no se duplican).'
            )

    def save(self, commit=True):
        equipo = super().save(commit=False)
        contrasena = self.cleaned_data.get('contrasena')
        if contrasena:
            equipo.establecer_contrasena(contrasena)
        desde = self.cleaned_data.get('importar_desde')
        if desde:
            equipo.ultima_sincronizacion = timezone.make_aware(datetime.combine(desde, time.min))
        if not self.es_nuevo and self.changed_data:
            # Si se corrigió algún dato de conexión, se vuelve a permitir el sincronizador automático.
            equipo.credenciales_invalidas = False
        if commit:
            equipo.save()
        return equipo
