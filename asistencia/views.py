import os
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.contrib.auth.views import LoginView, LogoutView
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.core.exceptions import PermissionDenied
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from .hikvision import HikvisionError, probar_conexion, registrar_fallo, sincronizar_dispositivo
from .hikvision_personas import enviar_persona, enviar_personal, estado_personas
from .logica import anotar_tardanzas
from .models import (
    Asistencia, BloquePlantilla, DispositivoBiometrico, HorarioAsignado, PlantillaHorario, Persona,
)
from .forms import (
    AplicarPlantillaForm, BloqueMultiDiaForm, CargaMasivaForm, DispositivoForm, GrupoEditForm,
    GrupoForm, PersonaForm, PlantillaHorarioForm, UsuarioCreateForm, UsuarioEditForm,AsignarGrupoPersonasForm,
)


def _requiere_permiso(request, perm_codename):
    """Permite el paso irrestricto a superusuarios o a usuarios con el permiso indicado."""
    if request.user.is_superuser:
        return
    if request.user.has_perm(f'asistencia.{perm_codename}'):
        return
    raise PermissionDenied('No tienes permiso para acceder a esta sección.')

class PortalLoginView(LoginView):
    template_name = 'asistencia/login.html'
    redirect_authenticated_user = True


class PortalLogoutView(LogoutView):
    next_page = 'login'


# ─────────────────────────────────────────────────────────────────────────
# Dashboard (bitácora del día)
# ─────────────────────────────────────────────────────────────────────────

@login_required
def dashboard(request):
    _requiere_permiso(request, 'ver_asistencias')
    hoy = date.today()

    sede_seleccionada = request.GET.get('sede', '')
    fecha_str = request.GET.get('fecha', '')
    busqueda = request.GET.get('q', '').strip()

    fecha_filtro = hoy
    if fecha_str:
        try:
            fecha_filtro = date.fromisoformat(fecha_str)
        except ValueError:
            fecha_filtro = hoy

    registros = (
        Asistencia.objects
        .select_related('persona')
        .filter(fecha=fecha_filtro)
        .order_by('-hora')
    )

    if sede_seleccionada:
        registros = registros.filter(sede=sede_seleccionada)

    if busqueda:
        registros = registros.filter(
            persona__nombres__icontains=busqueda
        ) | registros.filter(
            persona__apellidos__icontains=busqueda
        ) | registros.filter(
            persona__dni__icontains=busqueda
        )

    registros = anotar_tardanzas(registros)

    total_personal_activo = Persona.objects.filter(estado=True).count()
    marcaciones_hoy = Asistencia.objects.filter(fecha=hoy).count()
    ultima_marcacion = Asistencia.objects.select_related('persona').order_by('-fecha', '-hora').first()

    contexto = {
        'registros': registros,
        'sedes': Persona.SEDE_CHOICES,
        'sede_seleccionada': sede_seleccionada,
        'fecha_filtro': fecha_filtro,
        'busqueda': busqueda,
        'hoy': hoy,
        'total_personal_activo': total_personal_activo,
        'marcaciones_hoy': marcaciones_hoy,
        'ultima_marcacion': ultima_marcacion,
        'hay_dispositivos': DispositivoBiometrico.objects.filter(activo=True).exists(),
        'active_menu': 'dashboard',
    }
    return render(request, 'asistencia/dashboard.html', contexto)


# ─────────────────────────────────────────────────────────────────────────
# Personas
# ─────────────────────────────────────────────────────────────────────────

@login_required
def personas_list(request):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    q = request.GET.get('q', '').strip()

    personas = Persona.objects.all().order_by('apellidos', 'nombres')
    if q:
        personas = personas.filter(
            nombres__icontains=q
        ) | personas.filter(
            apellidos__icontains=q
        ) | personas.filter(
            dni__icontains=q
        )

    paginator = Paginator(personas.distinct(), 15)
    pagina = paginator.get_page(request.GET.get('page'))

    equipos = list(DispositivoBiometrico.objects.filter(activo=True))
    pagina.object_list = list(pagina.object_list)
    estados = estado_personas(pagina.object_list, equipos)
    for p in pagina.object_list:
        p.envio_estado, p.envio_detalle = estados.get(p.pk, (None, ''))

    return render(request, 'asistencia/personas_list.html', {
        'pagina': pagina,
        'busqueda': q,
        'hay_equipos': bool(equipos),
        'active_menu': 'personas',
    })


@login_required
def persona_create(request):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    if request.method == 'POST':
        form = PersonaForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, 'Persona registrada correctamente. Si ya tenía marcaciones en el equipo, se importarán en la próxima sincronización.')
            return redirect('personas_list')
    else:
        form = PersonaForm()
    return render(request, 'asistencia/persona_form.html', {
        'form': form, 'modo': 'crear', 'active_menu': 'personas',
    })


