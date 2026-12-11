from django.contrib import admin
from django.http import JsonResponse
from django.conf import settings
from django.http import FileResponse, Http404
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from apps.comptes.views import ConnexionView


def sante(_request):
    """Point de contrôle pour l'équilibreur / Docker."""
    from django.db import connection

    with connection.cursor() as c:
        c.execute("SELECT 1")
    return JsonResponse({"statut": "ok"})


def application_web(_request, *args, **kwargs):
    """Sert frontend/index.html (option SERVIR_FRONTEND ; en production Nginx s'en charge)."""
    f = settings.FRONTEND_DIR / "index.html"
    if not f.exists():
        raise Http404()
    return FileResponse(open(f, "rb"), content_type="text/html; charset=utf-8")


admin.site.site_header = "ERP MSP — Administration"
admin.site.site_title = "ERP MSP"

urlpatterns = [
    path("sante/", sante),
    path("admin/", admin.site.urls),
    path("api/auth/connexion/", ConnexionView.as_view(), name="connexion"),
    path("api/auth/rafraichir/", TokenRefreshView.as_view(), name="rafraichir"),
    path("api/auth/deconnexion/", TokenBlacklistView.as_view(), name="deconnexion"),
    path("api/", include("apps.comptes.urls")),
    path("api/", include("apps.core.urls")),
    path("api/", include("apps.alfresco.urls")),
    path("api/", include("apps.gec.urls")),
    path("api/", include("apps.parapheur.urls")),
    path("api/", include("apps.rh.urls")),
    path("api/", include("apps.logistique.urls")),
    path("api/", include("apps.parc.urls")),
    path("api/", include("apps.collaboration.urls")),
    path("api/", include("apps.notifications.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]

if settings.SERVIR_FRONTEND:
    urlpatterns += [re_path(r"^(?:verifier/.*)?$", application_web)]
