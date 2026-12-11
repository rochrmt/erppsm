from django.dispatch import receiver

from apps.parapheur.models import Circuit
from apps.parapheur.signals import circuit_termine


@receiver(circuit_termine, sender=Circuit)
def conge_approuve(sender, circuit, **kwargs):
    """Quand le Ministre signe une demande de congé, l'agent passe « En congé » si la période a commencé."""
    from .services import mettre_a_jour_statuts

    if hasattr(circuit, "conge"):
        mettre_a_jour_statuts()