@login_required
def persona_update(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    persona = get_object_or_404(Persona, pk=pk)
    if request.method == 'POST':
        form = PersonaForm(request.POST, request.FILES, instance=persona)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cambios guardados correctamente.')
            return redirect('personas_list')
    else:
        form = PersonaForm(instance=persona)
    return render(request, 'asistencia/persona_form.html', {
        'form': form, 'modo': 'editar', 'persona': persona, 'active_menu': 'personas',
    })


@login_required
def persona_delete(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    persona = get_object_or_404(Persona, pk=pk)
    if request.method == 'POST':
        nombre = str(persona)
        persona.delete()
        messages.success(request, f'{nombre} fue eliminado del sistema.')
        return redirect('personas_list')
    return render(request, 'asistencia/confirm_delete.html', {
        'titulo': 'Eliminar persona',
        'mensaje': f'¿Seguro que deseas eliminar a "{persona}"? También se eliminará su historial de asistencia y no se puede deshacer.',
        'cancel_url': 'personas_list',
        'active_menu': 'personas',
    })


@login_required
def personas_plantilla_excel(request):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    wb = Workbook()
    ws = wb.active
    ws.title = 'Personas'

    encabezados = ['DNI', 'Nombres', 'Apellidos', 'Tipo de personal', 'Estado']
    ws.append(encabezados)
    for col in range(1, len(encabezados) + 1):
        celda = ws.cell(row=1, column=col)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='1B2A4A')
        celda.alignment = Alignment(horizontal='center', vertical='center')

    ws.append(['12345678', 'Juan Carlos', 'Pérez Gómez', 'Docente', 'Activo'])

    anchos = [14, 22, 22, 18, 12]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho

    # Desplegables para evitar errores de tipeo en Tipo de personal / Estado
    dv_tipo = DataValidation(type='list', formula1='"Docente,Administrativo"', allow_blank=False)
    ws.add_data_validation(dv_tipo)
    dv_tipo.add('D2:D1000')

    dv_estado = DataValidation(type='list', formula1='"Activo,Inactivo"', allow_blank=True)
    ws.add_data_validation(dv_estado)
    dv_estado.add('E2:E1000')

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="plantilla_personas.xlsx"'
    wb.save(response)
    return response


def _procesar_carga_masiva(archivo_excel, archivo_zip):
    """Lee la plantilla Excel fila por fila y crea/actualiza Personas.
    Si se subió un .zip de fotos, asigna foto/foto_con_lentes buscando
    archivos nombrados como el DNI (12345678.jpg, 12345678_lentes.jpg).
    Nunca lanza excepción hacia la vista: cualquier fila con problema se
    reporta en 'errores' y se sigue con las demás.
    """
    creados = 0
    actualizados = 0
    fotos_asignadas = 0
    errores = []

    fotos_por_dni = {}
    if archivo_zip:
        try:
            with zipfile.ZipFile(archivo_zip) as z:
                for nombre_entrada in z.namelist():
                    base = os.path.basename(nombre_entrada)
                    if not base or base.startswith('.'):
                        continue
                    nombre_sin_ext, ext = os.path.splitext(base)
                    ext = ext.lower()
                    if ext not in ('.jpg', '.jpeg', '.png'):
                        continue
                    if nombre_sin_ext.lower().endswith('_lentes'):
                        dni_foto = nombre_sin_ext[:-len('_lentes')].strip()
                        variante = 'lentes'
                    else:
                        dni_foto = nombre_sin_ext.strip()
                        variante = 'normal'
                    fotos_por_dni.setdefault(dni_foto, {})[variante] = (z.read(nombre_entrada), ext)
        except zipfile.BadZipFile:
            errores.append('El archivo de fotos no es un .zip válido; se ignoró (las personas igual se procesaron).')
            fotos_por_dni = {}

    try:
        wb = load_workbook(archivo_excel, data_only=True)
        ws = wb.active
        filas = list(ws.iter_rows(min_row=2, values_only=True))
    except Exception:
        return {
            'creados': 0, 'actualizados': 0, 'fotos_asignadas': 0, 'dnis_sin_foto': [],
            'errores': ['No se pudo leer el archivo. Verifica que sea el .xlsx de la plantilla, sin modificar su estructura.'],
        }

    tipo_map = {codigo.lower(): codigo for codigo, _ in Persona.TIPO_CHOICES}
    dnis_en_archivo = set()

    for i, fila in enumerate(filas, start=2):
        if not fila or all(v in (None, '') for v in fila):
            continue

        dni = str(fila[0]).strip() if len(fila) > 0 and fila[0] is not None else ''
        nombres = str(fila[1]).strip() if len(fila) > 1 and fila[1] is not None else ''
        apellidos = str(fila[2]).strip() if len(fila) > 2 and fila[2] is not None else ''
        tipo_raw = str(fila[3]).strip() if len(fila) > 3 and fila[3] is not None else ''
        estado_raw = str(fila[4]).strip() if len(fila) > 4 and fila[4] is not None else ''

        if not dni or not dni.isdigit() or len(dni) != 8:
            errores.append(f'Fila {i}: el DNI "{dni}" debe tener 8 dígitos.')
            continue
        if dni in dnis_en_archivo:
            errores.append(f'Fila {i}: el DNI {dni} está repetido en este mismo archivo.')
            continue
        dnis_en_archivo.add(dni)

        if not nombres or not apellidos:
            errores.append(f'Fila {i} (DNI {dni}): faltan nombres o apellidos.')
            continue

        tipo_personal = tipo_map.get(tipo_raw.lower())
        if not tipo_personal:
            errores.append(f'Fila {i} (DNI {dni}): tipo de personal "{tipo_raw}" no válido (usa Docente o Administrativo).')
            continue

        estado = estado_raw.lower() not in ('inactivo', 'no', 'false', '0')

        persona, fue_creado = Persona.objects.update_or_create(
            dni=dni,
            defaults={'nombres': nombres, 'apellidos': apellidos, 'tipo_personal': tipo_personal, 'estado': estado},
        )
        if fue_creado:
            creados += 1
        else:
            actualizados += 1

        fotos_persona = fotos_por_dni.get(dni)
        if fotos_persona:
            cambios = False
            if 'normal' in fotos_persona:
                contenido, ext = fotos_persona['normal']
                persona.foto.save(f"{dni}{ext}", ContentFile(contenido), save=False)
                fotos_asignadas += 1
                cambios = True
            if 'lentes' in fotos_persona:
                contenido, ext = fotos_persona['lentes']
                persona.foto_con_lentes.save(f"{dni}_lentes{ext}", ContentFile(contenido), save=False)
                fotos_asignadas += 1
                cambios = True
            if cambios:
                persona.save()

    dnis_sin_foto = sorted(dnis_en_archivo - set(fotos_por_dni.keys())) if archivo_zip else []

    return {
        'creados': creados,
        'actualizados': actualizados,
        'fotos_asignadas': fotos_asignadas,
        'errores': errores,
        'dnis_sin_foto': dnis_sin_foto,
    }


@login_required
def personas_carga_masiva(request):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    resultado = None
    if request.method == 'POST':
        form = CargaMasivaForm(request.POST, request.FILES)
        if form.is_valid():
            resultado = _procesar_carga_masiva(
                form.cleaned_data['archivo_excel'],
                form.cleaned_data.get('archivo_fotos_zip'),
            )
            if resultado['creados'] or resultado['actualizados']:
                messages.success(
                    request,
                    f"Carga procesada: {resultado['creados']} persona(s) creada(s), "
                    f"{resultado['actualizados']} actualizada(s)."
                )
    else:
        form = CargaMasivaForm()

    return render(request, 'asistencia/personas_carga_masiva.html', {
        'form': form, 'resultado': resultado, 'active_menu': 'personas',
    })


# ─────────────────────────────────────────────────────────────────────────
# Horarios (para calcular tardanzas)
# ─────────────────────────────────────────────────────────────────────────

@login_required
def persona_horarios(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    persona = get_object_or_404(Persona, pk=pk)
    bloques = persona.horarios.all()

    if request.method == 'POST':
        form = BloqueMultiDiaForm(request.POST)
        if form.is_valid():
            for dia in form.cleaned_data['dias_semana']:
                HorarioAsignado.objects.update_or_create(
                    persona=persona,
                    dia_semana=int(dia),
                    hora_entrada=form.cleaned_data['hora_entrada'],
                    defaults={
                        'hora_salida': form.cleaned_data['hora_salida'],
                        'tolerancia_minutos': form.cleaned_data['tolerancia_minutos'],
                    },
                )
            messages.success(request, 'Bloque(s) de horario agregados.')
            return redirect('persona_horarios', pk=persona.pk)
    else:
        form = BloqueMultiDiaForm()

    return render(request, 'asistencia/persona_horarios.html', {
        'persona': persona,
        'bloques': bloques,
        'form': form,
        'plantillas': PlantillaHorario.objects.all(),
        'active_menu': 'personas',
    })


@login_required
def horario_delete(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    horario = get_object_or_404(HorarioAsignado, pk=pk)
    persona_pk = horario.persona_id
    if request.method == 'POST':
        horario.delete()
        messages.success(request, 'Bloque de horario eliminado.')
    return redirect('persona_horarios', pk=persona_pk)


@login_required
def persona_aplicar_plantilla(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    persona = get_object_or_404(Persona, pk=pk)
    if request.method == 'POST':
        plantilla = PlantillaHorario.objects.filter(pk=request.POST.get('plantilla')).first()
        if not plantilla:
            messages.error(request, 'Selecciona una plantilla válida.')
        elif not plantilla.bloques.exists():
            messages.error(request, f'La plantilla "{plantilla.nombre}" todavía no tiene bloques de horario.')
        else:
            for b in plantilla.bloques.all():
                HorarioAsignado.objects.update_or_create(
                    persona=persona, dia_semana=b.dia_semana, hora_entrada=b.hora_entrada,
                    defaults={'hora_salida': b.hora_salida, 'tolerancia_minutos': b.tolerancia_minutos},
                )
            messages.success(request, f'Horario de "{plantilla.nombre}" aplicado a {persona}.')
    return redirect('persona_horarios', pk=persona.pk)


# ─────────────────────────────────────────────────────────────────────────
# Plantillas de horario (grupos reutilizables para aplicar a varias personas)
# ─────────────────────────────────────────────────────────────────────────

@login_required
def plantillas_list(request):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    plantillas = PlantillaHorario.objects.all()
    form = PlantillaHorarioForm()
    if request.method == 'POST':
        form = PlantillaHorarioForm(request.POST)
        if form.is_valid():
            plantilla = form.save()
            messages.success(request, 'Plantilla creada. Ahora agrégale sus bloques de horario.')
            return redirect('plantilla_detail', pk=plantilla.pk)
    return render(request, 'asistencia/plantillas_list.html', {
        'plantillas': plantillas, 'form': form, 'active_menu': 'plantillas',
    })


@login_required
def plantilla_delete(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    plantilla = get_object_or_404(PlantillaHorario, pk=pk)
    if request.method == 'POST':
        nombre = plantilla.nombre
        plantilla.delete()
        messages.success(request, f'Plantilla "{nombre}" eliminada. El horario ya aplicado a las personas no se modifica.')
    return redirect('plantillas_list')


@login_required
def plantilla_detail(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    plantilla = get_object_or_404(PlantillaHorario, pk=pk)
    bloques = plantilla.bloques.all()

    if request.method == 'POST' and 'agregar_bloque' in request.POST:
        form_bloque = BloqueMultiDiaForm(request.POST)
        if form_bloque.is_valid():
            for dia in form_bloque.cleaned_data['dias_semana']:
                BloquePlantilla.objects.update_or_create(
                    plantilla=plantilla,
                    dia_semana=int(dia),
                    hora_entrada=form_bloque.cleaned_data['hora_entrada'],
                    defaults={
                        'hora_salida': form_bloque.cleaned_data['hora_salida'],
                        'tolerancia_minutos': form_bloque.cleaned_data['tolerancia_minutos'],
                    },
                )
            messages.success(request, 'Bloque(s) agregados a la plantilla.')
            return redirect('plantilla_detail', pk=plantilla.pk)
    else:
        form_bloque = BloqueMultiDiaForm()

    return render(request, 'asistencia/plantilla_detail.html', {
        'plantilla': plantilla,
        'bloques': bloques,
        'form_bloque': form_bloque,
        'form_aplicar': AplicarPlantillaForm(),
        'active_menu': 'plantillas',
    })


@login_required
def plantilla_bloque_delete(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    bloque = get_object_or_404(BloquePlantilla, pk=pk)
    plantilla_pk = bloque.plantilla_id
    if request.method == 'POST':
        bloque.delete()
        messages.success(request, 'Bloque eliminado de la plantilla.')
    return redirect('plantilla_detail', pk=plantilla_pk)


@login_required
def plantilla_aplicar(request, pk):
    _requiere_permiso(request, 'gestionar_personas_horarios')
    plantilla = get_object_or_404(PlantillaHorario, pk=pk)
    if request.method == 'POST':
        form = AplicarPlantillaForm(request.POST)
        bloques = list(plantilla.bloques.all())
        if not bloques:
            messages.error(request, 'Esta plantilla no tiene bloques de horario todavía. Agrégalos antes de aplicarla.')
        elif form.is_valid():
            personas = form.cleaned_data['personas']
            for persona in personas:
                for b in bloques:
                    HorarioAsignado.objects.update_or_create(
                        persona=persona, dia_semana=b.dia_semana, hora_entrada=b.hora_entrada,
                        defaults={'hora_salida': b.hora_salida, 'tolerancia_minutos': b.tolerancia_minutos},
                    )
            messages.success(request, f'Horario "{plantilla.nombre}" aplicado a {len(personas)} persona(s).')
        else:
            messages.error(request, 'Selecciona al menos una persona.')
    return redirect('plantilla_detail', pk=plantilla.pk)

@login_required
def grupo_asignar(request, pk):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    grupo = get_object_or_404(Group, pk=pk)
    if request.method == 'POST':
        form = AsignarGrupoPersonasForm(request.POST)
        if form.is_valid():
            personas = form.cleaned_data['personas']
            asignados = 0
            sin_usuario = 0
            for p in personas:
                if p.usuario_acceso:
                    p.usuario_acceso.groups.add(grupo)
                    asignados += 1
                else:
                    sin_usuario += 1
            if asignados:
                messages.success(request, f'Grupo "{grupo.name}" asignado a {asignados} persona(s).')
            if sin_usuario:
                messages.warning(request, f'{sin_usuario} persona(s) no tenían usuario de acceso habilitado.')
            return redirect('grupos_list')
    else:
        iniciales = Persona.objects.filter(usuario_acceso__groups=grupo).values_list('pk', flat=True)
        form = AsignarGrupoPersonasForm(initial={'personas': list(iniciales)})
    return render(request, 'asistencia/grupo_asignar.html', {
        'form': form, 'grupo': grupo, 'active_menu': 'grupos',
    })
# ─────────────────────────────────────────────────────────────────────────
# Asistencias
# ─────────────────────────────────────────────────────────────────────────

@login_required
def asistencias_list(request):
    _requiere_permiso(request, 'ver_asistencias')
    sede = request.GET.get('sede', '')
    fecha_str = request.GET.get('fecha', '')
    q = request.GET.get('q', '').strip()

    registros = Asistencia.objects.select_related('persona').order_by('-fecha', '-hora')

    fecha_filtro = None
    if fecha_str:
        try:
            fecha_filtro = date.fromisoformat(fecha_str)
            registros = registros.filter(fecha=fecha_filtro)
        except ValueError:
            fecha_filtro = None

    if sede:
        registros = registros.filter(sede=sede)

    if q:
        q_limpio = q.replace(',', ' ').strip()
        palabras = [p for p in q_limpio.split() if p]
        condicion = (
            Q(persona__nombres__icontains=q)
            | Q(persona__apellidos__icontains=q)
            | Q(persona__dni__icontains=q)
        )
        if len(palabras) > 1:
            condicion_palabras = Q()
            for palabra in palabras:
                condicion_palabras &= (
                    Q(persona__nombres__icontains=palabra)
                    | Q(persona__apellidos__icontains=palabra)
                    | Q(persona__dni__icontains=palabra)
                )
            condicion |= condicion_palabras
        registros = registros.filter(condicion)

    paginator = Paginator(registros.distinct(), 20)
    pagina = paginator.get_page(request.GET.get('page'))
    pagina.object_list = anotar_tardanzas(pagina.object_list)

    return render(request, 'asistencia/asistencias_list.html', {
        'pagina': pagina,
        'personas': Persona.objects.all().order_by('apellidos', 'nombres'),
        'sedes': Persona.SEDE_CHOICES,
        'sede_seleccionada': sede,
        'fecha_filtro': fecha_str,
        'busqueda': q,
        'active_menu': 'asistencias',
    })


@login_required
def asistencia_delete(request, pk):
    _requiere_permiso(request, 'ver_asistencias')
    asistencia = get_object_or_404(Asistencia, pk=pk)
    if request.method == 'POST':
        asistencia.delete()
        messages.success(request, 'Registro de asistencia eliminado.')
        return redirect('asistencias_list')
    return render(request, 'asistencia/confirm_delete.html', {
        'titulo': 'Eliminar registro de asistencia',
        'mensaje': f'¿Eliminar la marcación de {asistencia.persona} del {asistencia.fecha:%d/%m/%Y} a las {asistencia.hora:%H:%M}?',
        'cancel_url': 'asistencias_list',
        'active_menu': 'asistencias',
    })


# ─────────────────────────────────────────────────────────────────────────
# Reportes (búsqueda por persona y rango de fechas)
# ─────────────────────────────────────────────────────────────────────────

def _filtrar_reporte(request):
    """Aplica los filtros de persona / sede / rango de fechas del reporte.

    Devuelve (queryset, contexto_de_filtros). Si no se indica rango de
    fechas, por defecto usa los últimos 30 días para que el reporte no
    cargue todo el historial de una vez.
    """
    _requiere_permiso(request, 'ver_reportes')
    hoy = date.today()

    persona_id = request.GET.get('persona', '')
    sede = request.GET.get('sede', '')
    desde_str = request.GET.get('desde', '')
    hasta_str = request.GET.get('hasta', '')

    desde = None
    hasta = None
    if desde_str:
        try:
            desde = date.fromisoformat(desde_str)
        except ValueError:
            desde = None
    if hasta_str:
        try:
            hasta = date.fromisoformat(hasta_str)
        except ValueError:
            hasta = None

    if not desde and not hasta:
        hasta = hoy
        desde = hoy - timedelta(days=30)

    registros = Asistencia.objects.select_related('persona').order_by('-fecha', '-hora')

    if desde:
        registros = registros.filter(fecha__gte=desde)
    if hasta:
        registros = registros.filter(fecha__lte=hasta)
    if persona_id:
        registros = registros.filter(persona_id=persona_id)
    if sede:
        registros = registros.filter(sede=sede)

    filtros = {
        'persona_id': persona_id,
        'sede_seleccionada': sede,
        'desde': desde,
        'hasta': hasta,
    }
    return registros, filtros


DIAS_ES = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']


def _resumen_diario_persona(persona, desde, hasta):
    """Recorre día por día el rango [desde, hasta] y, para cada día en el
    que la persona tenía horario asignado, determina si faltó, llegó a
    tiempo o llegó tarde (y por cuántos minutos). Así las faltas quedan
    en la misma lista que las tardanzas, en vez de no aparecer en ningún
    lado (que es lo que pasaba antes: si no había marca ese día, el
    reporte simplemente no mostraba nada de ese día).
    """
    if not desde or not hasta or (hasta - desde).days > 366:
        return None  # rango inválido o demasiado grande para recorrerlo día a día

    horarios_por_dia = defaultdict(list)
    for h in HorarioAsignado.objects.filter(persona=persona):
        horarios_por_dia[h.dia_semana].append(h)

    if not horarios_por_dia:
        return []  # sin horario asignado: no hay con qué comparar faltas/tardanzas

    primera_marca_por_fecha = {}
    for a in (Asistencia.objects
              .filter(persona=persona, fecha__gte=desde, fecha__lte=hasta)
              .order_by('fecha', 'hora')):
        primera_marca_por_fecha.setdefault(a.fecha, a)

    resumen = []
    fecha_cursor = desde
    while fecha_cursor <= hasta:
        bloques = sorted(horarios_por_dia.get(fecha_cursor.weekday(), []), key=lambda h: h.hora_entrada)
        if bloques:
            marca = primera_marca_por_fecha.get(fecha_cursor)
            if marca is None:
                resumen.append({
                    'fecha': fecha_cursor, 'dia': DIAS_ES[fecha_cursor.weekday()],
                    'estado': 'falta', 'minutos_tardanza': None, 'marca': None,
                })
            else:
                horario = bloques[0]
                entrada_programada = datetime.combine(fecha_cursor, horario.hora_entrada)
                limite = entrada_programada + timedelta(minutes=horario.tolerancia_minutos)
                marcado = datetime.combine(fecha_cursor, marca.hora)
                if marcado <= limite:
                    resumen.append({
                        'fecha': fecha_cursor, 'dia': DIAS_ES[fecha_cursor.weekday()],
                        'estado': 'a_tiempo', 'minutos_tardanza': 0, 'marca': marca,
                    })
                else:
                    minutos = int((marcado - entrada_programada).total_seconds() // 60)
                    resumen.append({
                        'fecha': fecha_cursor, 'dia': DIAS_ES[fecha_cursor.weekday()],
                        'estado': 'tarde', 'minutos_tardanza': minutos, 'marca': marca,
                    })
        fecha_cursor += timedelta(days=1)

    resumen.reverse()  # más reciente primero
    return resumen


def _parsear_fecha(valor, por_defecto):
    if not valor:
        return por_defecto
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return por_defecto


def _reporte_general(desde, hasta, tipo=''):
    """Arma una fila por cada persona activa (filtrada opcionalmente por
    tipo_personal) con sus totales de asistencia/tardanza/falta en el periodo.
    """
    if not desde or not hasta or (hasta - desde).days > 366:
        return None

    personas = Persona.objects.filter(estado=True).order_by('apellidos', 'nombres')
    if tipo:
        personas = personas.filter(tipo_personal=tipo)

    filas = []
    for p in personas:
        tiene_horario = HorarioAsignado.objects.filter(persona=p).exists()
        if not tiene_horario:
            filas.append({
                'persona': p, 'sin_horario': True,
                'dias_asistencia': None, 'faltas': None,
                'tardanzas': None, 'minutos_tardanza': None,
            })
            continue

        resumen = _resumen_diario_persona(p, desde, hasta) or []
        filas.append({
            'persona': p, 'sin_horario': False,
            'dias_asistencia': sum(1 for d in resumen if d['estado'] in ('a_tiempo', 'tarde')),
            'faltas': sum(1 for d in resumen if d['estado'] == 'falta'),
            'tardanzas': sum(1 for d in resumen if d['estado'] == 'tarde'),
            'minutos_tardanza': sum(d['minutos_tardanza'] for d in resumen if d['estado'] == 'tarde'),
        })
    return filas


@login_required
def reportes(request):
    _requiere_permiso(request, 'ver_reportes')
    _, filtros = _filtrar_reporte(request)

    persona_seleccionada = None
    resumen_diario = None
    dias_con_asistencia = 0
    total_tardanzas = 0
    minutos_tardanza_acumulados = 0
    total_faltas = None

    if filtros['persona_id']:
        persona_seleccionada = Persona.objects.filter(pk=filtros['persona_id']).first()
        if persona_seleccionada:
            resumen_diario = _resumen_diario_persona(persona_seleccionada, filtros['desde'], filtros['hasta'])
            if resumen_diario is not None:
                # Todo sale de la MISMA lista día por día, así los números
                # siempre cuadran entre sí (asistió + faltó = días programados).
                total_faltas = sum(1 for d in resumen_diario if d['estado'] == 'falta')
                dias_con_asistencia = sum(1 for d in resumen_diario if d['estado'] in ('a_tiempo', 'tarde'))
                total_tardanzas = sum(1 for d in resumen_diario if d['estado'] == 'tarde')
                minutos_tardanza_acumulados = sum(
                    d['minutos_tardanza'] for d in resumen_diario if d['estado'] == 'tarde'
                )

    return render(request, 'asistencia/reportes.html', {
        'personas': Persona.objects.all().order_by('apellidos', 'nombres'),
        'sedes': Persona.SEDE_CHOICES,
        'persona_id': filtros['persona_id'],
        'persona_seleccionada': persona_seleccionada,
        'sede_seleccionada': filtros['sede_seleccionada'],
        'desde': filtros['desde'],
        'hasta': filtros['hasta'],
        'dias_con_asistencia': dias_con_asistencia,
        'total_tardanzas': total_tardanzas,
        'minutos_tardanza_acumulados': minutos_tardanza_acumulados,
        'resumen_diario': resumen_diario,
        'total_faltas': total_faltas,
        'active_menu': 'reportes',
    })


def _estado_texto(d):
    if d['estado'] == 'falta':
        return 'Falta'
    if d['estado'] == 'a_tiempo':
        return 'A tiempo'
    return f"Tarde {d['minutos_tardanza']} min"


@login_required
def reportes_exportar_excel(request):
    _requiere_permiso(request, 'ver_reportes')
    _, filtros = _filtrar_reporte(request)
    persona = Persona.objects.filter(pk=filtros['persona_id']).first() if filtros['persona_id'] else None
    resumen_diario = _resumen_diario_persona(persona, filtros['desde'], filtros['hasta']) if persona else None

    wb = Workbook()
    ws = wb.active
    ws.title = 'Resumen diario'

    nombre_institucion = getattr(settings, 'INSTITUCION_NOMBRE', 'Mi Colegio')
    if persona:
        nombre_trabajador = (
            f"{persona.apellidos}, {persona.nombres} "
            f"(DNI {persona.dni} · {persona.get_tipo_personal_display()})"
        )
    else:
        nombre_trabajador = 'Sin trabajador seleccionado'

    ws.merge_cells('A1:D1')
    ws['A1'] = f"{nombre_institucion} — Reporte de Asistencia"
    ws['A1'].font = Font(bold=True, size=14, color='1B2A4A')
    ws['A1'].alignment = Alignment(horizontal='left', vertical='center')
    ws.row_dimensions[1].height = 24

    ws.merge_cells('A2:D2')
    ws['A2'] = (
        f"Reporte de Asistencia del trabajador: {nombre_trabajador} | "
        f"Desde {filtros['desde']:%d/%m/%Y} hasta {filtros['hasta']:%d/%m/%Y}"
    )
    ws['A2'].font = Font(italic=True, size=10, color='5B6B8C')
    ws['A2'].alignment = Alignment(horizontal='left', vertical='center')
    ws.row_dimensions[2].height = 18

    fila_encabezado = 4
    encabezados = ['Fecha', 'Día', 'Hora', 'Estado']
    for col, titulo in enumerate(encabezados, start=1):
        celda = ws.cell(row=fila_encabezado, column=col, value=titulo)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='1B2A4A')
        celda.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[fila_encabezado].height = 22

    for d in (resumen_diario or []):
        hora_texto = d['marca'].hora.strftime('%H:%M:%S') if d['marca'] else ''
        fila = ws.max_row + 1
        ws.append([d['fecha'].strftime('%d/%m/%Y'), d['dia'], hora_texto, _estado_texto(d)])
        if d['estado'] == 'falta':
            for col in range(1, len(encabezados) + 1):
                ws.cell(row=fila, column=col).fill = PatternFill('solid', fgColor='F8E7E7')

    anchos = [14, 14, 12, 22]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho

    ws.freeze_panes = f'A{fila_encabezado + 1}'
    if ws.max_row > fila_encabezado:
        ws.auto_filter.ref = f"A{fila_encabezado}:{get_column_letter(len(encabezados))}{ws.max_row}"

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    sufijo = persona.dni if persona else 'reporte'
    response['Content-Disposition'] = f'attachment; filename="asistencia_{sufijo}_{filtros["desde"]}_a_{filtros["hasta"]}.xlsx"'
    wb.save(response)
    return response


@login_required
def reportes_exportar_pdf(request):
    _requiere_permiso(request, 'ver_reportes')
    _, filtros = _filtrar_reporte(request)
    persona = Persona.objects.filter(pk=filtros['persona_id']).first() if filtros['persona_id'] else None
    resumen_diario = _resumen_diario_persona(persona, filtros['desde'], filtros['hasta']) if persona else None

    response = HttpResponse(content_type='application/pdf')
    sufijo = persona.dni if persona else 'reporte'
    response['Content-Disposition'] = f'attachment; filename="asistencia_{sufijo}_{filtros["desde"]}_a_{filtros["hasta"]}.pdf"'

    doc = SimpleDocTemplate(
        response, pagesize=A4,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm,
    )
    estilos = getSampleStyleSheet()
    titulo_estilo = ParagraphStyle('Titulo', parent=estilos['Heading1'], textColor=colors.HexColor('#1B2A4A'))
    subtitulo_estilo = ParagraphStyle('Subtitulo', parent=estilos['Normal'], textColor=colors.HexColor('#5b6b8c'))

    nombre_institucion = getattr(settings, 'INSTITUCION_NOMBRE', 'Mi Colegio')
    if persona:
        nombre_persona = (
            f"{persona.apellidos}, {persona.nombres} — DNI {persona.dni} "
            f"({persona.get_tipo_personal_display()})"
        )
    else:
        nombre_persona = 'Sin trabajador seleccionado'

    elementos = [
        Paragraph(f"{nombre_institucion} — Reporte de Asistencia", titulo_estilo),
        Paragraph(f"Reporte de Asistencia del trabajador: {nombre_persona}", subtitulo_estilo),
        Paragraph(
            f"Desde {filtros['desde']:%d/%m/%Y} hasta {filtros['hasta']:%d/%m/%Y}",
            subtitulo_estilo,
        ),
        Spacer(1, 0.6 * cm),
    ]

    datos_tabla = [['Fecha', 'Día', 'Hora', 'Estado']]
    for d in (resumen_diario or []):
        hora_texto = d['marca'].hora.strftime('%H:%M:%S') if d['marca'] else '—'
        datos_tabla.append([d['fecha'].strftime('%d/%m/%Y'), d['dia'], hora_texto, _estado_texto(d)])

    tabla = Table(datos_tabla, repeatRows=1, colWidths=[3.5 * cm, 3.5 * cm, 3 * cm, 5 * cm])
    estilo_tabla = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1B2A4A')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E4E0D3')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F6F4EE')]),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]
    for idx, d in enumerate(resumen_diario or [], start=1):
        if d['estado'] == 'falta':
            estilo_tabla.append(('TEXTCOLOR', (3, idx), (3, idx), colors.HexColor('#A6373D')))
        elif d['estado'] == 'tarde':
            estilo_tabla.append(('TEXTCOLOR', (3, idx), (3, idx), colors.HexColor('#B4552F')))
    tabla.setStyle(TableStyle(estilo_tabla))
    elementos.append(tabla)

    doc.build(elementos)
    return response

# ─────────────────────────────────────────────────────────────────────────
# Reporte general (todo el personal, un periodo de fechas)
# ─────────────────────────────────────────────────────────────────────────

TIPOS_PERSONAL_VALIDOS = {codigo for codigo, _ in Persona.TIPO_CHOICES}

def _filtros_reporte_general(request):
    hoy = date.today()
    desde = _parsear_fecha(request.GET.get('desde', ''), hoy.replace(day=1))
    hasta = _parsear_fecha(request.GET.get('hasta', ''), hoy)
    tipo = request.GET.get('tipo', '').strip()
    if tipo not in TIPOS_PERSONAL_VALIDOS:
        tipo = ''
    return desde, hasta, tipo


@login_required
def reporte_general(request):
    _requiere_permiso(request, 'ver_reportes')
    desde, hasta, tipo = _filtros_reporte_general(request)
    filas = _reporte_general(desde, hasta, tipo=tipo)

    return render(request, 'asistencia/reporte_general.html', {
        'filas': filas,
        'desde': desde,
        'hasta': hasta,
        'tipo_seleccionado': tipo,
        'tipos_personal': Persona.TIPO_CHOICES,
        'active_menu': 'reporte_general',
    })


@login_required
def reporte_general_exportar_excel(request):
    _requiere_permiso(request, 'ver_reportes')
    desde, hasta, tipo = _filtros_reporte_general(request)
    filas = _reporte_general(desde, hasta, tipo=tipo) or []

    wb = Workbook()
    ws = wb.active
    ws.title = 'Reporte general'

    nombre_institucion = getattr(settings, 'INSTITUCION_NOMBRE', 'Mi Colegio')
    etiqueta_tipo = tipo if tipo else 'Todo el personal'

    # Título y subtítulo dentro de la hoja (filas 1 y 2)
    ws.merge_cells('A1:F1')
    ws['A1'] = f"{nombre_institucion} — Reporte de Asistencia"
    ws['A1'].font = Font(bold=True, size=14, color='1B2A4A')
    ws['A1'].alignment = Alignment(horizontal='left', vertical='center')
    ws.row_dimensions[1].height = 24

    ws.merge_cells('A2:F2')
    ws['A2'] = f"Reporte de Asistencia desde {desde:%d/%m/%Y} hasta {hasta:%d/%m/%Y} · {etiqueta_tipo}"
    ws['A2'].font = Font(italic=True, size=10, color='5B6B8C')
    ws['A2'].alignment = Alignment(horizontal='left', vertical='center')
    ws.row_dimensions[2].height = 18

    # Fila 3 en blanco, fila 4 encabezados de tabla
    fila_encabezado = 4
    encabezados = ['Trabajador', 'DNI', 'Tipo', 'Días con asistencia', 'Faltas', 'Minutos de tardanza']
    for col, titulo in enumerate(encabezados, start=1):
        celda = ws.cell(row=fila_encabezado, column=col, value=titulo)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='1B2A4A')
        celda.alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[fila_encabezado].height = 22

    for fila in filas:
        p = fila['persona']
        tipo_texto = p.get_tipo_personal_display()
        if fila['sin_horario']:
            ws.append([f"{p.apellidos}, {p.nombres}", p.dni, tipo_texto, 'Sin horario asignado', '', ''])
        else:
            ws.append([
                f"{p.apellidos}, {p.nombres}", p.dni, tipo_texto,
                fila['dias_asistencia'], fila['faltas'], fila['minutos_tardanza'],
            ])

    anchos = [28, 12, 16, 20, 10, 20]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho

    ws.freeze_panes = f'A{fila_encabezado + 1}'
    ws.auto_filter.ref = f"A{fila_encabezado}:{get_column_letter(len(encabezados))}{ws.max_row}"

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    sufijo_tipo = f"_{tipo.lower()}" if tipo else ""
    response['Content-Disposition'] = f'attachment; filename="reporte_general{sufijo_tipo}_{desde}_a_{hasta}.xlsx"'
    wb.save(response)
    return response


@login_required
def reporte_general_exportar_pdf(request):
    _requiere_permiso(request, 'ver_reportes')  
    desde, hasta, tipo = _filtros_reporte_general(request)
    filas = _reporte_general(desde, hasta, tipo=tipo) or []

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="reporte_general_{desde}_a_{hasta}.pdf"'

    doc = SimpleDocTemplate(
        response, pagesize=landscape(A4),
        leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm,
    )
    estilos = getSampleStyleSheet()
    titulo_estilo = ParagraphStyle('Titulo', parent=estilos['Heading1'], textColor=colors.HexColor('#1B2A4A'))
    subtitulo_estilo = ParagraphStyle('Subtitulo', parent=estilos['Normal'], textColor=colors.HexColor('#5b6b8c'))

    nombre_institucion = getattr(settings, 'INSTITUCION_NOMBRE', 'Mi Colegio')

    elementos = [
        Paragraph(f"{nombre_institucion} — Reporte general de asistencia", titulo_estilo),
        Paragraph(f"Periodo: {desde:%d/%m/%Y} al {hasta:%d/%m/%Y} · Todo el personal", subtitulo_estilo),
        Spacer(1, 0.6 * cm),
    ]

    datos_tabla = [['Trabajador', 'DNI', 'Días con\nasistencia', 'Faltas', 'Minutos de\ntardanza']]
    for fila in filas:
        p = fila['persona']
        if fila['sin_horario']:
            datos_tabla.append([f"{p.apellidos}, {p.nombres}", p.dni, 'Sin horario asignado', '', ''])
        else:
            datos_tabla.append([
                f"{p.apellidos}, {p.nombres}", p.dni,
                str(fila['dias_asistencia']), str(fila['faltas']), str(fila['minutos_tardanza']),
            ])

    tabla = Table(datos_tabla, repeatRows=1, colWidths=[7*cm, 3*cm, 3.5*cm, 3*cm, 3.5*cm])
    estilo_tabla = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1B2A4A')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ALIGN', (2, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E4E0D3')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F6F4EE')]),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]
    # Resaltar en rojo suave las filas con faltas
    for idx, fila in enumerate(filas, start=1):
        if not fila['sin_horario'] and fila['faltas']:
            estilo_tabla.append(('TEXTCOLOR', (3, idx), (3, idx), colors.HexColor('#A6373D')))
    tabla.setStyle(TableStyle(estilo_tabla))
    elementos.append(tabla)

    doc.build(elementos)
    return response


# ─────────────────────────────────────────────────────────────────────────
# Dispositivos biométricos (Hikvision)
# ─────────────────────────────────────────────────────────────────────────

def _texto_resumen(equipo, r):
    """Mensaje para el usuario con el resultado de una sincronización."""
    if r['error']:
        return 'error', f"{equipo.nombre}: {r['error']}"
    texto = f"{equipo.nombre}: {r['nuevos']} marcación(es) nueva(s)"
    if r['duplicados']:
        texto += f", {r['duplicados']} ya estaban registradas"
    if r['omitidos']:
        texto += f", {r['omitidos']} omitida(s) por la espera mínima"
    if r['desconocidos']:
        texto += (". Hay DNI en el equipo que no están registrados en Personas: "
                  + ', '.join(sorted(r['desconocidos'])))
        return 'warning', texto
    return 'success', texto


@login_required
def dispositivos_list(request):
    _requiere_permiso(request, 'gestionar_dispositivos')
    return render(request, 'asistencia/dispositivos_list.html', {
        'dispositivos': DispositivoBiometrico.objects.all(),
        'sedes': dict(Persona.SEDE_CHOICES),
        'active_menu': 'dispositivos',
    })


@login_required
def dispositivo_create(request):
    _requiere_permiso(request, 'gestionar_dispositivos')
    if request.method == 'POST':
        form = DispositivoForm(request.POST)
        if form.is_valid():
            equipo = form.save()
            messages.success(request, f'Dispositivo "{equipo.nombre}" registrado. Usa "Probar conexión" para verificarlo.')
            return redirect('dispositivos_list')
    else:
        form = DispositivoForm(initial={'puerto': 80})
    return render(request, 'asistencia/dispositivo_form.html', {
        'form': form, 'modo': 'crear', 'active_menu': 'dispositivos',
    })


@login_required
def dispositivo_update(request, pk):
    _requiere_permiso(request, 'gestionar_dispositivos')
    equipo = get_object_or_404(DispositivoBiometrico, pk=pk)
    if request.method == 'POST':
        form = DispositivoForm(request.POST, instance=equipo)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cambios guardados.')
            return redirect('dispositivos_list')
    else:
        form = DispositivoForm(instance=equipo)
    return render(request, 'asistencia/dispositivo_form.html', {
        'form': form, 'modo': 'editar', 'equipo': equipo, 'active_menu': 'dispositivos',
    })


@login_required
def dispositivo_delete(request, pk):
    _requiere_permiso(request, 'gestionar_dispositivos')
    equipo = get_object_or_404(DispositivoBiometrico, pk=pk)
    if request.method == 'POST':
        nombre = equipo.nombre
        equipo.delete()
        messages.success(request, f'Dispositivo "{nombre}" eliminado. Sus marcaciones ya importadas se conservan.')
        return redirect('dispositivos_list')
    return render(request, 'asistencia/confirm_delete.html', {
        'titulo': 'Eliminar dispositivo',
        'mensaje': f'¿Eliminar el dispositivo "{equipo.nombre}"? Las marcaciones que ya se importaron NO se borran.',
        'cancel_url': 'dispositivos_list',
        'active_menu': 'dispositivos',
    })


@login_required
def dispositivo_probar(request, pk):
    _requiere_permiso(request, 'gestionar_dispositivos')
    equipo = get_object_or_404(DispositivoBiometrico, pk=pk)
    if request.method == 'POST':
        try:
            info = probar_conexion(equipo)
        except HikvisionError as error:
            equipo.ultimo_estado = str(error)[:255]
            equipo.ultimo_error = True
            if error.credenciales:
                equipo.credenciales_invalidas = True
            equipo.save(update_fields=['ultimo_estado', 'ultimo_error', 'credenciales_invalidas'])
            messages.error(request, f'{equipo.nombre}: {error}')
        else:
            equipo.ultimo_error = False
            equipo.credenciales_invalidas = False
            equipo.ultimo_estado = 'Conexión verificada'
            equipo.save(update_fields=['ultimo_estado', 'ultimo_error', 'credenciales_invalidas'])
            detalle = ' · '.join(filter(None, [info.get('model'), f"serie {info['serialNumber']}" if info.get('serialNumber') else '']))
            messages.success(request, f"{equipo.nombre}: conexión correcta" + (f" ({detalle})" if detalle else '') + '.')
    return redirect('dispositivos_list')


@login_required
def dispositivo_sincronizar(request, pk):
    _requiere_permiso(request, 'gestionar_dispositivos')
    equipo = get_object_or_404(DispositivoBiometrico, pk=pk)
    if request.method == 'POST':
        nivel, texto = _texto_resumen(equipo, sincronizar_dispositivo(equipo))
        getattr(messages, nivel)(request, texto)
    return redirect('dispositivos_list')


@login_required
def sincronizar_todos(request):
    _requiere_permiso(request, 'gestionar_dispositivos')
    if request.method == 'POST':
        equipos = DispositivoBiometrico.objects.filter(activo=True)
        if not equipos:
            messages.warning(request, 'No hay dispositivos activos registrados.')
        for equipo in equipos:
            nivel, texto = _texto_resumen(equipo, sincronizar_dispositivo(equipo))
            getattr(messages, nivel)(request, texto)
    destino = request.POST.get('next') or 'dashboard'
    return redirect(destino if destino in ('dashboard', 'dispositivos_list') else 'dashboard')


# ─────────────────────────────────────────────────────────────────────────
# Enviar personas (datos + rostro) al dispositivo
# ─────────────────────────────────────────────────────────────────────────

def _texto_envio(equipo, r):
    """Mensaje para el usuario con el resultado de enviar varias personas a un equipo."""
    if r['abortado']:
        return 'error', f"{equipo.nombre}: se detuvo el envío ({r['abortado']}). Enviadas antes del fallo: {r['enviados']}."
    partes = [f"{r['enviados']} enviada(s)"]
    if r['sin_cambios']:
        partes.append(f"{r['sin_cambios']} ya estaban al día")
    if r['sin_foto']:
        partes.append(f"{r['sin_foto']} sin foto (no se enviaron)")
    texto = f"{equipo.nombre}: " + ', '.join(partes)
    if r['errores']:
        texto += f". {len(r['errores'])} con problema: " + ' | '.join(r['errores'][:5])
        if len(r['errores']) > 5:
            texto += ' …'
        return 'warning', texto
    return 'success', texto


@login_required
def persona_enviar(request, pk):
    _requiere_permiso(request, 'gestionar_dispositivos')
    persona = get_object_or_404(Persona, pk=pk)
    if request.method == 'POST':
        equipos = DispositivoBiometrico.objects.filter(activo=True)
        if not equipos:
            messages.warning(request, 'No hay dispositivos activos. Registra uno en Dispositivos.')
        for equipo in equipos:
            try:
                r = enviar_persona(equipo, persona, forzar=True)
            except HikvisionError as error:
                registrar_fallo(equipo, error)
                messages.error(request, f'{equipo.nombre}: {error}')
                continue
            nivel = {'enviado': 'success', 'sin_cambios': 'success', 'sin_foto': 'warning'}.get(r['estado'], 'error')
            getattr(messages, nivel)(request, f"{equipo.nombre}: {persona} — {r['mensaje']}")
    return redirect('personas_list')


@login_required
def dispositivo_enviar_personal(request, pk):
    _requiere_permiso(request, 'gestionar_dispositivos')
    equipo = get_object_or_404(DispositivoBiometrico, pk=pk)
    if request.method == 'POST':
        nivel, texto = _texto_envio(equipo, enviar_personal(equipo, forzar=request.POST.get('forzar') == '1'))
        getattr(messages, nivel)(request, texto)
    return redirect('dispositivos_list')


@login_required
def enviar_personal_todos(request):
    _requiere_permiso(request, 'gestionar_dispositivos')
    if request.method == 'POST':
        equipos = DispositivoBiometrico.objects.filter(activo=True)
        if not equipos:
            messages.warning(request, 'No hay dispositivos activos. Registra uno en Dispositivos.')
        for equipo in equipos:
            nivel, texto = _texto_envio(equipo, enviar_personal(equipo))
            getattr(messages, nivel)(request, texto)
    return redirect('personas_list')


# ─────────────────────────────────────────────────────────────────────────
# Usuarios (acceso al portal)
# ─────────────────────────────────────────────────────────────────────────

@login_required
def usuarios_list(request):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    usuarios = User.objects.all().order_by('username')
    return render(request, 'asistencia/usuarios_list.html', {
        'usuarios': usuarios, 'active_menu': 'usuarios',
    })


@login_required
def usuario_create(request):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    if request.method == 'POST':
        form = UsuarioCreateForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Usuario creado correctamente.')
            return redirect('usuarios_list')
    else:
        form = UsuarioCreateForm()
    return render(request, 'asistencia/usuario_form.html', {
        'form': form, 'modo': 'crear', 'active_menu': 'usuarios',
    })


@login_required
def usuario_update(request, pk):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    usuario = get_object_or_404(User, pk=pk)
    if usuario.is_superuser and not request.user.is_superuser:
        messages.error(request, 'No puedes modificar una cuenta de superusuario.')
        return redirect('usuarios_list')
    if request.method == 'POST':
        form = UsuarioEditForm(request.POST, instance=usuario)
        if form.is_valid():
            form.save()
            messages.success(request, 'Usuario actualizado.')
            return redirect('usuarios_list')
    else:
        form = UsuarioEditForm(instance=usuario)
    return render(request, 'asistencia/usuario_form.html', {
        'form': form, 'modo': 'editar', 'usuario': usuario, 'active_menu': 'usuarios',
    })


@login_required
def usuario_delete(request, pk):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    usuario = get_object_or_404(User, pk=pk)
    if usuario.is_superuser:
        messages.error(request, 'Las cuentas de superusuario están protegidas y no se pueden eliminar.')
        return redirect('usuarios_list')
    if usuario == request.user:
        messages.error(request, 'No puedes eliminar tu propio usuario mientras tienes la sesión iniciada.')
        return redirect('usuarios_list')
    if request.method == 'POST':
        nombre = usuario.get_full_name() or usuario.username
        usuario.delete()
        messages.success(request, f'Usuario "{nombre}" eliminado.')
        return redirect('usuarios_list')
    return render(request, 'asistencia/confirm_delete.html', {
        'titulo': 'Eliminar usuario',
        'mensaje': f'¿Eliminar el acceso de "{usuario.username}"? Ya no podrá iniciar sesión en el portal.',
        'cancel_url': 'usuarios_list',
        'active_menu': 'usuarios',
    })


# ─────────────────────────────────────────────────────────────────────────
# Grupos
# ─────────────────────────────────────────────────────────────────────────

@login_required
def grupos_list(request):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    grupos = Group.objects.all().order_by('name')
    form = GrupoForm()
    if request.method == 'POST':
        form = GrupoForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Grupo creado correctamente.')
            return redirect('grupos_list')
    return render(request, 'asistencia/grupos_list.html', {
        'grupos': grupos, 'form': form, 'active_menu': 'grupos',
    })

@login_required
def grupo_update(request, pk):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    grupo = get_object_or_404(Group, pk=pk)
    if request.method == 'POST':
        form = GrupoEditForm(request.POST, instance=grupo)
        if form.is_valid():
            form.save()
            messages.success(request, f'Grupo "{grupo.name}" actualizado.')
            return redirect('grupos_list')
    else:
        form = GrupoEditForm(instance=grupo)
    return render(request, 'asistencia/grupo_form.html', {
        'form': form, 'grupo': grupo, 'active_menu': 'grupos',
    })


@login_required
def grupo_delete(request, pk):
    _requiere_permiso(request, 'gestionar_usuarios_permisos')
    grupo = get_object_or_404(Group, pk=pk)
    if request.method == 'POST':
        nombre = grupo.name
        grupo.delete()
        messages.success(request, f'Grupo "{nombre}" eliminado.')
        return redirect('grupos_list')
    return render(request, 'asistencia/confirm_delete.html', {
        'titulo': 'Eliminar grupo',
        'mensaje': f'¿Eliminar el grupo "{grupo.name}"?',
        'cancel_url': 'grupos_list',
        'active_menu': 'grupos',
    })
