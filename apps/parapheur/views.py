import hashlib
import re

from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import decorators, mixins, response, status, viewsets
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.views import APIView

from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.fichiers import servir_fichier
from apps.core.permissions import DroitModule
from apps.core.utils import auditer, reference, sha256_fichier, type_fichier
from apps.gec.models import Document, PieceJointe, Repertoire

from .models import Circuit, Etape
from .pdf import emplacement_libre, pdf_apercu, pdf_signe
from .serializers import (CircuitSerializer, DepotParapheurSerializer, DossierCreationSerializer, EtapeSerializer,
                          RejetSerializer, ValidationSerializer)
from .services import circuit_dossier, creer_circuit, etapes_choisies, rejeter_etape, valider_etape


def circuits_visibles(user):
    q = Q(initiateur=user) | Q(etapes__signataire=user) | droits.filtre_portee(user, "parapheur", "service", "initiateur")
    q |= Q(document__nature__gt="") & droits.filtre_portee(user, "dossiers", "service", "initiateur")
    return Circuit.objects.filter(q).distinct()


def _qs_detail(qs):
    return qs.select_related("document__service", "document__auteur", "initiateur", "service", "archive_alfresco").prefetch_related(
        "document__pieces_jointes", Prefetch("etapes", queryset=Etape.objects.select_related("signataire").order_by("ordre"))
    )


def _nom_pdf(c):
    return c.document.reference.replace("/", "-") + ("_signe.pdf" if c.etat == "signe" else "_circuit-en-cours.pdf")


class CircuitViewSet(viewsets.ReadOnlyModelViewSet):
    """Parapheur : suivi des circuits, documents à viser ou signer, visa, signature, rejet, PDF signé."""

    serializer_class = CircuitSerializer
    permission_classes = [DroitModule]
    module = "parapheur"
    niveaux_actions = {**{a: droits.AUCUN for a in ["list", "retrieve", "a_traiter", "valider", "rejeter", "pdf", "apercu"]},
                       "deposer": droits.ECRITURE}
    search_fields = ["code", "document__titre", "document__reference"]
    filterset_fields = ["urgence", "service"]

    def get_queryset(self):
        return _qs_detail(circuits_visibles(self.request.user)).order_by("-cree_le")

    @decorators.action(detail=False, methods=["post"], parser_classes=[MultiPartParser, FormParser])
    def deposer(self, request):
        """
        Dépôt d'un document dans le parapheur avec le circuit choisi par le déposant : les personnes qui visent
        et qui signent, dans l'ordre (champ « etapes », en JSON). Le document est rangé dans la GEC de son service.
        """
        import json

        brut = request.data.get("etapes")
        try:
            etapes = json.loads(brut) if isinstance(brut, str) else brut
        except ValueError:
            raise ErreurMetier("Circuit mal formé.") from None
        s = DepotParapheurSerializer(data={**request.data.dict(), "etapes": etapes, "document": request.FILES.get("document"),
                                           "pieces_jointes": request.FILES.getlist("pieces_jointes")})
        s.is_valid(raise_exception=True)
        d, u = s.validated_data, request.user
        circuit = etapes_choisies(d["etapes"])
        rep = Repertoire.objects.filter(service=u.service).order_by("id").first()
        if not rep:
            raise ErreurMetier("Aucun répertoire de la GEC n'est rattaché à votre service. Contactez l'administrateur.")
        f = d["document"]
        with transaction.atomic():
            doc = Document.objects.create(
                reference=reference("PAR"), titre=d["objet"], repertoire=rep, service=u.service, auteur=u, fichier=f,
                nom_fichier=f.name, type_fichier=type_fichier(f.name), taille=f.size, empreinte=sha256_fichier(f),
                note=d.get("note", ""), confidentialite=d["confidentialite"],
            )
            for pj in d.get("pieces_jointes", []):
                PieceJointe.objects.create(document=doc, fichier=pj, nom=pj.name, taille=pj.size,
                                           type_fichier=type_fichier(pj.name), empreinte=sha256_fichier(pj), ajoutee_par=u)
            c = creer_circuit(doc, u, circuit, d["urgence"])
        auditer(request, "Dépôt au parapheur", doc.reference, code=c.code,
                circuit=[f"{a} : {p.nom_complet}" for p, a in circuit])
        return response.Response(self.get_serializer(_qs_detail(Circuit.objects.filter(pk=c.pk)).get()).data,
                                 status=status.HTTP_201_CREATED)

    @decorators.action(detail=False, methods=["get"], url_path="a-traiter")
    def a_traiter(self, request):
        qs = _qs_detail(Circuit.objects.filter(etapes__signataire=request.user, etapes__statut="en_attente").distinct())
        return response.Response(self.get_serializer(qs.order_by("-urgence", "cree_le"), many=True).data)

    @decorators.action(detail=True, methods=["post"], parser_classes=[MultiPartParser, FormParser])
    def valider(self, request, pk=None):
        c = self.get_object()
        s = ValidationSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        e = valider_etape(c, request.user, d["code"], request, d.get("mode"), d.get("image"), d.get("image_base64"),
                          d.get("observation", ""),
                          {k: d.get(k) for k in ("page", "x", "y", "largeur")} if d.get("page") else None)
        auditer(request, "Visa" if e.action == "visa" else "Signature", c.document.reference, code=c.code)
        return response.Response(self.get_serializer(self.get_queryset().get(pk=c.pk)).data)

    @decorators.action(detail=True, methods=["post"])
    def rejeter(self, request, pk=None):
        c = self.get_object()
        s = RejetSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        rejeter_etape(c, request.user, s.validated_data["motif"], request)
        auditer(request, "Rejet", c.document.reference, code=c.code)
        return response.Response(self.get_serializer(self.get_queryset().get(pk=c.pk)).data)

    @decorators.action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        c = self.get_object()
        auditer(request, "Téléchargement PDF signé", c.document.reference)
        rep = HttpResponse(pdf_signe(c, inclure_original=True), content_type="application/pdf")
        rep["Content-Disposition"] = f'attachment; filename="{_nom_pdf(c)}"'
        return rep

    @decorators.action(detail=True, methods=["get"])
    def apercu(self, request, pk=None):
        """Document à signer (PDF déposé ou page de garde) avec les visas et signatures déjà apposés : sert à choisir l'emplacement du sien."""
        c = self.get_object()
        contenu, nb, ratio = pdf_apercu(c)
        etape = c.etapes.filter(signataire=request.user, statut="en_attente").first()
        rep = HttpResponse(contenu, content_type="application/pdf")
        if etape:
            page, x, y = emplacement_libre(c, etape.action, nb, ratio)
            rep["X-Emplacement"] = f"{page};{x:.4f};{y:.4f}"
        rep["Content-Disposition"] = 'inline; filename="apercu.pdf"'
        rep["Cache-Control"] = "no-store"
        return rep


