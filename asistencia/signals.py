from django.db.models.signals import post_save
from django.dispatch import receiver

from .hikvision import reabrir_pendientes
from .models import Persona


@receiver(post_save, sender=Persona)
def persona_registrada(sender, instance, created, **kwargs):
    """Al registrar una persona, recupera las marcaciones que su DNI ya tenía en los equipos."""
    if created:
        reabrir_pendientes(instance.dni)
