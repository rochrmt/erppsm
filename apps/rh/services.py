import hashlib
import io
from collections import Counter
from datetime import date, timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core import parametres
from apps.comptes.models import Utilisateur
from apps.core.exceptions import ErreurMetier
from apps.core.utils import reference
from apps.gec.models import Document, Repertoire
from apps.parapheur.services import creer_circuit

from .models import Agent, Conge, Contrat, MouvementCarriere


def circuit_conge(demandeur_user):
    """Circuit des congés : visa du DRH, visa du Directeur de cabinet, signature du Ministre."""
    drh = Utilisateur.objects.filter(service__code="DRH", role="directeur", is_active=True).order_by("id").first()
    dc, mi = Utilisateur.objects.par_fonction("DIRCAB"), Utilisateur.objects.par_fonction("MINISTRE")
    if not (drh and dc and mi):
        raise ErreurMetier("Circuit des congés incomplet : DRH, Directeur de cabinet ou Ministre sans compte actif.")
    etapes = [(drh, "visa"), (dc, "visa"), (mi, "signature")]
    return [(u, a) for u, a in etapes if not demandeur_user or u.pk != demandeur_user.pk]


@transaction.atomic
def creer_conge(agent, type_conge, du, au, motif, cree_par):
    if au < du:
        raise ErreurMetier("La date de fin précède la date de début.")
    if agent.utilisateur and agent.utilisateur.fonction == "MINISTRE":
        raise ErreurMetier("Le congé du Ministre ne passe pas par ce circuit.")
    if Conge.objects.filter(agent=agent, du__lte=au, au__gte=du, circuit__termine_le__isnull=True,
                            circuit__etapes__statut="en_attente").exists():
        raise ErreurMetier("Une demande en cours chevauche déjà ces dates.")
    if type_conge == "annuel":
        sol = solde_conges(agent, du.year)
        jours = (au - du).days + 1
        if jours > sol["restant"]:
            raise ErreurMetier(f"Solde de congé annuel insuffisant : {sol['restant']} jour(s) disponible(s) en {du.year}, "
                               f"{jours} demandé(s).")
    rep = Repertoire.objects.filter(service__code="DRH").order_by("id").first()
    if not rep:
        raise ErreurMetier("Le répertoire DRH de la GEC n'existe pas.")
    c = Conge(agent=agent, type=type_conge, du=du, au=au, motif=motif, cree_par=cree_par)
    libelle = dict(Conge.TYPES)[type_conge]
    doc = Document.objects.create(
        reference=reference("CGE"), titre=f"Demande de congé — {agent.nom}", repertoire=rep, service=rep.service,
        auteur=agent.utilisateur or cree_par, nature="conge", type_fichier="PDF", confidentialite="interne",
        note=f"{libelle} du {du:%d/%m/%Y} au {au:%d/%m/%Y} ({c.jours} jours).{(' ' + motif) if motif else ''}",
    )
    c.circuit = creer_circuit(doc, agent.utilisateur or cree_par, circuit_conge(agent.utilisateur), service=agent.service)
    c.save()
    return c


def mettre_a_jour_statuts(aujourdhui=None):
    """À lancer chaque jour : passe les agents en congé ou les remet en activité selon les congés approuvés."""
    from .models import Agent

    j = aujourdhui or timezone.localdate()
    approuves = Conge.objects.filter(circuit__termine_le__isnull=False).exclude(circuit__etapes__statut="rejete")
    en_conge = set(approuves.filter(du__lte=j, au__gte=j).values_list("agent_id", flat=True))
    n1 = Agent.objects.filter(pk__in=en_conge, statut="actif").update(statut="en_conge")
    n2 = Agent.objects.filter(statut="en_conge").exclude(pk__in=en_conge).update(statut="actif")
    return n1, n2



# ---------- Solde de congé annuel ----------

def _jours_dans_annee(du, au, annee):
    d, f = max(du, date(annee, 1, 1)), min(au, date(annee, 12, 31))
    return max(0, (f - d).days + 1)


def solde_conges(agent, annee=None):
    """Droit annuel (au prorata l'année d'entrée), jours pris (congés approuvés), jours demandés en cours, reste."""
    annee = annee or timezone.localdate().year
    droit = parametres.valeur("RH_JOURS_CONGE_ANNUEL")
    if agent.date_entree and agent.date_entree.year == annee:
        droit = round(droit * (12 - agent.date_entree.month + 1) / 12)
    elif agent.date_entree and agent.date_entree.year > annee:
        droit = 0
    pris = en_cours = 0
    for c in agent.conges.filter(type="annuel", du__lte=date(annee, 12, 31), au__gte=date(annee, 1, 1)).select_related("circuit"):
        j = _jours_dans_annee(c.du, c.au, annee)
        st = c.statut
        if st == "approuve":
            pris += j
        elif st == "en_attente":
            en_cours += j
    return {"annee": annee, "droit": droit, "pris": pris, "en_cours": en_cours, "restant": max(0, droit - pris - en_cours)}


