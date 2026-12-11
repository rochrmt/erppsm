from rest_framework.routers import DefaultRouter

from .views import AgentViewSet, CongeViewSet, ContratViewSet, FormationViewSet, MouvementViewSet, PieceDossierViewSet

router = DefaultRouter()
router.register("rh/agents", AgentViewSet, basename="agent")
router.register("rh/conges", CongeViewSet, basename="conge")
router.register("rh/contrats", ContratViewSet, basename="contrat")
router.register("rh/pieces", PieceDossierViewSet, basename="piece")
router.register("rh/mouvements", MouvementViewSet, basename="mouvement")
router.register("rh/formations", FormationViewSet, basename="formation")
urlpatterns = router.urls
