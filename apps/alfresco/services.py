"""
Archivage automatique dans Alfresco : chaque document dont le circuit de signature se termine est déposé,
en PDF signé (visas, signatures, QR code et attestation), dans le site Alfresco de l'ERP :
    Site « erp-msp » › Bibliothèque › <Service> › <Année> › <Référence> - <Titre>.pdf

Le dépôt part aussitôt en arrière-plan ; en cas d'échec (serveur injoignable, coupure), le planificateur
réessaie avec un délai croissant, jusqu'à MAX_TENTATIVES. Le document reste disponible dans l'ERP.
"""
import hashlib
import logging
import re
import threading
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from apps.core import parametres

from .client import Client, ErreurAlfresco
from .models import ArchiveAlfresco

log = logging.getLogger(__name__)
MAX_TENTATIVES = 12
_INTERDITS = re.compile(r'[*"<>\\/?:|\x00-\x1f]+')
_verrou = threading.Lock()
_bibliotheque = {}


def configure():
    return bool(settings.ALFRESCO_URL and settings.ALFRESCO_UTILISATEUR and settings.ALFRESCO_MOT_DE_PASSE)


def actif():
    return configure() and parametres.valeur("ALFRESCO_ARCHIVAGE")


def nom_valide(texte, longueur=180):
    """Nom accepté par Alfresco : sans * " < > \\ / ? : |, sans point ni espace final."""
    t = re.sub(r"\s+", " ", _INTERDITS.sub("-", texte or "")).strip()
    return t[:longueur].rstrip(". ") or "Sans titre"


def chemin_relatif(circuit):
    annee = timezone.localtime(circuit.termine_le or timezone.now()).year
    morceaux = [nom_valide(m, 120) for m in settings.ALFRESCO_DOSSIER.split("/") if m.strip()]
    morceaux += [nom_valide(circuit.document.service.nom, 120), str(annee)]
    return "/".join(morceaux)


def nom_fichier(circuit):
    d = circuit.document
    return nom_valide(f"{d.reference.replace('/', '-')} - {d.titre}") + ".pdf"


def lien(archive):
    """Adresse du document dans Alfresco Workspace (visionneuse ouverte sur le dossier)."""
    base = settings.ALFRESCO_WORKSPACE_URL.rstrip("/")
    if not (base and archive and archive.noeud):
        return ""
    return f"{base}/#/libraries/{archive.dossier}/(viewer:view/{archive.noeud})" if archive.dossier else f"{base}/#/libraries"


def description(circuit):
    etapes = [f"{'Visa' if e.action == 'visa' else 'Signature'} de {e.signataire.nom_complet} le "
              f"{timezone.localtime(e.date):%d/%m/%Y à %H:%M}" for e in circuit.etapes.all() if e.date]
    return (f"Document signé dans l'ERP MSP. Référence {circuit.document.reference}, circuit {circuit.code}. "
            + " ; ".join(etapes) + f". Vérification : {settings.VERIFICATION_BASE_URL}{circuit.code}")[:1000]


def mettre_en_file(circuit, immediat=True):
    """Inscrit le circuit terminé dans la file ; lance le dépôt en arrière-plan si l'archivage est actif.
    Sans configuration Alfresco, rien n'est mis en file (« rattraper » reprend ensuite les documents déjà signés)."""
    if not configure():
        return None
    archive, cree = ArchiveAlfresco.objects.get_or_create(circuit=circuit)
    if immediat and actif():
        lancer_en_fond()
    return archive


def lancer_en_fond():
    threading.Thread(target=_en_fond, daemon=True).start()


def _en_fond():
    try:
        archiver_en_attente()
    except Exception:  # le planificateur reprendra
        log.exception("Archivage Alfresco en arrière-plan")
    finally:
        close_old_connections()


