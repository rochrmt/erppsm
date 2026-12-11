from django.conf import settings
from django.db import models, transaction


class Service(models.Model):
    """Direction ou service du niveau central (Cabinet, SG, DRH, DAF...)."""

    code = models.SlugField("code", max_length=20, unique=True, help_text="Ex. : CAB, SG, DRH, DL")
    nom = models.CharField("nom", max_length=150, unique=True)
    actif = models.BooleanField(default=True)

    class Meta:
        ordering = ["nom"]
        verbose_name = "service"

    def __str__(self):
        return self.nom


class Horodatage(models.Model):
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class JournalAudit(models.Model):
    """Trace non modifiable des actions sensibles (connexion, signature, droits, téléchargements...)."""

    date = models.DateTimeField(auto_now_add=True, db_index=True)
    utilisateur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=80, db_index=True)
    objet = models.CharField(max_length=255, blank=True)
    adresse_ip = models.GenericIPAddressField(null=True, blank=True)
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-date"]
        verbose_name = "entrée du journal d'audit"
        verbose_name_plural = "journal d'audit"

    def __str__(self):
        return f"{self.date:%Y-%m-%d %H:%M} {self.utilisateur} {self.action} {self.objet}"


class Compteur(models.Model):
    """Numérotation séquentielle sans doublon (références MSP/GEC/2026/0001...)."""

    prefixe = models.CharField(max_length=40)
    annee = models.PositiveIntegerField()
    valeur = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("prefixe", "annee")

    @classmethod
    def suivant(cls, prefixe: str, annee: int) -> int:
        with transaction.atomic():
            obj, _ = cls.objects.select_for_update().get_or_create(prefixe=prefixe, annee=annee)
            obj.valeur += 1
            obj.save(update_fields=["valeur"])
            return obj.valeur


class DroitPersonnalise(models.Model):
    """
    Droit d'un utilisateur sur un module, fixé par le super administrateur : il remplace celui que donnent
    son rôle et son service. Le module « utilisateurs » n'est jamais personnalisable (il suit le rôle).
    """

    utilisateur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="droits_personnalises")
    module = models.CharField(max_length=20)
    niveau = models.PositiveSmallIntegerField()
    portee = models.CharField(max_length=10)
    modifie_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("utilisateur", "module")
        verbose_name = "droit personnalisé"
        verbose_name_plural = "droits personnalisés"

    def __str__(self):
        return f"{self.utilisateur} · {self.module} · {self.niveau}/{self.portee}"


class Parametre(models.Model):
    """
    Paramètre technique modifié dans l'application par le super utilisateur.
    Sans enregistrement, c'est la valeur du fichier .env qui s'applique (voir apps/core/parametres.py).
    """

    cle = models.CharField(max_length=40, primary_key=True)
    valeur = models.CharField(max_length=200)
    modifie_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "paramètre technique"
        verbose_name_plural = "paramètres techniques"

    def __str__(self):
        return f"{self.cle} = {self.valeur}"
