from django.conf import settings
from django.db import models


class MailEnAttente(models.Model):
    """File d'envoi des e-mails : un enregistrement par message, renvoyé jusqu'à 5 fois en cas d'échec réseau."""

    TYPES = [("parapheur", "Parapheur"), ("conge", "Congé"), ("tache", "Tâche"), ("agenda", "Agenda"),
             ("reunion", "Réunion"), ("message", "Message"), ("rh", "Ressources humaines"), ("stock", "Stock"),
             ("parc", "Parc automobile"), ("compte", "Compte"), ("test", "Test")]

    destinataire = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    adresse = models.EmailField()
    type = models.CharField(max_length=12, choices=TYPES)
    cle = models.CharField(max_length=80, blank=True, db_index=True, help_text="Sert à éviter les envois en double")
    sujet = models.CharField(max_length=200)
    texte = models.TextField()
    html = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)
    envoye_le = models.DateTimeField(null=True, blank=True, db_index=True)
    tentatives = models.PositiveSmallIntegerField(default=0)
    erreur = models.TextField(blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "e-mail"

    def __str__(self):
        return f"{self.adresse} · {self.sujet}"


class Notification(models.Model):
    """Notification affichée dans l'application (cloche en haut de l'écran), pour chaque alerte."""

    destinataire = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=12, choices=MailEnAttente.TYPES)
    titre = models.CharField(max_length=200)
    texte = models.CharField(max_length=500, blank=True)
    lien = models.CharField(max_length=120, blank=True, help_text="Page de l'application, ex. #signature")
    cle = models.CharField(max_length=80, blank=True, db_index=True)
    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)
    lue_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-cree_le", "-id"]
        indexes = [models.Index(fields=["destinataire", "lue_le"])]

    def __str__(self):
        return f"{self.destinataire} · {self.titre}"
