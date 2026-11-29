from django.contrib import admin

from .models import Asistencia, BloquePlantilla, HorarioAsignado, Persona, PlantillaHorario


@admin.register(Persona)
class PersonaAdmin(admin.ModelAdmin):
    list_display = ('apellidos', 'nombres', 'dni', 'tipo_personal', 'estado')
    list_filter = ('tipo_personal', 'estado')
    search_fields = ('nombres', 'apellidos', 'dni')


@admin.register(Asistencia)
class AsistenciaAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'hora', 'persona', 'sede', 'distancia_biometrica', 'metodo')
    list_filter = ('fecha', 'sede', 'metodo')
    search_fields = ('persona__nombres', 'persona__apellidos', 'persona__dni')


class BloquePlantillaInline(admin.TabularInline):
    model = BloquePlantilla
    extra = 0


@admin.register(PlantillaHorario)
class PlantillaHorarioAdmin(admin.ModelAdmin):
    inlines = [BloquePlantillaInline]


admin.site.register(HorarioAsignado)
