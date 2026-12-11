from rest_framework.routers import DefaultRouter

from django.urls import path

from .views import CanalViewSet, EvenementViewSet, FichierMessageView, MessageDirectViewSet, ReunionViewSet, TacheViewSet

router = DefaultRouter()
router.register("taches", TacheViewSet, basename="tache")
router.register("agenda/evenements", EvenementViewSet, basename="evenement")
router.register("reunions", ReunionViewSet, basename="reunion")
router.register("messagerie/canaux", CanalViewSet, basename="canal")
router.register("messagerie/directs", MessageDirectViewSet, basename="direct")
urlpatterns = [path("messagerie/fichiers/<int:pk>/", FichierMessageView.as_view(), name="fichier-message")] + router.urls