def archiver(archive, client=None):
    """Dépose le PDF signé du circuit. Lève ErreurAlfresco en cas d'échec."""
    from apps.parapheur.pdf import pdf_signe

    circuit = archive.circuit
    client = client or Client()
    cle = (client.url, settings.ALFRESCO_SITE)
    if cle not in _bibliotheque:
        _bibliotheque[cle] = client.bibliotheque(settings.ALFRESCO_SITE, settings.ALFRESCO_SITE_TITRE)
    pdf = pdf_signe(circuit, inclure_original=True)
    nom, chemin = nom_fichier(circuit), chemin_relatif(circuit)
    titre = f"{circuit.document.reference} — {circuit.document.titre}"[:255]
    try:
        dossier = client.dossier(_bibliotheque[cle], chemin)
        entree = client.deposer(dossier, nom, pdf, {"cm:title": titre, "cm:description": description(circuit)})
    except ErreurAlfresco as e:
        if e.statut == 404:  # bibliothèque supprimée ou recréée : on la recherche au prochain essai
            _bibliotheque.pop(cle, None)
        raise
    try:
        client.etiqueter(entree["id"], ["erp-msp", "signé"])
    except ErreurAlfresco:
        pass  # les étiquettes sont un confort, pas une condition
    archive.statut, archive.erreur = "archive", ""
    archive.noeud, archive.dossier = entree["id"], entree.get("parentId") or dossier
    archive.nom = entree.get("name", nom)
    brut = entree.get("path", {}).get("name", "")
    reste = brut.split("/documentLibrary", 1)[1] if "/documentLibrary" in brut else chemin
    archive.chemin = " › ".join([settings.ALFRESCO_SITE_TITRE] + [m for m in reste.split("/") if m] + [archive.nom])[:500]
    archive.empreinte = hashlib.sha256(pdf).hexdigest()
    archive.archive_le = timezone.now()
    archive.tentatives += 1
    archive.save()
    from apps.core.models import JournalAudit

    JournalAudit.objects.create(action="Archivage Alfresco", objet=circuit.document.reference[:255],
                                details={"chemin": archive.chemin, "noeud": archive.noeud, "code": circuit.code})
    return archive


def archiver_en_attente(limite=50):
    """Dépose les documents en attente dont l'heure de nouvel essai est passée ; renvoie (déposés, échecs)."""
    if not actif() or not _verrou.acquire(blocking=False):
        return 0, 0
    try:
        ok = ko = 0
        client = Client()
        file = ArchiveAlfresco.objects.filter(statut="en_attente", prochain_essai__lte=timezone.now()).select_related(
            "circuit__document__service").order_by("cree_le")[:limite]
        for archive in file:
            try:
                archiver(archive, client)
                ok += 1
            except Exception as e:
                ko += 1
                archive.tentatives += 1
                archive.erreur = str(e)[:2000]
                archive.prochain_essai = timezone.now() + timedelta(minutes=min(5 * 2 ** (archive.tentatives - 1), 360))
                if archive.tentatives >= MAX_TENTATIVES:
                    archive.statut = "echec"
                archive.save(update_fields=["tentatives", "erreur", "prochain_essai", "statut"])
                if isinstance(e, ErreurAlfresco) and e.statut is None:
                    break  # serveur injoignable : inutile d'insister pour les suivants
        return ok, ko
    finally:
        _verrou.release()


def relancer():
    """Remet en file les dépôts en échec ou en attente, pour un essai immédiat."""
    n = ArchiveAlfresco.objects.exclude(statut="archive").update(statut="en_attente", tentatives=0, prochain_essai=timezone.now())
    _bibliotheque.clear()
    return n


def rattraper():
    """Met en file les documents signés avant la mise en service de l'archivage."""
    from apps.parapheur.models import Circuit

    deja = ArchiveAlfresco.objects.values_list("circuit_id", flat=True)
    n = 0
    for c in Circuit.objects.filter(termine_le__isnull=False).exclude(pk__in=deja).prefetch_related("etapes"):
        if c.etat == "signe":
            ArchiveAlfresco.objects.create(circuit=c)
            n += 1
    return n


# ---------- Connexion unique (SSO) : comptes Alfresco des utilisateurs de l'ERP ----------

