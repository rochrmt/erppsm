"""Règles métier du parapheur : création de circuit, visa, signature, rejet."""
import base64
import binascii
import re

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.comptes.models import Utilisateur
from apps.core.exceptions import ErreurMetier
from apps.core.utils import code_verification, ip_client

from .models import Circuit, Etape
from apps.notifications import evenements as notif

from .signals import circuit_rejete, circuit_termine


def creer_circuit(document, initiateur, etapes, urgence="normal", service=None):
    """etapes : liste de (utilisateur, 'visa' | 'signature'), dans l'ordre."""
    vues, propres = set(), []
    for u, action in etapes:
        if u and u.pk not in vues:
            vues.add(u.pk)
            propres.append((u, action))
    if not propres:
        raise ErreurMetier("Le circuit ne contient aucun signataire.")
    code = code_verification()
    while Circuit.objects.filter(code=code).exists():
        code = code_verification()
    c = Circuit.objects.create(document=document, initiateur=initiateur, service=service or initiateur.service,
                               urgence=urgence, code=code, empreinte=document.empreinte)
    Etape.objects.bulk_create([
        Etape(circuit=c, ordre=i + 1, signataire=u, action=a, statut="en_attente" if i == 0 else "a_venir")
        for i, (u, a) in enumerate(propres)
    ])
    document.statut = "en_circuit"
    document.save(update_fields=["statut", "modifie_le"])
    premiere = c.etapes.get(ordre=1).pk
    transaction.on_commit(lambda: notif.etape_a_traiter(Etape.objects.select_related("circuit__document", "signataire").get(pk=premiere)))
    return c


MAX_ETAPES = 8
ROLES_SIGNATAIRES = ("dg", "directeur")


def etapes_choisies(donnees):
    """
    Circuit composé par le déposant : [{"utilisateur": id, "action": "visa" | "signature"}, ...] dans l'ordre.
    Toute personne active peut viser ; seuls les directeurs et la direction générale signent ; le circuit
    se termine par une signature ; une personne n'apparaît qu'une fois. Renvoie [(utilisateur, action)].
    """
    if not isinstance(donnees, list) or not donnees:
        raise ErreurMetier("Ajoutez au moins une personne au circuit.")
    if len(donnees) > MAX_ETAPES:
        raise ErreurMetier(f"Un circuit compte au plus {MAX_ETAPES} étapes.")
    try:
        lignes = [(int(e["utilisateur"]), e.get("action", "signature")) for e in donnees]
    except (TypeError, ValueError, KeyError):
        raise ErreurMetier("Circuit mal formé : chaque étape indique une personne et une action.") from None
    ids = [i for i, _ in lignes]
    if len(set(ids)) != len(ids):
        raise ErreurMetier("Une même personne apparaît deux fois dans le circuit.")
    if any(a not in ("visa", "signature") for _, a in lignes):
        raise ErreurMetier("Action inconnue : choisissez « Visa » ou « Signature ».")
    if lignes[-1][1] != "signature":
        raise ErreurMetier("Le circuit doit se terminer par une signature.")
    personnes = {u.pk: u for u in Utilisateur.objects.filter(pk__in=ids, is_active=True).exclude(role__in=["admin", "super"])}
    for i, action in lignes:
        u = personnes.get(i)
        if u is None:
            raise ErreurMetier("Une personne du circuit n'existe pas ou n'a plus de compte actif.")
        if action == "signature" and u.role not in ROLES_SIGNATAIRES:
            raise ErreurMetier(f"{u.nom_complet} peut viser mais pas signer : seuls les directeurs et la direction "
                               "générale signent.")
    return [(personnes[i], a) for i, a in lignes]


def circuit_dossier(demandeur, nature):
    """Circuit automatique d'un dossier soumis au Ministère (même logique que le prototype)."""
    f = Utilisateur.objects.par_fonction
    etapes = []
    if demandeur.role not in ("directeur", "dg") and demandeur.service_id:
        d = Utilisateur.objects.directeur_de(demandeur.service)
        if d and d.pk != demandeur.pk:
            etapes.append((d, "visa"))
    if nature == "sig-min":
        etapes += [(f("SG"), "visa"), (f("DIRCAB"), "visa"), (f("MINISTRE"), "signature")]
    elif nature == "val-sg":
        etapes += [(f("SG"), "signature")]
    elif nature == "sig-dc":
        etapes += [(f("SG"), "visa"), (f("DIRCAB"), "signature")]
    else:
        raise ErreurMetier("Nature de dossier inconnue.")
    if any(u is None for u, _ in etapes):
        raise ErreurMetier("Circuit incomplet : une fonction (Ministre, Directeur de cabinet ou SG) n'est attribuée à aucun compte actif.")
    return [(u, a) for u, a in etapes if u.pk != demandeur.pk]


