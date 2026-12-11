"""
Écran technique du super utilisateur : état du système, paramètres modifiables et actions de maintenance.
Toutes les actions sont inscrites au journal d'audit.
"""
import io
import os
import threading
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.db import connection, transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import decorators, response, viewsets

from . import droits, parametres
from .exceptions import ErreurMetier
from .models import Parametre
from .permissions import DroitModule
from .utils import auditer


def _taille_dossier(chemin):
    total, n = 0, 0
    for racine, _, fichiers in os.walk(chemin):
        for f in fichiers:
            try:
                total += os.path.getsize(os.path.join(racine, f))
                n += 1
            except OSError:
                pass
    return total, n


def _etat():
    from apps.comptes.models import Utilisateur
    from apps.notifications.models import MailEnAttente

    maintenant = timezone.now()
    base = {"moteur": connection.vendor, "nom": connection.settings_dict.get("NAME", "")}
    if connection.vendor == "postgresql":
        with connection.cursor() as c:
            c.execute("SELECT pg_database_size(current_database()), version()")
            taille, version = c.fetchone()
        base.update(taille_octets=taille, version=version.split(",")[0])
    medias, n_fichiers = _taille_dossier(settings.MEDIA_ROOT)
    mails = MailEnAttente.objects
    dernier = mails.filter(envoye_le__isnull=False).order_by("-envoye_le").first()
    echec = mails.filter(envoye_le__isnull=True, tentatives__gt=0).order_by("-cree_le").first()
    return {
        "application": {
            "version": settings.SPECTACULAR_SETTINGS.get("VERSION", ""),
            "mode_debug": settings.DEBUG,
            "fuseau": settings.TIME_ZONE,
            "adresse": settings.URL_APPLICATION,
            "verification_qr": settings.VERIFICATION_BASE_URL,
            "jitsi": settings.JITSI_BASE_URL,
            "heure_serveur": maintenant,
        },
        "base_de_donnees": base,
        "stockage": {"fichiers": n_fichiers, "taille_octets": medias},
        "comptes": {
            "actifs": Utilisateur.objects.filter(is_active=True).count(),
            "desactives": Utilisateur.objects.filter(is_active=False).count(),
            "connectes_7j": Utilisateur.objects.filter(last_login__gte=maintenant - timedelta(days=7)).count(),
            "par_role": {droits.ROLES[r]: Utilisateur.objects.filter(role=r, is_active=True).count() for r in droits.ROLES},
        },
        "emails": {
            "serveur": settings.EMAIL_HOST or "(aucun : les e-mails ne partent pas)",
            "port": settings.EMAIL_PORT,
            "chiffrement": "SSL" if settings.EMAIL_USE_SSL else ("STARTTLS" if settings.EMAIL_USE_TLS else "aucun"),
            "expediteur": settings.DEFAULT_FROM_EMAIL,
            "envoi_immediat": settings.EMAIL_ENVOI_IMMEDIAT,
            "en_attente": mails.filter(envoye_le__isnull=True, tentatives=0).count(),
            "en_echec": mails.filter(envoye_le__isnull=True, tentatives__gt=0).count(),
            "envoyes_7j": mails.filter(envoye_le__gte=maintenant - timedelta(days=7)).count(),
            "dernier_envoi": dernier.envoye_le if dernier else None,
            "derniere_erreur": (echec.erreur[:300] if echec else ""),
        },
        "parametres": parametres.tous(),
        "alfresco": _etat_alfresco(),
    }


def _etat_alfresco():
    from apps.alfresco.services import etat

    return etat()


