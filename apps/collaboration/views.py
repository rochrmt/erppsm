from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import decorators, permissions, response, status, viewsets
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.views import APIView

from apps.comptes.models import Utilisateur
from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.fichiers import servir_fichier
from apps.core.utils import auditer
from apps.core.permissions import DroitModule
from apps.notifications import evenements as notif

from .models import Canal, Evenement, Lecture, Message, Reunion, Tache
from .serializers import CanalSerializer, EvenementSerializer, MessageSerializer, ReunionSerializer, TacheSerializer


class TacheViewSet(viewsets.ModelViewSet):
    serializer_class = TacheSerializer
    permission_classes = [DroitModule]
    module = "taches"
    filterset_fields = ["statut", "priorite", "assignee"]
    search_fields = ["titre"]

    def get_queryset(self):
        u = self.request.user
        q = droits.filtre_portee(u, "taches", "assignee__service", "assignee") | Q(creee_par=u)
        return Tache.objects.filter(q).select_related("assignee", "creee_par")

    def _assignable(self, assignee):
        u = self.request.user
        if not droits.dans_portee(u, "taches", assignee.service_id, assignee.pk):
            raise ErreurMetier("Vous ne pouvez pas assigner une tâche à cette personne.", statut=status.HTTP_403_FORBIDDEN)

    def perform_create(self, s):
        self._assignable(s.validated_data["assignee"])
        t = s.save(creee_par=self.request.user)
        notif.tache_assignee(t, self.request.user)

    def perform_update(self, s):
        t, u = s.instance, self.request.user
        if u.pk not in (t.assignee_id, t.creee_par_id) and not droits.peut(u, "taches", droits.VALIDATION):
            raise ErreurMetier("Seuls l'assigné, le créateur ou un responsable peuvent modifier cette tâche.", statut=403)
        nouvel = "assignee" in s.validated_data and s.validated_data["assignee"].pk != t.assignee_id
        if "assignee" in s.validated_data:
            self._assignable(s.validated_data["assignee"])
        t = s.save()
        if nouvel:
            notif.tache_assignee(t, u)

    def perform_destroy(self, t):
        u = self.request.user
        if u.pk != t.creee_par_id and not droits.peut(u, "taches", droits.VALIDATION):
            raise ErreurMetier("Seul le créateur peut supprimer cette tâche.", statut=403)
        t.delete()


