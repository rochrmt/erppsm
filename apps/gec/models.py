from django.conf import settings
from django.db import models

from apps.core.models import Horodatage


class Repertoire(models.Model):
    """Dossier de classement de la GEC (ex. : Courrier arrivé, DRH...). Appartient à un service."""

    nom = models.CharField(max_length=150, unique=True)
    service = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="repertoires")

    class Meta:
        ordering = ["nom"]
        verbose_name = "répertoire"

    def __str__(self):
        return self.nom


def chemin_document(instance, nom):
    return f"documents/{instance.cree_le:%Y/%m}/{nom}" if instance.cree_le else f"documents/{nom}"


class Document(Horodatage):
    STATUTS = [
        ("a_traiter", "À traiter"), ("brouillon", "Brouillon"), ("en_circuit", "En circuit"),
        ("signe", "Signé"), ("valide", "Validé"), ("approuve", "Approuvé"), ("rejete", "Rejeté"), ("archive", "Archivé"),
    ]
    CONFIDENTIALITES = [("public", "Public"), ("interne", "Interne"), ("restreint", "Restreint"), ("confidentiel", "Confidentiel")]
    NATURES = [
        ("", "Document"), ("sig-min", "Pour signature du Ministre"), ("val-sg", "Pour validation du Secrétariat général"),
        ("sig-dc", "Pour signature du Directeur de cabinet"), ("conge", "Demande de congé"),
        ("attestation", "Attestation de travail"),
    ]

    reference = models.CharField(max_length=40, unique=True)
    titre = models.CharField(max_length=255)
    repertoire = models.ForeignKey(Repertoire, on_delete=models.PROTECT, related_name="documents")
    service = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="documents")
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="documents")
    fichier = models.FileField(upload_to="documents/%Y/%m/", blank=True)
    nom_fichier = models.CharField(max_length=255, blank=True)
    type_fichier = models.CharField(max_length=10, default="PDF")
    taille = models.PositiveBigIntegerField(default=0)
    empreinte = models.CharField("empreinte SHA-256", max_length=64, blank=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default="a_traiter", db_index=True)
    confidentialite = models.CharField(max_length=20, choices=CONFIDENTIALITES, default="interne")
    nature = models.CharField(max_length=12, choices=NATURES, blank=True, default="", db_index=True)
    note = models.TextField("note de présentation", blank=True)

    class Meta:
        ordering = ["-cree_le"]
        indexes = [models.Index(fields=["service", "statut"])]

    def __str__(self):
        return f"{self.reference} — {self.titre}"


class PieceJointe(Horodatage):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="pieces_jointes")
    fichier = models.FileField(upload_to="pieces_jointes/%Y/%m/")
    nom = models.CharField(max_length=255)
    taille = models.PositiveBigIntegerField(default=0)
    type_fichier = models.CharField(max_length=10, default="AUTRE")
    empreinte = models.CharField(max_length=64, blank=True)
    ajoutee_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["cree_le"]
        verbose_name = "pièce jointe"

    def __str__(self):
        return self.nom
