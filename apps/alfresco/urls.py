from django.urls import path

from .views import SsoDebugView, SsoView

urlpatterns = [
    path("alfresco/sso/", SsoView.as_view(), name="alfresco-sso"),
    path("alfresco/sso-test/", SsoDebugView.as_view(), name="alfresco-sso-test"),
]
