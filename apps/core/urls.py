from django.urls import path
from rest_framework.routers import DefaultRouter

from .statistiques import StatistiquesUtilisateursView

from .technique import TechniqueViewSet
from .views import JournalAuditViewSet, ServiceViewSet

router = DefaultRouter()
router.register("services", ServiceViewSet, basename="service")
router.register("audit", JournalAuditViewSet, basename="audit")
router.register("technique", TechniqueViewSet, basename="technique")
urlpatterns = router.urls + [
    path("statistiques/utilisateurs/", StatistiquesUtilisateursView.as_view(), name="statistiques-utilisateurs"),
]
