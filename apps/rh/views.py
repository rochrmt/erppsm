from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import decorators, mixins, response, status, viewsets
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser

from apps.core import parametres
from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.permissions import DroitModule, PorteeQuerysetMixin
from apps.core.utils import auditer

from apps.core.fichiers import servir_fichier
from apps.core.utils import type_fichier

from .models import Agent, Conge, Contrat, Formation, MouvementCarriere, PieceDossier
from .serializers import (AgentSerializer, CongeSerializer, ContratSerializer, FormationSerializer, MouvementSerializer,
                          PieceDossierSerializer, est_drh)
from .services import appliquer_mouvement, creer_conge, demander_attestation, solde_conges
from .services import tableau_de_bord as indicateurs_rh


class AgentViewSet(PorteeQuerysetMixin, viewsets.ModelViewSet):
    """Fichier du personnel. Écriture réservée à la DRH (portée « tous les services »)."""

    queryset = Agent.objects.select_related("service")
    serializer_class = AgentSerializer
    permission_classes = [DroitModule]
    module = "rh"
    champ_service = "service"
    champ_proprietaire = "utilisateur"
    filterset_fields = ["service", "statut"]
    search_fields = ["nom", "matricule", "poste", "grade"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    niveaux_actions = {"solde": droits.LECTURE, "attestation": droits.LECTURE, "tableau_de_bord": droits.LECTURE,
                       "dossier": droits.LECTURE}

    def _verifier_ecriture(self):
        if not est_drh(self.request.user):
            raise ErreurMetier("Les modifications du fichier du personnel sont réservées à la DRH.", statut=status.HTTP_403_FORBIDDEN)

    def perform_create(self, s):
        self._verifier_ecriture()
        a = s.save()
        auditer(self.request, "Création d'agent", a.matricule)

    def perform_update(self, s):
        self._verifier_ecriture()
        a = s.save()
        auditer(self.request, "Mise à jour RH", a.matricule)

    @decorators.action(detail=True, methods=["get"])
    def dossier(self, request, pk=None):
        """Dossier individuel complet : fiche, contrats, pièces, carrière, formations, solde de congé."""
        a = self.get_object()
        ctx = {"request": request}
        return response.Response({
            "agent": AgentSerializer(a, context=ctx).data,
            "contrats": ContratSerializer(a.contrats.select_related("service"), many=True, context=ctx).data,
            "pieces": PieceDossierSerializer(a.pieces.select_related("ajoute_par"), many=True, context=ctx).data,
            "mouvements": MouvementSerializer(a.mouvements.select_related("ancien_service", "nouveau_service"), many=True, context=ctx).data,
            "formations": FormationSerializer(a.formations.all(), many=True, context=ctx).data,
            "conges": CongeSerializer(a.conges.select_related("circuit")[:30], many=True, context=ctx).data,
            "solde": solde_conges(a, int(request.query_params.get("annee") or timezone.localdate().year)),
            "peut_modifier": est_drh(request.user),
        })

    @decorators.action(detail=True, methods=["get"])
    def solde(self, request, pk=None):
        return response.Response(solde_conges(self.get_object(), int(request.query_params.get("annee") or timezone.localdate().year)))

    @decorators.action(detail=True, methods=["post"])
    def attestation(self, request, pk=None):
        """Demande d'attestation de travail : générée par l'ERP, signée par le DRH dans le parapheur (QR code de vérification)."""
        a = self.get_object()
        if a.utilisateur_id != request.user.pk and not est_drh(request.user):
            raise ErreurMetier("Vous ne pouvez demander une attestation que pour vous-même.", statut=status.HTTP_403_FORBIDDEN)
        c = demander_attestation(a, request.user)
        auditer(request, "Demande d'attestation de travail", a.matricule, code=c.code)
        return response.Response({"circuit": c.pk, "code": c.code, "document": c.document_id, "reference": c.document.reference},
                                 status=status.HTTP_201_CREATED)

    @decorators.action(detail=False, methods=["get"], url_path="tableau-de-bord")
    def tableau_de_bord(self, request):
        return response.Response(indicateurs_rh(list(self.get_queryset().select_related("service"))))


class CongeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """
    Congés. Tout agent dépose sa propre demande ; la DRH peut saisir pour un autre agent.
    Circuit : visa DRH → visa Directeur de cabinet → signature du Ministre (via le parapheur).
    """

    serializer_class = CongeSerializer
    queryset = Conge.objects.none()  # pour la documentation ; voir get_queryset
    permission_classes = [DroitModule]
    module = "rh"
    niveaux_actions = {"create": droits.LECTURE}
    filterset_fields = ["agent", "type"]

    def get_queryset(self):
        u = self.request.user
        q = droits.filtre_portee(u, "rh", "agent__service", "agent__utilisateur") | Q(circuit__etapes__signataire=u)
        qs = Conge.objects.filter(q).distinct().select_related("agent", "circuit").prefetch_related("circuit__etapes__signataire")
        if self.request.query_params.get("a_valider") == "1":
            qs = qs.filter(circuit__etapes__signataire=u, circuit__etapes__statut="en_attente")
        return qs

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        agent = d.get("agent")
        niveau, portee = droits.droit(request.user, "rh")
        if agent is None or getattr(agent, "utilisateur_id", None) == request.user.pk:
            agent = Agent.objects.filter(utilisateur=request.user).first()
            if not agent:
                raise ErreurMetier("Votre compte n'est relié à aucune fiche agent. Contactez la DRH.")
        elif not (niveau >= droits.ECRITURE and portee == "tous"):
            raise ErreurMetier("Seule la DRH peut saisir une demande pour un autre agent.", statut=status.HTTP_403_FORBIDDEN)
        c = creer_conge(agent, d["type"], d["du"], d["au"], d.get("motif", ""), request.user)
        auditer(request, "Demande de congé", agent.nom, code=c.circuit.code)
        return response.Response(self.get_serializer(c).data, status=status.HTTP_201_CREATED)



class _SousDossierViewSet(viewsets.ModelViewSet):
    """Base des éléments du dossier de l'agent : lecture selon la portée RH, écriture réservée à la DRH."""

    permission_classes = [DroitModule]
    module = "rh"
    niveaux_actions = {"fichier": droits.LECTURE}
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    filterset_fields = ["agent"]
    champ_fichier = "fichier"
    libelle = ""

    def get_queryset(self):
        u = self.request.user
        return self.queryset.filter(droits.filtre_portee(u, "rh", "agent__service", "agent__utilisateur")).select_related("agent")

    def _drh(self):
        if not est_drh(self.request.user):
            raise ErreurMetier("Le dossier du personnel est tenu par la DRH.", statut=status.HTTP_403_FORBIDDEN)

    def perform_create(self, s):
        self._drh()
        o = s.save(**self.extra_creation(s))
        auditer(self.request, f"Ajout : {self.libelle}", o.agent.matricule)
        return o

    def extra_creation(self, s):
        return {"cree_par": self.request.user}

    def perform_update(self, s):
        self._drh()
        o = s.save()
        auditer(self.request, f"Modification : {self.libelle}", o.agent.matricule)

    def perform_destroy(self, o):
        self._drh()
        auditer(self.request, f"Suppression : {self.libelle}", o.agent.matricule)
        f = getattr(o, self.champ_fichier)
        o.delete()
        if f:
            f.delete(save=False)

    @decorators.action(detail=True, methods=["get"])
    def fichier(self, request, pk=None):
        o = self.get_object()
        f = getattr(o, self.champ_fichier)
        nom = getattr(o, "nom_fichier", "") or f.name.rsplit("/", 1)[-1]
        auditer(request, f"Téléchargement : {self.libelle}", o.agent.matricule)
        return servir_fichier(f, nom)


class ContratViewSet(_SousDossierViewSet):
    """Contrats et actes d'engagement. Actions : renouveler, résilier."""

    queryset = Contrat.objects.select_related("service", "agent")
    serializer_class = ContratSerializer
    filterset_fields = ["agent", "type"]
    libelle = "contrat"

    def get_queryset(self):
        qs = super().get_queryset()
        etat = self.request.query_params.get("etat")
        j = timezone.localdate()
        if etat == "a_echeance":
            from datetime import timedelta

            from django.conf import settings

            qs = qs.filter(resilie_le__isnull=True, date_fin__gte=j, date_fin__lte=j + timedelta(days=parametres.valeur("RH_ALERTE_CONTRAT_JOURS")),
                           renouvellements__isnull=True)
        elif etat == "en_cours":
            qs = qs.filter(resilie_le__isnull=True, date_debut__lte=j).filter(Q(date_fin__isnull=True) | Q(date_fin__gte=j))
        return qs

    def perform_create(self, s):
        self._drh()
        agent = s.validated_data["agent"]
        en_cours = agent.contrat_en_cours
        if en_cours and (not en_cours.date_fin or en_cours.date_fin >= s.validated_data["date_debut"]):
            raise ErreurMetier(f"{agent.nom} a déjà un contrat en cours ({en_cours.get_type_display()}) : renouvelez-le ou "
                               "résiliez-le d'abord.")
        o = s.save(cree_par=self.request.user, service=s.validated_data.get("service") or agent.service,
                   poste=s.validated_data.get("poste") or agent.poste)
        auditer(self.request, "Ajout : contrat", agent.matricule)

    @decorators.action(detail=True, methods=["post"])
    def renouveler(self, request, pk=None):
        """Crée le contrat suivant à partir de celui-ci : {date_fin, salaire_base?, reference?, fichier?}."""
        self._drh()
        c = self.get_object()
        if c.resilie_le:
            raise ErreurMetier("Ce contrat a été résilié : il ne peut pas être renouvelé.")
        if c.renouvellements.exists():
            raise ErreurMetier("Ce contrat a déjà été renouvelé.")
        from datetime import timedelta

        debut = (c.date_fin or timezone.localdate()) + timedelta(days=1)
        donnees = {"agent": c.agent_id, "type": request.data.get("type") or c.type, "date_debut": request.data.get("date_debut") or debut,
                   "date_fin": request.data.get("date_fin") or None, "poste": c.poste, "service": c.service_id, "categorie": c.categorie,
                   "salaire_base": request.data.get("salaire_base") or c.salaire_base, "financement": c.financement,
                   "reference": request.data.get("reference", "")}
        if "fichier" in request.FILES:
            donnees["fichier"] = request.FILES["fichier"]
        s = ContratSerializer(data=donnees, context={"request": request})
        s.is_valid(raise_exception=True)
        n = s.save(renouvelle=c, cree_par=request.user)
        auditer(request, "Renouvellement de contrat", c.agent.matricule)
        return response.Response(ContratSerializer(n, context={"request": request}).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"])
    def resilier(self, request, pk=None):
        """{date, motif} : met fin au contrat avant son terme."""
        self._drh()
        c = self.get_object()
        motif = (request.data.get("motif") or "").strip()
        if not motif:
            raise ErreurMetier("Indiquez le motif de la fin du contrat.")
        c.resilie_le = request.data.get("date") or timezone.localdate()
        c.motif_resiliation = motif[:255]
        c.save(update_fields=["resilie_le", "motif_resiliation", "modifie_le"])
        auditer(request, "Résiliation de contrat", c.agent.matricule, motif=motif)
        c.refresh_from_db()
        return response.Response(ContratSerializer(c, context={"request": request}).data)


class PieceDossierViewSet(_SousDossierViewSet):
    queryset = PieceDossier.objects.select_related("ajoute_par", "agent")
    serializer_class = PieceDossierSerializer
    filterset_fields = ["agent", "categorie"]
    http_method_names = ["get", "post", "delete", "head", "options"]
    libelle = "pièce du dossier"

    def extra_creation(self, s):
        f = s.validated_data["fichier"]
        return {"ajoute_par": self.request.user, "nom_fichier": f.name[:255], "taille": f.size}


class MouvementViewSet(_SousDossierViewSet):
    """Carrière : chaque mouvement met à jour la fiche (service, poste, grade, échelon, sortie des effectifs)."""

    queryset = MouvementCarriere.objects.select_related("ancien_service", "nouveau_service", "agent")
    serializer_class = MouvementSerializer
    filterset_fields = ["agent", "type"]
    http_method_names = ["get", "post", "delete", "head", "options"]
    libelle = "mouvement de carrière"

    def extra_creation(self, s):
        a = s.validated_data["agent"]
        return {"cree_par": self.request.user, "ancien_service": a.service, "ancien_poste": a.poste, "ancien_grade": a.grade}

    def perform_create(self, s):
        o = super().perform_create(s)
        appliquer_mouvement(o)


class FormationViewSet(_SousDossierViewSet):
    queryset = Formation.objects.select_related("agent")
    serializer_class = FormationSerializer
    filterset_fields = ["agent", "type"]
    champ_fichier = "certificat"
    libelle = "formation"