class EvenementViewSet(viewsets.ModelViewSet):
    """Agenda : événements où l'on est invité, créés par soi, ou ouverts à tout le personnel.
    Filtrer une période avec ?du=2026-11-23&au=2026-11-28."""

    serializer_class = EvenementSerializer
    permission_classes = [DroitModule]
    module = "agenda"

    def get_queryset(self):
        u = self.request.user
        qs = Evenement.objects.filter(Q(pour_tous=True) | Q(participants=u) | Q(cree_par=u)).distinct().prefetch_related("participants")
        p = self.request.query_params
        if p.get("du"):
            qs = qs.filter(fin__date__gte=p["du"])
        if p.get("au"):
            qs = qs.filter(debut__date__lte=p["au"])
        return qs.select_related("reunion")

    def perform_create(self, s):
        e = s.save(cree_par=self.request.user)
        e.participants.add(self.request.user)
        notif.invitation_agenda(e, self.request.user, list(e.participants.all()))

    @transaction.atomic
    def perform_update(self, s):
        e, u = s.instance, self.request.user
        if e.cree_par_id != u.pk:
            raise ErreurMetier("Seul le créateur peut modifier ce rendez-vous.", statut=403)
        avant = {"debut": e.debut, "fin": e.fin, "lieu": e.lieu, "titre": e.titre}
        anciens = set(e.participants.values_list("pk", flat=True))
        e = s.save()
        e.participants.add(u)  # le créateur reste toujours dans son rendez-vous
        presents = list(e.participants.all())
        # Réunion en visioconférence liée : même objet, même horaire, mêmes participants
        if e.reunion_id:
            r = e.reunion
            r.titre, r.debut = e.titre, e.debut
            r.duree_minutes = max(15, int((e.fin - e.debut).total_seconds() // 60))
            r.save(update_fields=["titre", "debut", "duree_minutes"])
            r.participants.set(presents)
        nouveaux = [p for p in presents if p.pk not in anciens]
        if nouveaux:
            notif.invitation_agenda(e, u, nouveaux)
        changements = [k for k, v in avant.items() if getattr(e, k) != v]
        if changements:
            notif.rendez_vous_modifie(e, u, [p for p in presents if p.pk in anciens], changements)
        retires = Utilisateur.objects.filter(pk__in=anciens - {p.pk for p in presents})
        if retires:
            notif.rendez_vous_annule(e, u, list(retires))

    def perform_destroy(self, e):
        if e.cree_par_id != self.request.user.pk:
            raise ErreurMetier("Seul le créateur peut supprimer ce rendez-vous.", statut=403)
        notif.rendez_vous_annule(e, self.request.user, list(e.participants.all()))
        e.delete()


class ReunionViewSet(viewsets.ModelViewSet):
    """Réunions en visioconférence Jitsi Meet : une salle unique par réunion."""

    serializer_class = ReunionSerializer
    permission_classes = [DroitModule]
    module = "reunions"
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        u = self.request.user
        return Reunion.objects.filter(Q(participants=u) | Q(organisateur=u)).distinct().prefetch_related("participants")

    @transaction.atomic
    def perform_create(self, s):
        agenda = s.validated_data.pop("ajouter_agenda", True)
        r = s.save(organisateur=self.request.user)
        r.participants.add(self.request.user)
        if agenda:
            e = Evenement.objects.create(titre=r.titre, debut=r.debut, fin=r.debut + timedelta(minutes=r.duree_minutes),
                                         lieu="Visioconférence", type="reunion", cree_par=self.request.user, reunion=r)
            e.participants.set(r.participants.all())
        notif.invitation_reunion(r, self.request.user, list(r.participants.all()))

    def perform_destroy(self, r):
        if r.organisateur_id != self.request.user.pk:
            raise ErreurMetier("Seul l'organisateur peut annuler la réunion.", statut=403)
        r.delete()


def _non_lus(user, cle, qs):
    lec = Lecture.objects.filter(utilisateur=user, cle=cle).first()
    qs = qs.exclude(auteur=user)
    return qs.filter(date__gt=lec.lu_jusqua).count() if lec else qs.count()


def _marquer_lu(user, cle):
    Lecture.objects.update_or_create(utilisateur=user, cle=cle, defaults={"lu_jusqua": timezone.now()})


class CanalViewSet(viewsets.ReadOnlyModelViewSet):
    """Canaux de discussion dont l'utilisateur est membre, avec le nombre de messages non lus."""

    serializer_class = CanalSerializer
    permission_classes = [DroitModule]
    module = "messagerie"
    pagination_class = None

    def get_queryset(self):
        u = self.request.user
        q = Q(pour_tous=True) | Q(services=u.service_id)
        if u.role == "dg":
            q |= Q(direction_generale=True)
        return Canal.objects.filter(q).distinct()

    def list(self, request, *args, **kwargs):
        data = []
        for c in self.get_queryset():
            d = CanalSerializer(c).data
            d["non_lus"] = _non_lus(request.user, f"c:{c.pk}", c.messages.all())
            data.append(d)
        return response.Response(data)

    @decorators.action(detail=True, methods=["get", "post"], parser_classes=[MultiPartParser, FormParser, JSONParser])
    def messages(self, request, pk=None):
        c = self.get_object()
        if request.method == "POST":
            s = MessageSerializer(data=request.data)
            s.is_valid(raise_exception=True)
            s.save(auteur=request.user, canal=c)
        _marquer_lu(request.user, f"c:{c.pk}")
        msgs = c.messages.select_related("auteur").order_by("-date")[:200]
        return response.Response(MessageSerializer(reversed(list(msgs)), many=True).data,
                                 status=status.HTTP_201_CREATED if request.method == "POST" else 200)


class MessageDirectViewSet(viewsets.GenericViewSet):
    """Messages directs entre deux agents. /messagerie/directs/ liste les conversations ; /messagerie/directs/<id>/ les messages."""

    permission_classes = [DroitModule]
    module = "messagerie"
    serializer_class = MessageSerializer
    pagination_class = None

    def list(self, request):
        u = request.user
        ids = set(Message.objects.filter(destinataire=u).values_list("auteur_id", flat=True)) | set(
            Message.objects.filter(auteur=u, destinataire__isnull=False).values_list("destinataire_id", flat=True))
        out = []
        for autre in Utilisateur.objects.filter(pk__in=ids):
            out.append({"utilisateur": autre.pk, "nom": autre.nom_complet,
                        "non_lus": _non_lus(u, f"d:{autre.pk}", Message.objects.filter(auteur=autre, destinataire=u))})
        return response.Response(out)

    def _fil(self, u, autre):
        return Message.objects.filter(Q(auteur=u, destinataire=autre) | Q(auteur=autre, destinataire=u)).select_related("auteur")

    def retrieve(self, request, pk=None):
        autre = get_object_or_404(Utilisateur, pk=pk, is_active=True)
        _marquer_lu(request.user, f"d:{autre.pk}")
        return response.Response(MessageSerializer(self._fil(request.user, autre).order_by("date")[:500], many=True).data)

    @decorators.action(detail=True, methods=["post"], parser_classes=[MultiPartParser, FormParser, JSONParser])
    def envoyer(self, request, pk=None):
        autre = get_object_or_404(Utilisateur, pk=pk, is_active=True)
        if autre.pk == request.user.pk:
            raise ErreurMetier("Vous ne pouvez pas vous écrire à vous-même.")
        s = MessageSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        m = s.save(auteur=request.user, destinataire=autre)
        notif.message_direct(m)
        return response.Response(s.data, status=status.HTTP_201_CREATED)


class FichierMessageView(APIView):
    """Téléchargement d'un fichier envoyé dans la messagerie : réservé aux membres du canal ou aux deux correspondants."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        m = get_object_or_404(Message.objects.select_related("canal"), pk=pk)
        u = request.user
        if m.canal_id:
            autorise = CanalViewSet(request=request).get_queryset().filter(pk=m.canal_id).exists()
        else:
            autorise = u.pk in (m.auteur_id, m.destinataire_id)
        if not autorise or not droits.peut(u, "messagerie"):
            raise ErreurMetier("Accès refusé.", statut=status.HTTP_403_FORBIDDEN)
        auditer(request, "Téléchargement (messagerie)", m.nom_fichier)
        return servir_fichier(m.fichier, m.nom_fichier or "fichier")
