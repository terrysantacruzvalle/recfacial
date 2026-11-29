"""
URL configuration for sistema_asistencia project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.urls import path, re_path
from django.views.generic import RedirectView
from django.views.static import serve

from asistencia import views as v

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', RedirectView.as_view(pattern_name='dashboard', permanent=False)),

    path('login/', v.PortalLoginView.as_view(), name='login'),
    path('logout/', v.PortalLogoutView.as_view(), name='logout'),
    path('dashboard/', v.dashboard, name='dashboard'),

    path('personas/', v.personas_list, name='personas_list'),
    path('personas/nuevo/', v.persona_create, name='persona_create'),
    path('personas/carga-masiva/', v.personas_carga_masiva, name='personas_carga_masiva'),
    path('personas/plantilla.xlsx', v.personas_plantilla_excel, name='personas_plantilla_excel'),
    path('personas/<int:pk>/editar/', v.persona_update, name='persona_update'),
    path('personas/<int:pk>/eliminar/', v.persona_delete, name='persona_delete'),
    path('personas/<int:pk>/horario/', v.persona_horarios, name='persona_horarios'),
    path('personas/<int:pk>/horario/aplicar-plantilla/', v.persona_aplicar_plantilla, name='persona_aplicar_plantilla'),
    path('horarios/<int:pk>/eliminar/', v.horario_delete, name='horario_delete'),

    path('plantillas/', v.plantillas_list, name='plantillas_list'),
    path('plantillas/<int:pk>/', v.plantilla_detail, name='plantilla_detail'),
    path('plantillas/<int:pk>/eliminar/', v.plantilla_delete, name='plantilla_delete'),
    path('plantillas/<int:pk>/aplicar/', v.plantilla_aplicar, name='plantilla_aplicar'),
    path('plantillas/bloques/<int:pk>/eliminar/', v.plantilla_bloque_delete, name='plantilla_bloque_delete'),

    path('asistencias/', v.asistencias_list, name='asistencias_list'),
    path('asistencias/<int:pk>/eliminar/', v.asistencia_delete, name='asistencia_delete'),

    path('reportes/', v.reportes, name='reportes'),
    path('reportes/exportar.xlsx', v.reportes_exportar_excel, name='reportes_exportar_excel'),
    path('reportes/exportar.pdf', v.reportes_exportar_pdf, name='reportes_exportar_pdf'),

    path('reportes/general/', v.reporte_general, name='reporte_general'),
    path('reportes/general/exportar.xlsx', v.reporte_general_exportar_excel, name='reporte_general_exportar_excel'),
    path('reportes/general/exportar.pdf', v.reporte_general_exportar_pdf, name='reporte_general_exportar_pdf'),

    path('personas/enviar-todo/', v.enviar_personal_todos, name='enviar_personal_todos'),
    path('personas/<int:pk>/enviar/', v.persona_enviar, name='persona_enviar'),
    path('dispositivos/<int:pk>/enviar-personal/', v.dispositivo_enviar_personal, name='dispositivo_enviar_personal'),

    path('dispositivos/', v.dispositivos_list, name='dispositivos_list'),
    path('dispositivos/nuevo/', v.dispositivo_create, name='dispositivo_create'),
    path('dispositivos/sincronizar/', v.sincronizar_todos, name='sincronizar_todos'),
    path('dispositivos/<int:pk>/editar/', v.dispositivo_update, name='dispositivo_update'),
    path('dispositivos/<int:pk>/eliminar/', v.dispositivo_delete, name='dispositivo_delete'),
    path('dispositivos/<int:pk>/probar/', v.dispositivo_probar, name='dispositivo_probar'),
    path('dispositivos/<int:pk>/sincronizar/', v.dispositivo_sincronizar, name='dispositivo_sincronizar'),

    path('usuarios/', v.usuarios_list, name='usuarios_list'),
    path('usuarios/nuevo/', v.usuario_create, name='usuario_create'),
    path('usuarios/<int:pk>/editar/', v.usuario_update, name='usuario_update'),
    path('usuarios/<int:pk>/eliminar/', v.usuario_delete, name='usuario_delete'),

    path('grupos/', v.grupos_list, name='grupos_list'),
    path('grupos/<int:pk>/editar/', v.grupo_update, name='grupo_update'),
    path('grupos/<int:pk>/eliminar/', v.grupo_delete, name='grupo_delete'),
    path('grupos/<int:pk>/asignar/', v.grupo_asignar, name='grupo_asignar'),
]

# Fotos del personal y evidencias: solo se pueden ver con la sesión iniciada.
# (Se sirven con o sin DEBUG, porque el sistema corre en una red local.)
urlpatterns += [
    re_path(
        r'^media/(?P<path>.*)$',
        login_required(serve),
        {'document_root': settings.MEDIA_ROOT},
    ),
]
