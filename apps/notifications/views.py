from django.utils import timezone
from rest_framework import decorators, mixins, permissions, response, serializers, viewsets

from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    lue = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = ["id", "type", "type_libelle", "titre", "texte", "lien", "cree_le", "lue_le", "lue"]

    def get_lue(self, n):
        return n.lue_le is not None


class NotificationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    Notifications de l'utilisateur connecté (cloche de l'application).
    ?non_lues=1 : seulement les non lues. Actions : compteur, lue, tout-lire, effacer-lues.
    """

    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = Notification.objects.filter(destinataire=self.request.user)
        if self.request.query_params.get("non_lues") in ("1", "true"):
            qs = qs.filter(lue_le__isnull=True)
        return qs

    @decorators.action(detail=False, methods=["get"])
    def compteur(self, request):
        """Nombre de non lues et identifiant de la plus récente : interrogé régulièrement par l'application."""
        qs = Notification.objects.filter(destinataire=request.user)
        derniere = qs.only("id").first()
        nouvelles = []
        depuis = request.query_params.get("depuis")
        if depuis and depuis.isdigit():
            nouvelles = NotificationSerializer(qs.filter(id__gt=int(depuis), lue_le__isnull=True)[:5], many=True).data
        return response.Response({"non_lues": qs.filter(lue_le__isnull=True).count(), "derniere": derniere.id if derniere else 0,
                                  "nouvelles": nouvelles})

    @decorators.action(detail=True, methods=["post"])
    def lue(self, request, pk=None):
        n = self.get_object()
        if not n.lue_le:
            n.lue_le = timezone.now()
            n.save(update_fields=["lue_le"])
        return response.Response(NotificationSerializer(n).data)

    @decorators.action(detail=False, methods=["post"], url_path="tout-lire")
    def tout_lire(self, request):
        n = Notification.objects.filter(destinataire=request.user, lue_le__isnull=True).update(lue_le=timezone.now())
        return response.Response({"marquees": n})

    @decorators.action(detail=False, methods=["post"], url_path="effacer-lues")
    def effacer_lues(self, request):
        n = Notification.objects.filter(destinataire=request.user, lue_le__isnull=False).delete()[0]
        return response.Response({"effacees": n})