class ImageEtapeViewSet(viewsets.GenericViewSet):
    queryset = Etape.objects.all()
    serializer_class = EtapeSerializer

    @decorators.action(detail=True, methods=["get"])
    def image(self, request, pk=None):
        e = get_object_or_404(Etape, pk=pk)
        if not circuits_visibles(request.user).filter(pk=e.circuit_id).exists():
            raise ErreurMetier("Accès refusé.", statut=status.HTTP_403_FORBIDDEN)
        return servir_fichier(e.image_signature, f"signature-{e.pk}.png", "image/png")


class DossierViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """
    « Mes dossiers » : tout utilisateur soumet un dossier (document principal + pièces jointes)
    pour validation ou signature du Ministère. Le circuit est construit automatiquement.
    """

    permission_classes = [DroitModule]
    module = "dossiers"
    parser_classes = [MultiPartParser, FormParser]
    serializer_class = CircuitSerializer
    filterset_fields = ["document__nature", "document__statut"]

    def get_queryset(self):
        u = self.request.user
        q = Q(document__nature__in=["sig-min", "val-sg", "sig-dc"]) & (
            Q(initiateur=u) | droits.filtre_portee(u, "dossiers", "service", "initiateur"))
        if self.request.query_params.get("mes") == "1":
            q &= Q(initiateur=u)
        return _qs_detail(Circuit.objects.filter(q)).order_by("-cree_le")

    def create(self, request, *args, **kwargs):
        s = DossierCreationSerializer(data={**request.data.dict(), "document": request.FILES.get("document"),
                                            "pieces_jointes": request.FILES.getlist("pieces_jointes")})
        s.is_valid(raise_exception=True)
        d, u = s.validated_data, request.user
        etapes = circuit_dossier(u, d["nature"])
        if not etapes:
            raise ErreurMetier("Ce circuit vous désigne vous-même : choisissez une autre nature.")
        rep = Repertoire.objects.filter(service=u.service).order_by("id").first()
        if not rep:
            raise ErreurMetier("Aucun répertoire de la GEC n'est rattaché à votre service. Contactez l'administrateur.")
        f = d["document"]
        with transaction.atomic():
            doc = Document.objects.create(
                reference=reference("DOS"), titre=d["objet"], repertoire=rep, service=u.service, auteur=u, fichier=f,
                nom_fichier=f.name, type_fichier=type_fichier(f.name), taille=f.size, empreinte=sha256_fichier(f),
                nature=d["nature"], note=d.get("note", ""), confidentialite="interne",
            )
            for pj in d.get("pieces_jointes", []):
                PieceJointe.objects.create(document=doc, fichier=pj, nom=pj.name, taille=pj.size,
                                           type_fichier=type_fichier(pj.name), empreinte=sha256_fichier(pj), ajoutee_par=u)
            c = creer_circuit(doc, u, etapes, d["urgence"])
        auditer(request, "Dépôt de dossier", doc.reference, code=c.code)
        return response.Response(self.get_serializer(self.get_queryset().get(pk=c.pk)).data, status=status.HTTP_201_CREATED)


