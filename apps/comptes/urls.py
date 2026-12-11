from rest_framework.routers import DefaultRouter

from .views import AnnuaireViewSet, MoiViewSet, UtilisateurAdminViewSet

router = DefaultRouter()
router.register("moi", MoiViewSet, basename="moi")
router.register("annuaire", AnnuaireViewSet, basename="annuaire")
router.register("admin/utilisateurs", UtilisateurAdminViewSet, basename="admin-utilisateurs")
urlpatterns = router.urls
