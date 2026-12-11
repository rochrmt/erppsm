"""
Statistiques d'utilisation, par compte, sur une période : visas et signatures donnés, rejets, documents déposés,
dossiers soumis, documents en attente, délai moyen de traitement, connexions. Le Ministre, le Directeur de cabinet
et le Secrétaire général sont résumés à part. Portée : selon le droit « statistiques » (tous, son service ou soi).
"""
import csv
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import response
from rest_framework.views import APIView

from apps.comptes.models import Utilisateur
from apps.core import droits
from apps.core.exceptions import ErreurMetier
from apps.core.models import JournalAudit
from apps.core.permissions import DroitModule

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
FONCTIONS = {"MINISTRE": "Ministre", "DIRCAB": "Directeur de cabinet", "SG": "Secrétaire général"}
NATURES_DOSSIER = ["sig-min", "val-sg", "sig-dc"]


def _date(texte, defaut):
    if not texte:
        return defaut
    try:
        return date.fromisoformat(texte)
    except ValueError:
        raise ErreurMetier(f"Date invalide : {texte} (format attendu AAAA-MM-JJ).") from None


def _bornes(du, au):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.combine(du, time.min), tz), timezone.make_aware(datetime.combine(au + timedelta(days=1), time.min), tz)


def calculer(utilisateur, du, au, service=None):
    if au < du:
        raise ErreurMetier("La date de fin précède la date de début.")
    if (au - du).days > 3660:
        raise ErreurMetier("Période trop longue : dix ans au plus.")
    debut, fin = _bornes(du, au)
    from apps.gec.models import Document
    from apps.parapheur.models import Etape

    portee = droits.droit(utilisateur, "statistiques")[1]
    comptes = Utilisateur.objects.select_related("service")
    if portee == "service":
        comptes = comptes.filter(service_id=utilisateur.service_id)
    elif portee == "soi":
        comptes = comptes.filter(pk=utilisateur.pk)
    if service:
        comptes = comptes.filter(service_id=service)
    comptes = {u.pk: u for u in comptes}

    etapes = (Etape.objects.filter(signataire_id__in=comptes, date__gte=debut, date__lt=fin, statut__in=["signe", "rejete"])
              .select_related("circuit"))
    lignes = {pk: defaultdict(int) for pk in comptes}
    delais = defaultdict(list)
    jour = (au - du).days <= 62
    serie = defaultdict(lambda: {"signatures": 0, "visas": 0})
    # Délai de traitement : de l'arrivée de l'étape (étape précédente faite, ou lancement du circuit) à l'action
    circuits = {e.circuit_id for e in etapes}
    precedentes = defaultdict(dict)
    for e in Etape.objects.filter(circuit_id__in=circuits).only("circuit_id", "ordre", "date"):
        precedentes[e.circuit_id][e.ordre] = e.date
    for e in etapes:
        l = lignes[e.signataire_id]
        if e.statut == "rejete":
            l["rejets"] += 1
        else:
            cle = "signatures" if e.action == "signature" else "visas"
            l[cle] += 1
            local = timezone.localtime(e.date)
            serie[local.strftime("%Y-%m-%d" if jour else "%Y-%m")][cle] += 1
        arrivee = precedentes[e.circuit_id].get(e.ordre - 1) or e.circuit.cree_le
        if arrivee and e.date >= arrivee:
            delais[e.signataire_id].append((e.date - arrivee).total_seconds() / 3600)

    for r in Document.objects.filter(auteur_id__in=comptes, cree_le__gte=debut, cree_le__lt=fin).values("auteur_id").annotate(
            n=Count("id"), dos=Count("id", filter=Q(nature__in=NATURES_DOSSIER))):
        lignes[r["auteur_id"]]["deposes"] = r["n"]
        lignes[r["auteur_id"]]["dossiers"] = r["dos"]
    for r in JournalAudit.objects.filter(utilisateur_id__in=comptes, action="Connexion", date__gte=debut, date__lt=fin).values(
            "utilisateur_id").annotate(n=Count("id")):
        lignes[r["utilisateur_id"]]["connexions"] = r["n"]
    for r in Etape.objects.filter(signataire_id__in=comptes, statut="en_attente").values("signataire_id").annotate(n=Count("id")):
        lignes[r["signataire_id"]]["a_traiter"] = r["n"]

    def moyenne(pk):
        d = delais.get(pk)
        return round(sum(d) / len(d), 1) if d else None

    cles = ["signatures", "visas", "rejets", "deposes", "dossiers", "a_traiter", "connexions"]
    utilisateurs = []
    for pk, u in comptes.items():
        l = lignes[pk]
        actif = any(l[k] for k in cles)
        if not actif and (not u.is_active or getattr(u, "supprime_le", None)):
            continue  # compte fermé sans activité sur la période
        utilisateurs.append({"id": pk, "nom": u.nom_complet, "poste": u.poste, "service": u.service.nom if u.service_id else "",
                             "role": u.get_role_display(), "fonction": u.fonction, "actif": u.is_active,
                             **{k: l[k] for k in cles}, "delai_moyen_h": moyenne(pk),
                             "derniere_connexion": u.last_login})
    utilisateurs.sort(key=lambda x: (-(x["signatures"] + x["visas"]), -x["deposes"], x["nom"]))

    fonctions = {}
    for f, libelle in FONCTIONS.items():
        u = next((x for x in utilisateurs if x["fonction"] == f and x["actif"]), None)
        if u:
            fonctions[f] = {"libelle": libelle, **{k: u[k] for k in ("id", "nom", "signatures", "visas", "rejets", "a_traiter",
                                                                         "delai_moyen_h")}}
    # Série complète (jours ou mois sans activité compris) pour le graphique de suivi
    points, c = [], du
    while c <= au:
        cle = c.strftime("%Y-%m-%d" if jour else "%Y-%m")
        if not points or points[-1]["cle"] != cle:
            points.append({"cle": cle, "libelle": f"{c.day} {MOIS[c.month - 1]}" if jour else f"{MOIS[c.month - 1]} {c.year}",
                           **serie.get(cle, {"signatures": 0, "visas": 0})})
        c += timedelta(days=1)
    tous = [d for pk in delais for d in delais[pk]]
    return {
        "periode": {"du": du, "au": au, "granularite": "jour" if jour else "mois"},
        "portee": portee,
        "totaux": {**{k: sum(x[k] for x in utilisateurs) for k in cles},
                   "delai_moyen_h": round(sum(tous) / len(tous), 1) if tous else None},
        "fonctions": fonctions,
        "serie": points,
        "utilisateurs": utilisateurs,
    }