CODE_RE = re.compile(r"MSP-[A-Z0-9]{4}-[A-Z0-9]{4}")


class VerificationPubliqueView(APIView):
    """
    Vérification publique d'un document signé (sans connexion), à partir du code imprimé
    sous le QR code ou de l'adresse encodée dans le QR code.
    POST avec un fichier : contrôle d'intégrité par comparaison de l'empreinte SHA-256.
    """

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "verification"
    parser_classes = [MultiPartParser, FormParser]

    def _circuit(self, code):
        m = CODE_RE.search((code or "").upper())
        if not m:
            return None
        return Circuit.objects.select_related("document__service", "service").prefetch_related(
            Prefetch("etapes", queryset=Etape.objects.select_related("signataire").order_by("ordre"))).filter(code=m.group(0)).first()

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, code):
        c = self._circuit(code)
        auditer(request, "Vérification publique", code[:40], trouve=bool(c))
        if not c:
            return response.Response({"authentique": False, "detail": "Aucun document signé dans l'ERP MSP ne porte ce code."},
                                     status=status.HTTP_404_NOT_FOUND)
        return response.Response({
            "authentique": True, "code": c.code, "etat": c.etat,
            "document": {"titre": c.document.titre, "reference": c.document.reference, "service": c.service.nom},
            "empreinte": c.empreinte,
            "etapes": [{"nom": e.signataire.nom_complet, "poste": e.signataire.poste, "action": e.get_action_display(),
                        "statut": e.get_statut_display(), "date": e.date} for e in c.etapes.all()],
        })

    @extend_schema(request={'multipart/form-data': OpenApiTypes.OBJECT}, responses=OpenApiTypes.OBJECT)
    def post(self, request, code):
        c = self._circuit(code)
        f = request.FILES.get("fichier")
        if not c or not f:
            raise ErreurMetier("Code inconnu ou fichier manquant.")
        recu = sha256_fichier(f)
        # Le fichier reçu peut être l'original déposé ou la version signée remise par l'ERP (générée de façon reproductible)
        identique = (bool(c.empreinte) and recu == c.empreinte) or recu == hashlib.sha256(pdf_signe(c)).hexdigest()
        auditer(request, "Contrôle d'intégrité", c.code, identique=identique)
        return response.Response({"identique": identique, "empreinte_attendue": c.empreinte})


class AttestationPubliqueView(VerificationPubliqueView):
    """Attestation PDF publique (sans le contenu du document)."""

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    def get(self, request, code):
        c = self._circuit(code)
        if not c:
            raise ErreurMetier("Code inconnu.", statut=404)
        rep = HttpResponse(pdf_signe(c, inclure_original=False), content_type="application/pdf")
        rep["Content-Disposition"] = f'attachment; filename="attestation-{c.code}.pdf"'
        return rep
