from django.db import transaction
from rest_framework import decorators, mixins, response, status, viewsets

from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.permissions import DroitModule, PorteeQuerysetMixin
from apps.core.utils import auditer

from apps.notifications.alertes import demande_creee, demande_traitee

from .models import Article, DemandeMateriel, Mouvement
from .serializers import ArticleSerializer, CatalogueSerializer, DemandeSerializer, MouvementSerializer
from .services import mouvementer


def gestionnaire_stock(user):
    n, p = droits.droit(user, "logistique")
    return n >= droits.ECRITURE and p == "tous"


class ArticleViewSet(viewsets.ModelViewSet):
    """Articles en stock. Les agents voient le catalogue ; la Direction de la Logistique gère les stocks."""

    queryset = Article.objects.all()
    permission_classes = [DroitModule]
    module = "logistique"
    search_fields = ["code", "designation", "categorie"]
    filterset_fields = ["categorie", "magasin"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_serializer_class(self):
        return ArticleSerializer if droits.droit(self.request.user, "logistique")[1] == "tous" else CatalogueSerializer

    def _gestion(self):
        if not gestionnaire_stock(self.request.user):
            raise ErreurMetier("Opération réservée à la Direction de la Logistique.", statut=status.HTTP_403_FORBIDDEN)

    def perform_create(self, s):
        self._gestion()
        s.save()

    def perform_update(self, s):
        self._gestion()
        s.save()

    @decorators.action(detail=True, methods=["post"])
    def mouvement(self, request, pk=None):
        """Corps : {"sens": "entree"|"sortie", "quantite": 10, "origine_destination": "..."}"""
        self._gestion()
        try:
            qte = int(request.data.get("quantite") or 0)
        except (TypeError, ValueError):
            raise ErreurMetier("Quantité invalide.")
        m = mouvementer(self.get_object(), request.data.get("sens"), qte,
                        request.data.get("origine_destination", ""), request.user)
        auditer(request, f"{m.get_sens_display()} de stock", m.article.code, quantite=m.quantite)
        return response.Response(MouvementSerializer(m).data, status=status.HTTP_201_CREATED)


class MouvementViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = MouvementSerializer
    permission_classes = [DroitModule]
    module = "logistique"
    filterset_fields = ["article", "sens"]

    def get_queryset(self):
        if droits.droit(self.request.user, "logistique")[1] != "tous":
            return Mouvement.objects.none()
        return Mouvement.objects.select_related("article", "auteur")


class DemandeViewSet(PorteeQuerysetMixin, mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin,
                     viewsets.GenericViewSet):
    queryset = DemandeMateriel.objects.select_related("demandeur", "service", "article")
    serializer_class = DemandeSerializer
    permission_classes = [DroitModule]
    module = "logistique"
    champ_service = "service"
    champ_proprietaire = "demandeur"
    filterset_fields = ["statut", "service"]

    def perform_create(self, s):
        d = s.save(demandeur=self.request.user, service=self.request.user.service)
        auditer(self.request, "Demande de matériel", d.article.code, quantite=d.quantite)
        demande_creee(d)

    def _traiter(self, request, statut):
        if not gestionnaire_stock(request.user):
            raise ErreurMetier("Opération réservée à la Direction de la Logistique.", statut=status.HTTP_403_FORBIDDEN)
        with transaction.atomic():
            d = DemandeMateriel.objects.select_for_update().get(pk=self.get_object().pk)
            if d.statut != "en_attente":
                raise ErreurMetier("Cette demande a déjà été traitée.")
            if statut == "livree":
                mouvementer(d.article, "sortie", d.quantite, d.service.nom, request.user)
            d.statut, d.traitee_par, d.commentaire = statut, request.user, request.data.get("commentaire", "")[:255]
            d.save()
        auditer(request, f"Demande {d.get_statut_display().lower()}", d.article.code)
        demande_traitee(d, request.user)
        return response.Response(self.get_serializer(d).data)

    @decorators.action(detail=True, methods=["post"])
    def livrer(self, request, pk=None):
        return self._traiter(request, "livree")

    @decorators.action(detail=True, methods=["post"])
    def refuser(self, request, pk=None):
        return self._traiter(request, "refusee")