class StatistiquesUtilisateursView(APIView):
    """GET ?du=AAAA-MM-JJ&au=AAAA-MM-JJ[&service=id][&export=csv] ; par défaut, l'année en cours."""

    permission_classes = [DroitModule]
    module = "statistiques"
    niveaux_actions = {"get": droits.LECTURE}

    def get(self, request):
        aujourd_hui = timezone.localdate()
        du = _date(request.query_params.get("du"), date(aujourd_hui.year, 1, 1))
        au = _date(request.query_params.get("au"), aujourd_hui)
        service = request.query_params.get("service") or None
        d = calculer(request.user, du, au, service)
        if request.query_params.get("export") == "csv":
            rep = HttpResponse(content_type="text/csv; charset=utf-8")
            rep["Content-Disposition"] = f'attachment; filename="statistiques-utilisation-{du}-{au}.csv"'
            rep.write("﻿")
            w = csv.writer(rep, delimiter=";")
            w.writerow(["Nom", "Poste", "Service", "Rôle", "Signatures", "Visas", "Rejets", "Documents déposés",
                        "Dossiers soumis", "En attente", "Délai moyen (heures)", "Connexions", "Dernière connexion"])
            for u in d["utilisateurs"]:
                w.writerow([u["nom"], u["poste"], u["service"], u["role"], u["signatures"], u["visas"], u["rejets"], u["deposes"],
                            u["dossiers"], u["a_traiter"], str(u["delai_moyen_h"] or "").replace(".", ","), u["connexions"],
                            timezone.localtime(u["derniere_connexion"]).strftime("%d/%m/%Y %H:%M") if u["derniere_connexion"] else ""])
            return rep
        return response.Response(d)