# ---------- Carrière ----------

@transaction.atomic
def appliquer_mouvement(m):
    """Répercute un mouvement de carrière sur la fiche de l'agent (s'il a déjà pris effet)."""
    a = m.agent
    if m.date_effet > timezone.localdate():
        return a
    champs = []
    if m.nouveau_service_id and m.nouveau_service_id != a.service_id:
        a.service_id = m.nouveau_service_id
        champs.append("service")
    for src, dst in (("nouveau_poste", "poste"), ("nouveau_grade", "grade"), ("nouvel_echelon", "echelon")):
        v = getattr(m, src)
        if v and v != getattr(a, dst):
            setattr(a, dst, v)
            champs.append(dst)
    if m.type in MouvementCarriere.DEPARTS:
        a.statut, a.date_sortie, a.motif_sortie = "sorti", m.date_effet, m.get_type_display()
        champs += ["statut", "date_sortie", "motif_sortie"]
        c = a.contrat_en_cours
        if c:
            c.resilie_le, c.motif_resiliation = m.date_effet, m.get_type_display()
            c.save(update_fields=["resilie_le", "motif_resiliation", "modifie_le"])
        if a.utilisateur_id and a.utilisateur.is_active:
            a.utilisateur.is_active = False
            a.utilisateur.save(update_fields=["is_active"])
    elif m.type in ("reintegration", "recrutement") and a.statut == "sorti":
        a.statut, a.date_sortie, a.motif_sortie = "actif", None, ""
        champs += ["statut", "date_sortie", "motif_sortie"]
    elif m.type in ("detachement", "disponibilite"):
        a.statut = "mission" if m.type == "detachement" else "sorti"
        champs.append("statut")
    if champs:
        a.save(update_fields=champs + ["modifie_le"])
    return a


# ---------- Attestation de travail (signée par le DRH dans le parapheur) ----------

def _pdf_attestation(agent, ref, drh):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from apps.parapheur.pdf import entete, paragraphe

    L, H = A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Attestation de travail — {agent.nom}")
    from apps.parapheur.pdf import ENCRE

    y = entete(c, L, H)
    c.setFillColor(ENCRE)
    c.setFont("Helvetica", 9)
    c.drawString(50, y, f"N° {ref}")
    y -= 50
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(L / 2, y, "ATTESTATION DE TRAVAIL")
    y -= 40
    civ = {"F": "Madame", "M": "Monsieur"}.get(agent.sexe, "M./Mme")
    contrat = agent.contrat_en_cours
    depuis = f" depuis le {agent.date_entree:%d/%m/%Y}" if agent.date_entree else ""
    texte = (f"Je soussigné, {drh.nom_complet}, {drh.poste or 'Directeur des Ressources Humaines'} du Ministère de la Santé et "
             f"de la Population, atteste que {civ} {agent.nom}, matricule {agent.matricule}"
             f"{', ' + agent.grade if agent.grade else ''}, est en service au Ministère de la Santé et de la Population"
             f"{depuis}, en qualité de {agent.poste or 'agent'} ({agent.service.nom})"
             f"{', sous ' + ('statut de ' if contrat.type == 'titulaire' else 'contrat de type ') + contrat.get_type_display().lower() if contrat else ''}.")
    y = paragraphe(c, texte, 60, y, L - 120, taille=11.5, interligne=18)
    y -= 12
    y = paragraphe(c, "En foi de quoi, la présente attestation lui est délivrée pour servir et valoir ce que de droit.",
                   60, y, L - 120, taille=11.5, interligne=18)
    y -= 30
    c.setFont("Helvetica", 11)
    c.drawString(330, y, f"Fait à Bangui, le {timezone.localdate():%d/%m/%Y}")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(330, y - 22, drh.poste or "Le Directeur des Ressources Humaines")
    c.save()
    return buf.getvalue()


@transaction.atomic
def demander_attestation(agent, demandeur):
    drh = Utilisateur.objects.filter(service__code="DRH", role="directeur", is_active=True).order_by("id").first()
    if not drh:
        raise ErreurMetier("Aucun Directeur des Ressources Humaines actif pour signer l'attestation.")
    if agent.statut == "sorti":
        raise ErreurMetier("Cet agent est sorti des effectifs : délivrez un certificat de travail.")
    rep = Repertoire.objects.filter(service__code="DRH").order_by("id").first()
    ref = reference("ATT")
    contenu = _pdf_attestation(agent, ref, drh)
    f = ContentFile(contenu, name=ref.replace("/", "-") + ".pdf")
    doc = Document.objects.create(
        reference=ref, titre=f"Attestation de travail — {agent.nom}", repertoire=rep, service=rep.service,
        auteur=agent.utilisateur or demandeur, nature="attestation", fichier=f, nom_fichier=f.name, type_fichier="PDF",
        taille=len(contenu), empreinte=hashlib.sha256(contenu).hexdigest(), confidentialite="interne",
        note=f"Demandée par {demandeur.nom_complet} le {timezone.localdate():%d/%m/%Y}.")
    return creer_circuit(doc, demandeur, [(drh, "signature")], service=agent.service)


