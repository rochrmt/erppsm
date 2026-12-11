from rest_framework import mixins, viewsets

from . import droits
from .models import JournalAudit, Service
from .permissions import DroitModule
from .serializers import JournalAuditSerializer, ServiceSerializer


class ServiceViewSet(viewsets.ReadOnlyModelViewSet):
    """Liste des services (accessible à tout utilisateur connecté)."""

    queryset = Service.objects.filter(actif=True)
    serializer_class = ServiceSerializer
    pagination_class = None


class JournalAuditViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Journal d'audit : réservé à l'administration des comptes (niveau validation)."""

    queryset = JournalAudit.objects.select_related("utilisateur")
    serializer_class = JournalAuditSerializer
    permission_classes = [DroitModule]
    module = "utilisateurs"
    niveaux_actions = {"list": droits.VALIDATION}
    filterset_fields = ["action", "utilisateur"]
    search_fields = ["objet", "action"]
