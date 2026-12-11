"""Alertes de gestion : stock sous le seuil, parc automobile, demandes de matériel, et tournée quotidienne."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.comptes.models import Utilisateur
from apps.core import droits

from .services import notifier


def gestionnaires(module):
    """Comptes actifs qui gèrent un module pour tous les services (ex. Direction de la Logistique)."""
    return [u for u in Utilisateur.objects.filter(is_active=True).select_related("service")
            if droits.droit(u, module)[0] >= droits.ECRITURE and droits.droit(u, module)[1] == "tous"]


# ---------- Stock ----------

def stock_bas(article):
    notifier(gestionnaires("logistique"), "stock", f"Stock bas : {article.designation}", [
        f"Le stock de « {article.designation} » ({article.code}) est de {article.quantite} {article.unite}, "
        f"sous le seuil d'alerte de {article.seuil}.",
        f"Magasin : {article.magasin}. Prévoyez un réapprovisionnement."],
        chemin="#logistique", bouton="Ouvrir la logistique", cle=f"stock:{article.pk}", delai_doublon=timedelta(days=3))


def alertes_stock():
    from apps.logistique.models import Article

    n = 0
    for a in Article.objects.filter(seuil__gt=0):
        if a.quantite < a.seuil:
            stock_bas(a)
            n += 1
    return n


def demande_creee(d):
    notifier(gestionnaires("logistique"), "stock", f"Demande de matériel : {d.article.designation}", [
        f"{d.demandeur.nom_complet} ({d.service.nom}) demande {d.quantite} {d.article.unite} de « {d.article.designation} ».",
        f"Stock disponible : {d.article.quantite} {d.article.unite}."], chemin="#logistique", bouton="Traiter la demande",
        exclure=[d.demandeur])


def demande_traitee(d, par):
    livree = d.statut == "livree"
    notifier([d.demandeur], "stock", f"Demande de matériel {'livrée' if livree else 'refusée'} : {d.article.designation}", [
        f"Votre demande de {d.quantite} {d.article.unite} de « {d.article.designation} » a été "
        f"{'livrée' if livree else 'refusée'} par {par.nom_complet}.",
        f"Commentaire : {d.commentaire}" if d.commentaire else ""], chemin="#logistique", exclure=[par])


# ---------- Parc automobile ----------

def alertes_parc():
    from apps.parc.models import Vehicule

    j, n, equipe = timezone.localdate(), 0, gestionnaires("parc")
    if not equipe:
        return 0
    for v in Vehicule.objects.exclude(etat="reforme"):
        if v.fin_assurance and v.fin_assurance <= j + timedelta(days=30):
            expiree = v.fin_assurance < j
            notifier(equipe, "parc", f"Assurance {'expirée' if expiree else 'à renouveler'} : {v.immatriculation}", [
                f"L'assurance du véhicule {v.immatriculation} ({v.modele}) {'a expiré' if expiree else 'expire'} "
                f"le {v.fin_assurance:%d/%m/%Y}.", "Le véhicule ne doit pas circuler sans assurance valide." if expiree else ""],
                chemin="#parc", bouton="Ouvrir le parc", cle=f"assurance:{v.pk}", delai_doublon=timedelta(days=7))
            n += 1
        if v.prochaine_vidange_km and v.kilometrage >= v.prochaine_vidange_km - 500:
            notifier(equipe, "parc", f"Vidange à prévoir : {v.immatriculation}", [
                f"Le véhicule {v.immatriculation} ({v.modele}) affiche {v.kilometrage:,} km ; la vidange est prévue à "
                f"{v.prochaine_vidange_km:,} km.".replace(",", " ")],
                chemin="#parc", bouton="Ouvrir le parc", cle=f"vidange:{v.pk}", delai_doublon=timedelta(days=14))
            n += 1
    return n


# ---------- Tournée quotidienne (planificateur) ----------

def alertes_quotidiennes():
    from apps.rh.services import alertes_rh

    with transaction.atomic():
        return {"rh": alertes_rh(), "stock": alertes_stock(), "parc": alertes_parc()}
