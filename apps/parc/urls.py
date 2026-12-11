from rest_framework.routers import DefaultRouter

from .views import BonCarburantViewSet, MissionViewSet, VehiculeViewSet

router = DefaultRouter()
router.register("parc/vehicules", VehiculeViewSet, basename="vehicule")
router.register("parc/missions", MissionViewSet, basename="mission")
router.register("parc/bons-carburant", BonCarburantViewSet, basename="bon-carburant")
urlpatterns = router.urls
