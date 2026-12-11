from django.conf import settings
from django.db import models


class ArchiveAlfresco(models.Model):
    """Dépôt dans Alfresco du PDF signé d'un circuit terminé (file d'attente avec relances)."""

    STATUTS = [("en_attente", "En attente"), ("archive", "Archivé"), ("echec", "En échec")]

    circuit = models.OneToOneField("parapheur.Circuit", on_delete=models.CASCADE, related_name="archive_alfresco")
    statut = models.CharField(max_length=12, choices=STATUTS, default="en_attente", db_index=True)
    tentatives = models.PositiveSmallIntegerField(default=0)
    prochain_essai = models.DateTimeField(auto_now_add=True, db_index=True)
    erreur = models.TextField(blank=True)
    noeud = models.CharField("identifiant du document dans Alfresco", max_length=64, blank=True)
    dossier = models.CharField("identifiant du dossier dans Alfresco", max_length=64, blank=True)
    chemin = models.CharField(max_length=500, blank=True)
    nom = models.CharField(max_length=255, blank=True)
    empreinte = models.CharField("empreinte SHA-256 du PDF déposé", max_length=64, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    archive_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "archivage Alfresco"
        verbose_name_plural = "archivages Alfresco"

    def __str__(self):
        return f"{self.circuit.document.reference} · {self.get_statut_display()}"


class CompteAlfresco(models.Model):
    """Compte Alfresco d'un utilisateur de l'ERP, créé automatiquement pour la connexion unique (SSO).
    Le mot de passe est généré au hasard par l'ERP : l'utilisateur ne le connaît pas, l'accès à la GED
    se fait exclusivement depuis l'ERP, sans ressaisir d'identifiants."""

    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="compte_alfresco")
    identifiant = models.CharField("identifiant Alfresco", max_length=150)
    mot_de_passe = models.CharField(max_length=64)
    membre_site = models.BooleanField("membre du site de classement", default=False)
    cree_le = models.DateTimeField(auto_now_add=True)
    synchronise_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "compte Alfresco"
        verbose_name_plural = "comptes Alfresco"

    def __str__(self):
        return f"{self.utilisateur} → {self.identifiant}"
