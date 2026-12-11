from rest_framework.routers import DefaultRouter

from .views import ArticleViewSet, DemandeViewSet, MouvementViewSet

router = DefaultRouter()
router.register("logistique/articles", ArticleViewSet, basename="article")
router.register("logistique/mouvements", MouvementViewSet, basename="mouvement")
router.register("logistique/demandes", DemandeViewSet, basename="demande")
urlpatterns = router.urls