class TechniqueViewSet(viewsets.ViewSet):
    """Paramètres techniques et maintenance : réservé au super utilisateur."""

    permission_classes = [DroitModule]
    module = "technique"
    niveaux_actions = {a: droits.VALIDATION for a in ["list", "parametres", "tester_email", "relancer_emails", "alertes", "sauvegarde",
                                                       "alfresco_tester", "alfresco_relancer", "alfresco_rattraper"]}

    def list(self, request):
        return response.Response(_etat())

    @decorators.action(detail=False, methods=["patch"])
    def parametres(self, request):
        """{"NOTIFICATIONS_EMAIL": false, "RH_AGE_RETRAITE": 62, "RH_JOURS_CONGE_ANNUEL": null} — null rétablit la valeur du fichier .env."""
        if not isinstance(request.data, dict) or not request.data:
            raise ErreurMetier("Indiquez les paramètres à modifier.")
        changes = []
        for cle, v in request.data.items():
            if cle not in parametres.PARAMETRES:
                raise ErreurMetier(f"Paramètre inconnu : {cle}.")
            if v is None:
                if Parametre.objects.filter(cle=cle).delete()[0]:
                    changes.append(f"{cle} : valeur du fichier .env rétablie")
                continue
            try:
                v = parametres.convertir(cle, v)
            except ValueError as e:
                raise ErreurMetier(str(e))
            Parametre.objects.update_or_create(cle=cle, defaults={"valeur": str(v), "modifie_par": request.user})
            changes.append(f"{cle} = {v}")
        parametres.invalider()
        if changes:
            auditer(request, "Paramètres techniques modifiés", ", ".join(changes)[:250], modifications=changes)
        return response.Response(_etat())

    @decorators.action(detail=False, methods=["post"], url_path="tester-email")
    def tester_email(self, request):
        from apps.notifications.services import envoyer_essai

        detail = envoyer_essai(request.user)
        auditer(request, "E-mail d'essai", request.user.email)
        return response.Response({"detail": detail})

    @decorators.action(detail=False, methods=["post"], url_path="relancer-emails")
    def relancer_emails(self, request):
        """Remet en file les e-mails en échec et relance l'envoi en arrière-plan."""
        from apps.notifications.models import MailEnAttente
        from apps.notifications.services import _envoyer_en_fond

        n = MailEnAttente.objects.filter(envoye_le__isnull=True, tentatives__gt=0).update(tentatives=0, erreur="")
        transaction.on_commit(lambda: threading.Thread(target=_envoyer_en_fond, daemon=True).start())
        auditer(request, "E-mails en échec relancés", f"{n} e-mail(s)")
        return response.Response({"detail": f"{n} e-mail(s) remis en file d'envoi.", "relances": n})

    @decorators.action(detail=False, methods=["post"])
    def alertes(self, request):
        """Lance tout de suite les alertes quotidiennes (RH, stocks, parc), sans attendre le planificateur."""
        from apps.notifications.alertes import alertes_quotidiennes

        r = alertes_quotidiennes()
        auditer(request, "Alertes quotidiennes lancées", str(r)[:250])
        return response.Response({"detail": "Alertes lancées.", "resultat": r})

    @decorators.action(detail=False, methods=["post"], url_path="alfresco-tester")
    def alfresco_tester(self, request):
        """Vérifie l'adresse, le compte de service et le site Alfresco (créé s'il n'existe pas)."""
        from apps.alfresco import services
        from apps.alfresco.client import Client, ErreurAlfresco

        if not services.configure():
            raise ErreurMetier("Alfresco n'est pas configuré : renseignez ALFRESCO_URL, ALFRESCO_UTILISATEUR et "
                               "ALFRESCO_MOT_DE_PASSE dans le fichier .env.")
        client = Client()
        try:
            version = client.version()
            client.bibliotheque(settings.ALFRESCO_SITE, settings.ALFRESCO_SITE_TITRE)
        except ErreurAlfresco as e:
            auditer(request, "Test Alfresco", "échec")
            raise ErreurMetier(str(e))
        auditer(request, "Test Alfresco", version)
        return response.Response({"detail": f"Connexion réussie : {version}, site « {settings.ALFRESCO_SITE} » prêt.",
                                  "version": version})

    @decorators.action(detail=False, methods=["post"], url_path="alfresco-relancer")
    def alfresco_relancer(self, request):
        """Remet en file les dépôts en attente ou en échec et les lance aussitôt."""
        from apps.alfresco import services

        n = services.relancer()
        if services.actif():
            transaction.on_commit(services.lancer_en_fond)
        auditer(request, "Dépôts Alfresco relancés", f"{n} document(s)")
        return response.Response({"detail": f"{n} document(s) remis en file de dépôt.", "relances": n})

    @decorators.action(detail=False, methods=["post"], url_path="alfresco-rattraper")
    def alfresco_rattraper(self, request):
        """Met en file les documents signés avant la mise en service de l'archivage."""
        from apps.alfresco import services

        if not services.configure():
            raise ErreurMetier("Alfresco n'est pas configuré.")
        n = services.rattraper()
        if n and services.actif():
            transaction.on_commit(services.lancer_en_fond)
        auditer(request, "Rattrapage Alfresco", f"{n} document(s)")
        return response.Response({"detail": f"{n} document(s) signé(s) mis en file de dépôt.", "en_file": n})

    @decorators.action(detail=False, methods=["get"])
    def sauvegarde(self, request):
        """Export des données de la base en JSON (sans les fichiers déposés, à sauvegarder à part)."""
        buf = io.StringIO()
        call_command("dumpdata", exclude=["contenttypes", "auth.permission", "admin.logentry", "sessions",
                                          "token_blacklist"], natural_foreign=True, stdout=buf)
        nom = f"sauvegarde-erp-msp-{timezone.localtime():%Y%m%d-%H%M}.json"
        auditer(request, "Sauvegarde exportée", nom)
        rep = HttpResponse(buf.getvalue(), content_type="application/json")
        rep["Content-Disposition"] = f'attachment; filename="{nom}"'
        return rep