# ---------- Tableau de bord RH ----------

def tableau_de_bord(agents):
    """Indicateurs sur un ensemble d'agents (déjà limité à la portée de l'utilisateur)."""
    j = timezone.localdate()
    actifs = [a for a in agents if a.statut != "sorti"]
    contrats = {c.agent_id: c for c in Contrat.objects.filter(agent__in=actifs, resilie_le__isnull=True).filter(
        Q(date_fin__isnull=True) | Q(date_fin__gte=j)).order_by("date_debut")}
    tranches = Counter()
    for a in actifs:
        if a.age is None:
            tranches["Non renseigné"] += 1
        else:
            t = min(max(a.age // 10 * 10, 20), 60)
            tranches["60 ans et +" if t >= 60 else ("Moins de 30 ans" if t < 30 else f"{t}–{t + 9} ans")] += 1
    ordre = ["Moins de 30 ans", "30–39 ans", "40–49 ans", "50–59 ans", "60 ans et +", "Non renseigné"]
    echeances = Contrat.objects.filter(agent__in=actifs, resilie_le__isnull=True, date_fin__gte=j,
                                       date_fin__lte=j + timedelta(days=90), renouvellements__isnull=True).select_related("agent").order_by("date_fin")
    retraites = sorted([a for a in actifs if a.date_retraite and a.date_retraite <= j + timedelta(days=730)], key=lambda a: a.date_retraite)
    from .models import Formation

    return {
        "effectif": len(actifs), "sortis": len(agents) - len(actifs),
        "par_statut": dict(Counter(a.get_statut_display() for a in actifs)),
        "par_service": dict(Counter(a.service.nom for a in actifs).most_common()),
        "par_sexe": {"Femmes": sum(a.sexe == "F" for a in actifs), "Hommes": sum(a.sexe == "M" for a in actifs),
                     "Non renseigné": sum(a.sexe not in ("F", "M") for a in actifs)},
        "par_contrat": dict(Counter(contrats[a.pk].get_type_display() if a.pk in contrats else "Sans contrat enregistré" for a in actifs)),
        "pyramide": [{"tranche": t, "effectif": tranches[t]} for t in ordre if tranches[t]],
        "contrats_a_echeance": [{"agent": c.agent.nom, "agent_id": c.agent_id, "type": c.get_type_display(), "date_fin": c.date_fin,
                                 "jours": (c.date_fin - j).days} for c in echeances],
        "departs_retraite": [{"agent": a.nom, "agent_id": a.pk, "date": a.date_retraite, "service": a.service.nom} for a in retraites],
        "formations_annee": Formation.objects.filter(agent__in=actifs, du__year=j.year).count(),
    }


# ---------- Alertes quotidiennes à la DRH ----------

def alertes_rh():
    from apps.notifications.services import notifier

    j = timezone.localdate()
    equipe = list(Utilisateur.objects.filter(service__code="DRH", role__in=("directeur", "gestionnaire"), is_active=True))
    if not equipe:
        return 0
    n = 0
    for c in Contrat.objects.filter(resilie_le__isnull=True, date_fin__gte=j,
                                    date_fin__lte=j + timedelta(days=parametres.valeur("RH_ALERTE_CONTRAT_JOURS"))).select_related("agent"):
        if c.renouvellements.exists():
            continue
        n += len(notifier(equipe, "rh", f"Contrat à échéance : {c.agent.nom}", [
            f"Le contrat de {c.agent.nom} ({c.get_type_display().lower()}, matricule {c.agent.matricule}) arrive à échéance "
            f"le {c.date_fin:%d/%m/%Y}, dans {(c.date_fin - j).days} jours.",
            "Renouvelez-le ou préparez la fin de contrat depuis la fiche de l'agent."],
            chemin="#rh", bouton="Ouvrir les RH", cle=f"contrat:{c.pk}", delai_doublon=timedelta(days=30)))
    for a in Agent.objects.exclude(statut="sorti").exclude(date_naissance__isnull=True):
        d = a.date_retraite
        if d and j <= d <= j + timedelta(days=183):
            n += len(notifier(equipe, "rh", f"Départ à la retraite : {a.nom}", [
                f"{a.nom} (matricule {a.matricule}, {a.service.nom}) atteint l'âge de la retraite ({parametres.valeur('RH_AGE_RETRAITE')} ans) "
                f"le {d:%d/%m/%Y}.", "Préparez la relève et le dossier de pension."],
                chemin="#rh", bouton="Ouvrir les RH", cle=f"retraite:{a.pk}", delai_doublon=timedelta(days=365)))
    return n
