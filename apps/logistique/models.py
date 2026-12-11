from django.conf import settings
from django.db import models

from apps.core.models import Horodatage


class Article(models.Model):
    code = models.CharField(max_length=20, unique=True)
    designation = models.CharField(max_length=200)
    categorie = models.CharField(max_length=100)
    unite = models.CharField(max_length=20)
    quantite = models.PositiveIntegerField(default=0)
    seuil = models.PositiveIntegerField("seuil d'alerte", default=0)
    magasin = models.CharField(max_length=100, default="Magasin central")

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} — {self.designation}"

    @property
    def sous_seuil(self):
        return self.quantite < self.seuil


class Mouvement(models.Model):
    SENS = [("entree", "Entrée"), ("sortie", "Sortie")]

    date = models.DateTimeField(auto_now_add=True, db_index=True)
    article = models.ForeignKey(Article, on_delete=models.PROTECT, related_name="mouvements")
    sens = models.CharField(max_length=6, choices=SENS)
    quantite = models.PositiveIntegerField()
    origine_destination = models.CharField(max_length=200, blank=True)
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-date"]


class DemandeMateriel(Horodatage):
    STATUTS = [("en_attente", "En attente"), ("livree", "Livrée"), ("refusee", "Refusée")]

    demandeur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="demandes_materiel")
    service = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="+")
    article = models.ForeignKey(Article, on_delete=models.PROTECT)
    quantite = models.PositiveIntegerField()
    statut = models.CharField(max_length=12, choices=STATUTS, default="en_attente", db_index=True)
    traitee_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    commentaire = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "demande de matériel"
