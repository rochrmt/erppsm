"""
Notifications par e-mail des utilisateurs.

Les messages sont d'abord enregistrés dans une file (MailEnAttente), dans la même transaction que l'action qui
les déclenche : si l'action échoue, rien n'est envoyé. Après validation, ils partent aussitôt (en arrière-plan) ;
ceux qui échouent (réseau coupé, serveur SMTP indisponible) sont renvoyés par le planificateur.
"""
import logging
import threading
from datetime import timedelta
from html import escape

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import close_old_connections, transaction
from django.utils import timezone

from apps.core import parametres

from .models import MailEnAttente, Notification

log = logging.getLogger(__name__)
MAX_TENTATIVES = 5


def lien(chemin=""):
    return settings.URL_APPLICATION.rstrip("/") + "/" + chemin.lstrip("/")


def _html(titre, lignes, bouton=None, url=None):
    corps = "".join(f'<p style="margin:0 0 10px">{escape(l)}</p>' for l in lignes if l)
    btn = (f'<p style="margin:18px 0"><a href="{escape(url)}" style="background:#0d6b4f;color:#ffffff;padding:10px 18px;'
           f'border-radius:6px;text-decoration:none;font-weight:bold;display:inline-block">{escape(bouton)}</a></p>') if url else ""
    return f"""<!doctype html><html lang="fr"><body style="margin:0;background:#f2f4f3;font-family:Arial,Helvetica,sans-serif;color:#16211c">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f2f4f3;padding:24px 0"><tr><td align="center">
<table role="presentation" width="560" cellpadding="0" cellspacing="0" style="max-width:560px;width:100%;background:#ffffff;border-radius:10px;overflow:hidden">
<tr><td style="padding:18px 24px;border-bottom:3px solid #0d6b4f"><div style="font-size:12px;color:#73847c">République centrafricaine</div>
<div style="font-size:15px;font-weight:bold">Ministère de la Santé et de la Population · ERP MSP</div></td></tr>
<tr><td style="padding:22px 24px;font-size:14.5px;line-height:1.5"><h1 style="font-size:18px;margin:0 0 14px">{escape(titre)}</h1>{corps}{btn}</td></tr>
<tr><td style="padding:14px 24px;background:#f7f8f8;font-size:11.5px;color:#73847c">Message automatique de l'ERP MSP, merci de ne pas y répondre.
Vous pouvez désactiver ces e-mails dans votre profil (menu « Mon profil »).</td></tr></table></td></tr></table></body></html>"""


def _resume(lignes):
    """Texte court de la notification dans l'application : les premières lignes utiles, sans la formule d'appel."""
    utiles = [l for l in lignes if l and not l.startswith("Bonjour")]
    t = " ".join(utiles[:2])
    return t if len(t) <= 300 else t[:297] + "…"


def notifier(destinataires, type, sujet, lignes, chemin="", bouton="Ouvrir dans l'ERP", exclure=None, cle="", delai_doublon=None,
             immediat=True, app=True, email=True):
    """
    Pour chaque destinataire actif : une notification dans l'application (cloche), et un e-mail en file d'attente
    s'il a une adresse et n'a pas désactivé les e-mails. Renvoie la liste des e-mails créés.
    cle + delai_doublon : rien n'est créé si une alerte de même clé a déjà été adressée à cette personne dans ce délai.
    """
    exclus = {u.pk for u in (exclure or []) if u}
    depuis = timezone.now() - delai_doublon if cle and delai_doublon else None
    if app and parametres.valeur("NOTIFICATIONS_APP"):
        vus = set()
        for u in destinataires:
            if not u or u.pk in exclus or u.pk in vus or not u.is_active:
                continue
            vus.add(u.pk)
            if depuis and Notification.objects.filter(destinataire=u, cle=cle, cree_le__gte=depuis).exists():
                continue
            Notification.objects.create(destinataire=u, type=type, titre=sujet[:200], texte=_resume(lignes)[:500],
                                        lien=(chemin or "")[:120], cle=cle[:80])
    if not (email and parametres.valeur("NOTIFICATIONS_EMAIL")):
        return []
    url = lien(chemin) if chemin is not None else None
    texte = "\n\n".join([l for l in lignes if l] + ([f"{bouton} : {url}"] if url else []) +
                        ["—\nMessage automatique de l'ERP MSP (Ministère de la Santé et de la Population). "
                         "Désactivez ces e-mails dans votre profil."])
    html = _html(sujet, lignes, bouton, url)
    vus, n, crees = set(), 0, []
    for u in destinataires:
        if not u or u.pk in exclus or u.pk in vus or not u.is_active or not u.email or not u.notifications_email:
            continue
        vus.add(u.pk)
        if cle and delai_doublon and MailEnAttente.objects.filter(
                destinataire=u, cle=cle, cree_le__gte=timezone.now() - delai_doublon).exists():
            continue
        crees.append(MailEnAttente.objects.create(destinataire=u, adresse=u.email, type=type, cle=cle[:80],
                                                  sujet=f"[ERP MSP] {sujet}"[:200], texte=texte, html=html))
        n += 1
    if n and immediat and settings.EMAIL_ENVOI_IMMEDIAT:
        transaction.on_commit(lambda: threading.Thread(target=_envoyer_en_fond, daemon=True).start())
    return crees


