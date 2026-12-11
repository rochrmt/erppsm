import secrets

from django.conf import settings
from django.db import models
from django.utils.text import slugify

from apps.core.models import Horodatage

U = settings.AUTH_USER_MODEL


class Tache(Horodatage):
    PRIORITES = [("haute", "Haute"), ("moyenne", "Moyenne"), ("basse", "Basse")]
    STATUTS = [("a_faire", "À faire"), ("en_cours", "En cours"), ("terminee", "Terminée")]

    titre = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    assignee = models.ForeignKey(U, on_delete=models.PROTECT, related_name="taches")
    creee_par = models.ForeignKey(U, on_delete=models.PROTECT, related_name="taches_creees")
    echeance = models.DateField(null=True, blank=True)
    priorite = models.CharField(max_length=8, choices=PRIORITES, default="moyenne")
    statut = models.CharField(max_length=10, choices=STATUTS, default="a_faire", db_index=True)

    class Meta:
        ordering = ["echeance", "-cree_le"]
        verbose_name = "tâche"


class Reunion(Horodatage):
    titre = models.CharField(max_length=255)
    debut = models.DateTimeField()
    duree_minutes = models.PositiveIntegerField(default=60)
    organisateur = models.ForeignKey(U, on_delete=models.PROTECT, related_name="reunions_organisees")
    participants = models.ManyToManyField(U, related_name="reunions", blank=True)
    salle = models.CharField(max_length=80, unique=True, editable=False)

    class Meta:
        ordering = ["debut"]
        verbose_name = "réunion"

    def save(self, *args, **kwargs):
        if not self.salle:
            self.salle = f"MSP-{slugify(self.titre)[:40]}-{secrets.token_hex(3)}"
        super().save(*args, **kwargs)

    @property
    def lien(self):
        return f"{settings.JITSI_BASE_URL}{self.salle}"


class Evenement(Horodatage):
    TYPES = [("reunion", "Réunion"), ("audience", "Audience"), ("interne", "Interne"), ("mission", "Mission")]

    titre = models.CharField(max_length=255)
    debut = models.DateTimeField(db_index=True)
    fin = models.DateTimeField()
    lieu = models.CharField(max_length=150, blank=True)
    type = models.CharField(max_length=10, choices=TYPES, default="reunion")
    pour_tous = models.BooleanField("tout le personnel", default=False)
    participants = models.ManyToManyField(U, related_name="evenements", blank=True)
    cree_par = models.ForeignKey(U, on_delete=models.PROTECT, related_name="+")
    reunion = models.ForeignKey(Reunion, null=True, blank=True, on_delete=models.SET_NULL, related_name="evenements")

    class Meta:
        ordering = ["debut"]
        verbose_name = "événement"
        constraints = [models.CheckConstraint(condition=models.Q(fin__gt=models.F("debut")), name="evenement_fin_apres_debut")]


class Canal(models.Model):
    """Canal de discussion. Membres : tout le personnel, ou les agents de certains services (+ direction générale)."""

    code = models.SlugField(max_length=40, unique=True)
    nom = models.CharField(max_length=80)
    pour_tous = models.BooleanField(default=False)
    services = models.ManyToManyField("core.Service", blank=True, related_name="canaux")
    direction_generale = models.BooleanField("inclure la direction générale", default=False)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return f"#{self.nom}"

    def est_membre(self, user):
        return self.pour_tous or (self.direction_generale and user.role == "dg") or self.services.filter(pk=user.service_id).exists()


class Message(models.Model):
    """Message de canal (canal renseigné) ou message direct (destinataire renseigné)."""

    date = models.DateTimeField(auto_now_add=True, db_index=True)
    auteur = models.ForeignKey(U, on_delete=models.PROTECT, related_name="messages_envoyes")
    canal = models.ForeignKey(Canal, null=True, blank=True, on_delete=models.CASCADE, related_name="messages")
    destinataire = models.ForeignKey(U, null=True, blank=True, on_delete=models.PROTECT, related_name="messages_recus")
    texte = models.TextField(max_length=5000, blank=True)
    # Fichier envoyé avec le message (facultatif)
    fichier = models.FileField(upload_to="messagerie/%Y/%m/", null=True, blank=True)
    nom_fichier = models.CharField(max_length=255, blank=True)
    taille = models.PositiveIntegerField(null=True, blank=True)
    type_fichier = models.CharField(max_length=10, blank=True)

    class Meta:
        ordering = ["date"]
        constraints = [models.CheckConstraint(
            condition=(models.Q(canal__isnull=False, destinataire__isnull=True) | models.Q(canal__isnull=True, destinataire__isnull=False)),
            name="message_canal_ou_direct")]


class Lecture(models.Model):
    """Dernière lecture d'une conversation par un utilisateur (pour les compteurs de non-lus)."""

    utilisateur = models.ForeignKey(U, on_delete=models.CASCADE, related_name="+")
    cle = models.CharField(max_length=40)  # "c:<id canal>" ou "d:<id utilisateur>"
    lu_jusqua = models.DateTimeField()

    class Meta:
        unique_together = ("utilisateur", "cle")