def _identifiant_alfresco(utilisateur):
    """Identifiant Alfresco du compte : l'identifiant ERP (déjà unique), nettoyé des espaces."""
    return re.sub(r"\s+", "", utilisateur.username)[:150]


def _prenom_nom(utilisateur):
    morceaux = utilisateur.nom_complet.strip().split()
    if len(morceaux) < 2:
        return utilisateur.nom_complet or utilisateur.username, " "
    return " ".join(morceaux[:-1]), morceaux[-1]


def provisionner(utilisateur, client=None):
    """Crée le compte Alfresco de l'utilisateur s'il manque, répare son mot de passe et l'ajoute
    au site de classement en lecture. Renvoie le CompteAlfresco. Lève ErreurAlfresco si le serveur
    ne répond pas ou refuse."""
    import secrets

    from .models import CompteAlfresco

    client = client or Client()
    compte, cree = CompteAlfresco.objects.get_or_create(
        utilisateur=utilisateur,
        defaults={"identifiant": _identifiant_alfresco(utilisateur), "mot_de_passe": secrets.token_urlsafe(24)})
    if cree:
        prenom, nom = _prenom_nom(utilisateur)
        try:
            client.personne(compte.identifiant)
        except ErreurAlfresco as e:
            if e.statut != 404:
                raise
            client.creer_personne(compte.identifiant, prenom, nom, utilisateur.email, compte.mot_de_passe)
    if not compte.membre_site:
        try:
            deja = client.est_membre(settings.ALFRESCO_SITE, compte.identifiant)
        except ErreurAlfresco as e:
            if e.statut == 404:  # site pas encore créé : le premier archivage le créera
                deja = True
            else:
                raise
        if not deja:
            client.ajouter_membre(settings.ALFRESCO_SITE, compte.identifiant, "SiteConsumer")
        compte.membre_site = True
    compte.synchronise_le = timezone.now()
    compte.save(update_fields=["membre_site", "synchronise_le"])
    return compte


def ticket_sso(utilisateur):
    """Renvoie (ticket, compte) pour connecter l'utilisateur au workspace sans ressaisir d'identifiants.
    Le compte Alfresco est provisionné à la première utilisation ; un mot de passe refusé (compte
    recréé ou modifié dans Alfresco) est réparé automatiquement."""
    from .models import CompteAlfresco

    client = Client()
    compte = CompteAlfresco.objects.filter(utilisateur=utilisateur).first()
    if compte:
        try:
            return client.ticket(compte.identifiant, compte.mot_de_passe), compte
        except ErreurAlfresco as e:
            if e.statut not in (401, 403):
                raise
            # Mot de passe rejeté : compte recréé ou modifié dans Alfresco, on le répare ci-dessous.
    compte = provisionner(utilisateur, client)
    try:
        return client.ticket(compte.identifiant, compte.mot_de_passe), compte
    except ErreurAlfresco as e:
        if e.statut not in (401, 403):
            raise
        client.definir_mot_de_passe(compte.identifiant, compte.mot_de_passe)
        return client.ticket(compte.identifiant, compte.mot_de_passe), compte


def etat():
    """Résumé pour l'écran Technique."""
    q = ArchiveAlfresco.objects
    dernier = q.filter(statut="archive").order_by("-archive_le").first()
    erreur = q.exclude(statut="archive").exclude(erreur="").order_by("-prochain_essai").first()
    return {
        "configure": configure(),
        "actif": actif(),
        "adresse": settings.ALFRESCO_URL,
        "workspace": settings.ALFRESCO_WORKSPACE_URL,
        "utilisateur": settings.ALFRESCO_UTILISATEUR,
        "site": settings.ALFRESCO_SITE,
        "classement": " › ".join([m for m in settings.ALFRESCO_DOSSIER.split("/") if m.strip()] + ["Service", "Année"]),
        "archives": q.filter(statut="archive").count(),
        "en_attente": q.filter(statut="en_attente").count(),
        "en_echec": q.filter(statut="echec").count(),
        "dernier_archivage": dernier.archive_le if dernier else None,
        "derniere_erreur": erreur.erreur[:300] if erreur else "",
    }