def _envoyer_en_fond():
    try:
        envoyer_en_attente()
    except Exception:  # le planificateur reprendra
        log.exception("Envoi des e-mails en arrière-plan")
    finally:
        close_old_connections()


_verrou = threading.Lock()


def envoyer_en_attente(limite=200):
    """Envoie les e-mails en attente ; renvoie (envoyés, échecs)."""
    if not _verrou.acquire(blocking=False):
        return 0, 0
    try:
        ok = ko = 0
        file = list(MailEnAttente.objects.filter(envoye_le__isnull=True, tentatives__lt=MAX_TENTATIVES).order_by("cree_le")[:limite])
        if not file:
            return 0, 0
        try:
            connexion = get_connection(fail_silently=False)
            connexion.open()
        except Exception as e:
            MailEnAttente.objects.filter(pk__in=[m.pk for m in file]).update(erreur=f"Connexion SMTP : {e}"[:2000])
            for m in file:
                MailEnAttente.objects.filter(pk=m.pk).update(tentatives=m.tentatives + 1)
            return 0, len(file)
        try:
            for m in file:
                # Un autre processus a pu l'envoyer entre-temps
                if MailEnAttente.objects.filter(pk=m.pk, envoye_le__isnull=False).exists():
                    continue
                msg = EmailMultiAlternatives(m.sujet, m.texte, settings.DEFAULT_FROM_EMAIL, [m.adresse], connection=connexion)
                if m.html:
                    msg.attach_alternative(m.html, "text/html")
                try:
                    msg.send()
                    MailEnAttente.objects.filter(pk=m.pk).update(envoye_le=timezone.now(), tentatives=m.tentatives + 1, erreur="")
                    ok += 1
                except Exception as e:
                    MailEnAttente.objects.filter(pk=m.pk).update(tentatives=m.tentatives + 1, erreur=str(e)[:2000])
                    ko += 1
        finally:
            try:
                connexion.close()
            except Exception:
                pass
        return ok, ko
    finally:
        _verrou.release()


def purger(jours=90):
    """Supprime les e-mails envoyés depuis plus de `jours` jours."""
    return MailEnAttente.objects.filter(envoye_le__lt=timezone.now() - timedelta(days=jours)).delete()[0]


def envoyer_essai(u):
    """Envoie tout de suite un e-mail d'essai à l'utilisateur ; renvoie le message, ou lève ErreurMetier avec la cause."""
    import time

    from apps.core.exceptions import ErreurMetier

    if not u.email:
        raise ErreurMetier("Votre compte n'a pas d'adresse e-mail.")
    if not u.notifications_email:
        raise ErreurMetier("Les notifications par e-mail sont désactivées dans votre profil.")
    if not parametres.valeur("NOTIFICATIONS_EMAIL"):
        raise ErreurMetier("Les notifications par e-mail sont désactivées dans les paramètres techniques.")
    m = notifier([u], "test", "E-mail d'essai", ["Si vous lisez ce message, l'envoi des notifications de l'ERP MSP fonctionne."],
                 immediat=False, app=False)[0]
    fin = time.monotonic() + settings.EMAIL_TIMEOUT + 5
    while True:
        envoyer_en_attente()  # sans effet si un envoi est déjà en cours dans un autre fil
        m.refresh_from_db()
        if m.envoye_le or m.tentatives or time.monotonic() > fin:
            break
        time.sleep(0.5)
    if not m.envoye_le:
        raise ErreurMetier(f"Échec de l'envoi : {m.erreur or 'serveur d’envoi injoignable, vérifiez la configuration SMTP'}")
    return f"E-mail d'essai envoyé à {u.email}."