_DATA_URL = re.compile(r"^data:image/(png|jpeg);base64,(.+)$", re.S)


def _image_depuis_requete(image=None, image_base64=None):
    from apps.comptes.serializers import nettoyer_signature

    if image:
        return nettoyer_signature(image)
    if image_base64:
        m = _DATA_URL.match(image_base64.strip())
        if not m:
            raise ErreurMetier("Image de signature invalide.")
        try:
            brut = base64.b64decode(m.group(2), validate=True)
        except binascii.Error:
            raise ErreurMetier("Image de signature invalide.")
        f = ContentFile(brut, name="trace.png")
        return nettoyer_signature(f)
    return None


def _etape_courante_de(circuit, user):
    etape = circuit.etapes.select_for_update().filter(statut="en_attente").order_by("ordre").first()
    if not etape or etape.signataire_id != user.pk:
        raise ErreurMetier("Ce document n'attend pas votre visa ou votre signature.", code="pas_votre_tour", statut=403)
    return etape


@transaction.atomic
def valider_etape(circuit, user, code, request=None, mode=None, image=None, image_base64=None, observation="", placement=None):
    """Visa ou signature de l'étape en cours, après contrôle du code personnel de signature."""
    circuit = Circuit.objects.select_for_update().get(pk=circuit.pk)
    etape = _etape_courante_de(circuit, user)
    if not user.verifier_code_signature(code):
        raise ErreurMetier(
            "Code de signature incorrect." if user.code_signature else
            "Définissez d'abord votre code de signature dans votre profil.", code="code_signature", statut=403)
    etape.observation = (observation or "")[:2000]
    if etape.action == "signature":
        if mode == "enregistree":
            if not user.signature_image:
                raise ErreurMetier("Aucune signature enregistrée dans votre profil.")
            with user.signature_image.open("rb") as f:
                etape.image_signature.save(f"{circuit.code}-{etape.ordre}.png", ContentFile(f.read()), save=False)
        else:
            img = _image_depuis_requete(image, image_base64)
            if img is None:
                raise ErreurMetier("Tracez votre signature, joignez une image ou utilisez votre signature enregistrée.")
            etape.image_signature.save(f"{circuit.code}-{etape.ordre}.png", img, save=False)
            mode = mode if mode in ("tracee", "importee") else ("importee" if image else "tracee")
        etape.mode = mode
    else:
        etape.mode = "visa"
    if placement and placement.get("page"):
        etape.page_signature = placement["page"]
        etape.pos_x = min(max(float(placement.get("x", 0.6)), 0.0), 0.95)
        etape.pos_y = min(max(float(placement.get("y", 0.7)), 0.0), 0.95)
        etape.largeur = min(max(float(placement.get("largeur") or (0.2 if etape.action == "visa" else 0.28)), 0.05), 0.6)
    etape.statut, etape.date, etape.adresse_ip = "signe", timezone.now(), ip_client(request)
    etape.save()
    suivante = circuit.etapes.filter(ordre__gt=etape.ordre).order_by("ordre").first()
    if suivante:
        suivante.statut = "en_attente"
        suivante.save(update_fields=["statut"])
        transaction.on_commit(lambda: notif.etape_a_traiter(Etape.objects.select_related("circuit__document", "signataire").get(pk=suivante.pk)))
    else:
        circuit.termine_le = timezone.now()
        circuit.save(update_fields=["termine_le", "modifie_le"])
        doc = circuit.document
        doc.statut = {"val-sg": "valide", "conge": "approuve"}.get(doc.nature, "signe")
        doc.save(update_fields=["statut", "modifie_le"])
        transaction.on_commit(lambda: circuit_termine.send(sender=Circuit, circuit=circuit))
        transaction.on_commit(lambda: notif.circuit_termine(Circuit.objects.get(pk=circuit.pk)))
    return etape


@transaction.atomic
def rejeter_etape(circuit, user, motif, request=None):
    if not (motif or "").strip():
        raise ErreurMetier("Indiquez le motif du rejet.")
    circuit = Circuit.objects.select_for_update().get(pk=circuit.pk)
    etape = _etape_courante_de(circuit, user)
    etape.statut, etape.date, etape.motif_rejet, etape.adresse_ip = "rejete", timezone.now(), motif.strip()[:2000], ip_client(request)
    etape.save()
    circuit.etapes.filter(statut="a_venir").update(statut="annule")
    doc = circuit.document
    doc.statut = "rejete" if doc.nature == "conge" else "brouillon"
    doc.save(update_fields=["statut", "modifie_le"])
    transaction.on_commit(lambda: circuit_rejete.send(sender=Circuit, circuit=circuit, etape=etape))
    transaction.on_commit(lambda: notif.circuit_rejete(Circuit.objects.get(pk=circuit.pk), Etape.objects.select_related("signataire").get(pk=etape.pk)))
    return etape
