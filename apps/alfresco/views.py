"""
Connexion unique vers la GED Alfresco : l'utilisateur connecté à l'ERP reçoit ici un ticket
de session Alfresco (et le mot de passe jetable de son compte Alfresco, pour la session Share),
sans avoir à ressaisir d'identifiants.
"""
import logging

from django.conf import settings
from rest_framework import response, views

from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.utils import auditer

from .client import Client, ErreurAlfresco
from .services import configure, ticket_sso

log = logging.getLogger(__name__)


class SsoView(views.APIView):
    """POST /api/alfresco/sso/ — provisionne le compte Alfresco de l'utilisateur et ouvre sa session."""

    def post(self, request):
        if not configure():
            raise ErreurMetier("La GED Alfresco n'est pas configurée sur ce serveur.", statut=503)
        if not droits.peut(request.user, "gec", droits.LECTURE):
            raise ErreurMetier("Votre profil n'a pas accès à la GED.", statut=403)
        try:
            ticket, compte = ticket_sso(request.user)
        except ErreurAlfresco as e:
            log.warning("SSO Alfresco impossible pour %s : %s", request.user.username, e)
            raise ErreurMetier(f"La GED ne répond pas : {e}", statut=502)
        # Compatibilité de l'identifiant : la connexion Share utilise le même compte.
        return response.Response({
            "identifiant": compte.identifiant,
            "mot_de_passe": compte.mot_de_passe,
            "ticket": ticket,
            "workspace": settings.ALFRESCO_WORKSPACE_URL,
        })


class SsoDebugView(views.APIView):
    """POST /api/alfresco/sso-test/ — diagnostic réservé au super utilisateur (écran Technique)."""

    def post(self, request):
        if not droits.peut(request.user, "technique", droits.VALIDATION):
            raise ErreurMetier("Réservé au super utilisateur.", statut=403)
        if not configure():
            raise ErreurMetier("Alfresco n'est pas configuré.")
        try:
            client = Client()
            version = client.version()
            ticket, compte = ticket_sso(request.user)
        except ErreurAlfresco as e:
            raise ErreurMetier(str(e))
        auditer(request, "Test SSO Alfresco", compte.identifiant)
        return response.Response({"detail": f"SSO opérationnel : {version}, compte « {compte.identifiant} » provisionné, "
                                            "ticket et session de test ouverts."})
