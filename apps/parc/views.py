from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import decorators, mixins, response, status, viewsets

from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.permissions import DroitModule, PorteeQuerysetMixin
from apps.core.utils import auditer
from apps.logistique.models import Article
from apps.logistique.services import mouvementer

from .models import BonCarburant, Mission, Vehicule
from .serializers import BonCarburantSerializer, MissionSerializer, VehiculeSerializer


def gestion_parc(user):
    n, p = droits.droit(user, "parc")
    return n >= droits.ECRITURE and p == "tous"


def exiger_gestion(user):
    if not gestion_parc(user):
        raise ErreurMetier("Opération réservée à la Direction de la Logistique.", statut=status.HTTP_403_FORBIDDEN)


class VehiculeViewSet(PorteeQuerysetMixin, viewsets.ModelViewSet):
    queryset = Vehicule.objects.select_related("service_affectation", "chauffeur")
    serializer_class = VehiculeSerializer
    permission_classes = [DroitModule]
    module = "parc"
    champ_service = "service_affectation"
    filterset_fields = ["type", "etat", "service_affectation"]
    search_fields = ["immatriculation", "modele"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def perform_create(self, s):
        exiger_gestion(self.request.user)
        s.save()

    def perform_update(self, s):
        exiger_gestion(self.request.user)
        v = s.save()
        auditer(self.request, "Mise à jour véhicule", v.immatriculation)


class MissionViewSet(PorteeQuerysetMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                     viewsets.GenericViewSet):
    """Ordres de mission. Un directeur demande un véhicule ; la Logistique affecte un engin et clôture."""

    queryset = Mission.objects.select_related("vehicule", "demandeur", "service_demandeur")
    serializer_class = MissionSerializer
    permission_classes = [DroitModule]
    module = "parc"
    champ_service = "service_demandeur"
    champ_proprietaire = "demandeur"
    filterset_fields = ["statut", "service_demandeur", "vehicule"]

    @transaction.atomic
    def perform_create(self, s):
        u, v = self.request.user, s.validated_data.get("vehicule")
        if v and not gestion_parc(u):
            raise ErreurMetier("Seule la Logistique affecte un engin. Envoyez la demande sans véhicule.")
        statut = "demandee"
        if v:
            if v.etat != "disponible":
                raise ErreurMetier("Cet engin n'est pas disponible.")
            statut = "en_cours" if s.validated_data["du"] <= timezone.localdate() else "planifiee"
            if statut == "en_cours":
                Vehicule.objects.filter(pk=v.pk).update(etat="en_mission")
        m = s.save(demandeur=u, service_demandeur=u.service, statut=statut)
        auditer(self.request, "Ordre de mission" if v else "Demande de véhicule", m.destination)

    @decorators.action(detail=True, methods=["post"])
    @transaction.atomic
    def affecter(self, request, pk=None):
        exiger_gestion(request.user)
        m = self.get_object()
        if m.statut != "demandee":
            raise ErreurMetier("Cette mission a déjà un engin.")
        v = Vehicule.objects.select_for_update().filter(pk=request.data.get("vehicule")).first()
        if not v or v.etat != "disponible":
            raise ErreurMetier("Engin introuvable ou indisponible.")
        m.vehicule, m.statut = v, ("en_cours" if m.du <= timezone.localdate() else "planifiee")
        m.save()
        if m.statut == "en_cours":
            v.etat = "en_mission"
            v.save(update_fields=["etat"])
        auditer(request, "Affectation véhicule", v.immatriculation, mission=m.pk)
        return response.Response(self.get_serializer(m).data)

    @decorators.action(detail=True, methods=["post"])
    @transaction.atomic
    def cloturer(self, request, pk=None):
        exiger_gestion(request.user)
        m = self.get_object()
        m.statut = "terminee"
        m.save(update_fields=["statut", "modifie_le"])
        if m.vehicule and m.vehicule.etat == "en_mission":
            Vehicule.objects.filter(pk=m.vehicule_id).update(etat="disponible")
        auditer(request, "Mission clôturée", m.vehicule.immatriculation if m.vehicule else m.destination)
        return response.Response(self.get_serializer(m).data)


class BonCarburantViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = BonCarburantSerializer
    permission_classes = [DroitModule]
    module = "parc"

    def get_queryset(self):
        return BonCarburant.objects.select_related("vehicule") if gestion_parc(self.request.user) else BonCarburant.objects.none()

    @transaction.atomic
    def perform_create(self, s):
        exiger_gestion(self.request.user)
        v, litres = s.validated_data["vehicule"], s.validated_data["litres"]
        article = Article.objects.filter(code=settings.CODE_ARTICLE_CARBURANT).first()
        if not article:
            raise ErreurMetier("Article carburant introuvable dans les stocks.")
        mouvementer(article, "sortie", litres, f"Bon carburant {v.immatriculation}", self.request.user)
        s.save(delivre_par=self.request.user)
        auditer(self.request, "Bon de carburant", v.immatriculation, litres=litres)
