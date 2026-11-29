from django.conf import settings


def institucion(request):
    """Datos de la institución, disponibles en todas las plantillas.

    Se leen desde el archivo .env (INSTITUCION_NOMBRE / INSTITUCION_SIGLAS)
    para que el mismo proyecto pueda reutilizarse con cualquier colegio
    sin tocar las plantillas.
    """
    return {
        'institucion_nombre': getattr(settings, 'INSTITUCION_NOMBRE', 'Mi Colegio'),
        'institucion_siglas': getattr(settings, 'INSTITUCION_SIGLAS', 'EDU'),
    }
