from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import decorators, mixins, response, status, viewsets

from apps.comptes.models import Utilisateur
from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.fichiers import servir_fichier
from apps.core.permissions import DroitModule
from apps.core.utils import auditer, sha256_fichier, type_fichier

from .acces import filtre_documents_visibles, peut_modifier, peut_voir
from .models import Document, PieceJointe, Repertoire
from .serializers import (
    AjoutPiecesJointesSerializer, CircuitLibreSerializer, DocumentSerializer, PieceJointeSerializer, RepertoireSerializer,
)


class RepertoireViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = RepertoireSerializer
    permission_classes = [DroitModule]
    module = "gec"
    pagination_class = None

    def get_queryset(self):
        return Repertoire.objects.select_related("service").filter(
            droits.filtre_portee(self.request.user, "gec", "service", None)
        )


class DocumentViewSet(viewsets.ModelViewSet):
    """
    Documents de la GEC. La liste est limitée à la portée de l'utilisateur ;
    s'y ajoutent les documents des circuits où il intervient.
    """

    serializer_class = DocumentSerializer
    permission_classes = [DroitModule]
    module = "gec"
    niveaux_actions = {"telecharger": droits.AUCUN, "retrieve": droits.AUCUN, "pieces_jointes": droits.AUCUN}
    filterset_fields = ["repertoire", "statut", "nature", "service", "confidentialite"]
    search_fields = ["titre", "reference", "nom_fichier"]
    ordering_fields = ["cree_le", "titre", "reference"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        qs = Document.objects.select_related("auteur", "service", "repertoire").prefetch_related("pieces_jointes", "circuits")
        return qs.filter(filtre_documents_visibles(self.request.user)).distinct()

    def perform_create(self, serializer):
        doc = serializer.save()
        auditer(self.request, "Dépôt de document", doc.reference)

    def perform_update(self, serializer):
        if not peut_modifier(self.request.user, serializer.instance):
            raise ErreurMetier("Vous ne pouvez pas modifier ce document.", statut=status.HTTP_403_FORBIDDEN)
        serializer.save()

    def perform_destroy(self, doc):
        if not peut_modifier(self.request.user, doc) or doc.statut not in ("a_traiter", "brouillon") or doc.circuits.exists():
            raise ErreurMetier("Seul un document non engagé dans un circuit peut être supprimé par son auteur ou son service.",
                               statut=status.HTTP_403_FORBIDDEN)
        auditer(self.request, "Suppression de document", doc.reference)
        doc.fichier.delete(save=False)
        doc.delete()

    @decorators.action(detail=True, methods=["get"])
    def telecharger(self, request, pk=None):
        """
        Document principal. S'il est passé dans le parapheur et qu'au moins un visa ou une signature a été donné,
        c'est la version signée qui est remise (visas et signatures apposés, QR code, attestation) ;
        ?original=1 donne le fichier tel qu'il a été déposé.
        """
        doc = self.get_object()
        circuit = doc.circuits.filter(etapes__statut="signe").distinct().order_by("-cree_le").first()
        if circuit and request.query_params.get("original") != "1" and (doc.type_fichier == "PDF" or not doc.fichier):
            from urllib.parse import quote

            from django.http import HttpResponse

            from apps.parapheur.pdf import pdf_signe

            auditer(request, "Téléchargement (version signée)", doc.reference, code=circuit.code)
            base = (doc.nom_fichier.rsplit(".", 1)[0] if doc.nom_fichier else doc.reference.replace("/", "-"))
            nom = f"{base}_{'signe' if circuit.etat == 'signe' else 'en-cours-de-signature'}.pdf"
            rep = HttpResponse(pdf_signe(circuit), content_type="application/pdf")
            rep["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(nom)}"
            return rep
        auditer(request, "Téléchargement", doc.reference)
        if not doc.fichier:
            from apps.parapheur.pdf import pdf_page_de_garde
            from django.http import HttpResponse

            rep = HttpResponse(pdf_page_de_garde(doc), content_type="application/pdf")
            rep["Content-Disposition"] = f'attachment; filename="{doc.reference.replace("/", "-")}.pdf"'
            return rep
        return servir_fichier(doc.fichier, doc.nom_fichier)

    @decorators.action(detail=True, methods=["post"], url_path="pieces-jointes")
    def pieces_jointes(self, request, pk=None):
        doc = self.get_object()
        if not peut_modifier(request.user, doc):
            raise ErreurMetier("Vous ne pouvez pas ajouter de pièce jointe à ce document.", statut=status.HTTP_403_FORBIDDEN)
        s = AjoutPiecesJointesSerializer(data={"fichiers": request.FILES.getlist("fichiers")})
        s.is_valid(raise_exception=True)
        crees = [
            PieceJointe.objects.create(document=doc, fichier=f, nom=f.name, taille=f.size, type_fichier=type_fichier(f.name),
                                       empreinte=sha256_fichier(f), ajoutee_par=request.user)
            for f in s.validated_data["fichiers"]
        ]
        auditer(request, "Ajout de pièce jointe", doc.reference, nombre=len(crees))
        return response.Response(PieceJointeSerializer(crees, many=True).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"])
    def circuit(self, request, pk=None):
        """Lance un circuit choisi par l'utilisateur : visas (toute personne) puis signatures (directeurs, direction générale)."""
        from apps.parapheur.serializers import CircuitSerializer
        from apps.parapheur.services import creer_circuit

        doc = self.get_object()
        if not (droits.peut(request.user, "gec", droits.ECRITURE) and peut_modifier(request.user, doc)):
            raise ErreurMetier("Votre profil ne permet pas de lancer un circuit sur ce document.", statut=status.HTTP_403_FORBIDDEN)
        if doc.statut not in ("a_traiter", "brouillon"):
            raise ErreurMetier("Ce document est déjà engagé dans un circuit ou finalisé.")
        from apps.parapheur.services import etapes_choisies

        s = CircuitLibreSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        if v.get("etapes") is not None:
            etapes = v["etapes"]
        elif v.get("signataires"):
            etapes = [{"utilisateur": i, "action": "signature"} for i in v["signataires"]]
        else:
            raise ErreurMetier("Ajoutez au moins une personne au circuit.")
        circuit = etapes_choisies(etapes)
        with transaction.atomic():
            c = creer_circuit(doc, request.user, circuit, v["urgence"])
        auditer(request, "Envoi en circuit", doc.reference)
        return response.Response(CircuitSerializer(c, context={"request": request}).data, status=status.HTTP_201_CREATED)


class PieceJointeViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = PieceJointe.objects.select_related("document")
    serializer_class = PieceJointeSerializer

    def get_object(self):
        pj = get_object_or_404(self.get_queryset(), pk=self.kwargs["pk"])
        if not peut_voir(self.request.user, pj.document):
            raise ErreurMetier("Accès refusé à cette pièce jointe.", statut=status.HTTP_403_FORBIDDEN)
        return pj

    @decorators.action(detail=True, methods=["get"])
    def telecharger(self, request, pk=None):
        pj = self.get_object()
        auditer(request, "Téléchargement", f"{pj.document.reference} · {pj.nom}")
        return servir_fichier(pj.fichier, pj.nom)
