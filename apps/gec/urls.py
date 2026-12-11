from rest_framework.routers import DefaultRouter

from .views import DocumentViewSet, PieceJointeViewSet, RepertoireViewSet

router = DefaultRouter()
router.register("gec/repertoires", RepertoireViewSet, basename="repertoire")
router.register("gec/documents", DocumentViewSet, basename="document")
router.register("gec/pieces-jointes", PieceJointeViewSet, basename="piece-jointe")
urlpatterns = router.urls
