from django.conf import settings
from django.db import models

from apps.core.models import Horodatage


class Circuit(Horodatage):
    """Circuit de visa et de signature d'un document, identifié par un code de vérification unique."""

    URGENCES = [("normal", "Normal"), ("urgent", "Urgent")]

    document = models.ForeignKey("gec.Document", on_delete=models.PROTECT, related_name="circuits")
    initiateur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="circuits_inities")
    service = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="+")
    urgence = models.CharField(max_length=10, choices=URGENCES, default="normal")
    code = models.CharField("code de vérification", max_length=20, unique=True)
    empreinte = models.CharField("empreinte SHA-256 du document", max_length=64, blank=True)
    termine_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return f"{self.code} · {self.document.reference}"

    @property
    def etat(self):
        statuts = [e.statut for e in self.etapes.all()]
        if "rejete" in statuts:
            return "rejete"
        if statuts and all(s == "signe" for s in statuts):
            return "signe"
        return "en_cours"

    @property
    def etape_courante(self):
        return next((e for e in self.etapes.all() if e.statut == "en_attente"), None)


class Etape(models.Model):
    ACTIONS = [("visa", "Visa"), ("signature", "Signature")]
    STATUTS = [("a_venir", "À venir"), ("en_attente", "En attente"), ("signe", "Signé"), ("rejete", "Rejeté"), ("annule", "Annulé")]
    MODES = [("", "—"), ("visa", "Visa"), ("tracee", "Tracée"), ("importee", "Importée"), ("enregistree", "Enregistrée")]

    circuit = models.ForeignKey(Circuit, on_delete=models.CASCADE, related_name="etapes")
    ordre = models.PositiveSmallIntegerField()
    signataire = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="etapes")
    action = models.CharField(max_length=10, choices=ACTIONS, default="signature")
    statut = models.CharField(max_length=12, choices=STATUTS, default="a_venir", db_index=True)
    date = models.DateTimeField(null=True, blank=True)
    mode = models.CharField(max_length=12, choices=MODES, blank=True, default="")
    image_signature = models.ImageField(upload_to="signatures_apposees/%Y/%m/", null=True, blank=True)
    observation = models.TextField(blank=True)
    motif_rejet = models.TextField(blank=True)
    adresse_ip = models.GenericIPAddressField(null=True, blank=True)
    # Emplacement du visa ou de la signature sur le PDF déposé (fractions de la page, origine en haut à gauche)
    page_signature = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Page du PDF, à partir de 1")
    pos_x = models.FloatField(null=True, blank=True)
    pos_y = models.FloatField(null=True, blank=True)
    largeur = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["circuit", "ordre"]
        unique_together = ("circuit", "ordre")
        indexes = [models.Index(fields=["signataire", "statut"])]

    def __str__(self):
        return f"{self.circuit.code} · {self.ordre} · {self.signataire}"
