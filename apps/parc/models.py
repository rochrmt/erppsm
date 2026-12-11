from django.conf import settings
from django.db import models

from apps.core.models import Horodatage


class Vehicule(models.Model):
    TYPES = [("auto", "Véhicule"), ("moto", "Moto")]
    ETATS = [("disponible", "Disponible"), ("en_mission", "En mission"), ("entretien", "Entretien"), ("en_panne", "En panne"), ("reforme", "Réformé")]

    immatriculation = models.CharField(max_length=20, unique=True)
    type = models.CharField(max_length=5, choices=TYPES, default="auto")
    modele = models.CharField(max_length=100)
    service_affectation = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="vehicules")
    chauffeur = models.ForeignKey("rh.Agent", null=True, blank=True, on_delete=models.SET_NULL, related_name="vehicules")
    kilometrage = models.PositiveIntegerField(default=0)
    prochaine_vidange_km = models.PositiveIntegerField(default=0)
    fin_assurance = models.DateField(null=True, blank=True)
    niveau_carburant = models.PositiveSmallIntegerField("carburant (%)", default=0)
    etat = models.CharField(max_length=12, choices=ETATS, default="disponible", db_index=True)

    class Meta:
        ordering = ["immatriculation"]
        verbose_name = "véhicule"

    def __str__(self):
        return f"{self.immatriculation} — {self.modele}"


class Mission(Horodatage):
    STATUTS = [("demandee", "Demandée"), ("planifiee", "Planifiée"), ("en_cours", "En cours"), ("terminee", "Terminée"), ("refusee", "Refusée")]

    vehicule = models.ForeignKey(Vehicule, null=True, blank=True, on_delete=models.PROTECT, related_name="missions")
    destination = models.CharField(max_length=150)
    objet = models.CharField(max_length=255)
    du = models.DateField()
    au = models.DateField()
    service_demandeur = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="+")
    demandeur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="missions")
    statut = models.CharField(max_length=10, choices=STATUTS, default="demandee", db_index=True)

    class Meta:
        ordering = ["-du"]
        constraints = [models.CheckConstraint(condition=models.Q(au__gte=models.F("du")), name="mission_dates_coherentes")]


class BonCarburant(models.Model):
    date = models.DateTimeField(auto_now_add=True)
    vehicule = models.ForeignKey(Vehicule, on_delete=models.PROTECT, related_name="bons_carburant")
    litres = models.PositiveIntegerField()
    delivre_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-date"]
        verbose_name = "bon de carburant"
