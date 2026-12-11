from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AttestationPubliqueView, CircuitViewSet, DossierViewSet, ImageEtapeViewSet, VerificationPubliqueView

router = DefaultRouter()
router.register("parapheur/circuits", CircuitViewSet, basename="circuit")
router.register("parapheur/etapes", ImageEtapeViewSet, basename="etape")
router.register("dossiers", DossierViewSet, basename="dossier")
urlpatterns = router.urls + [
    path("public/verification/<str:code>/", VerificationPubliqueView.as_view(), name="verification"),
    path("public/verification/<str:code>/attestation/", AttestationPubliqueView.as_view(), name="attestation-publique"),
]
