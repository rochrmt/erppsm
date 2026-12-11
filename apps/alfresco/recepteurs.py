from django.dispatch import receiver

from apps.parapheur.models import Circuit
from apps.parapheur.signals import circuit_termine


@receiver(circuit_termine, sender=Circuit)
def archiver_dans_alfresco(sender, circuit, **kwargs):
    """Tout document dont le circuit se termine (toutes les étapes signées) part dans Alfresco."""
    from . import services

    services.mettre_en_file(circuit)
