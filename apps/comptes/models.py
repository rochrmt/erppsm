from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models

from apps.core.droits import ROLES


class GestionnaireUtilisateurs(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra):
        # createsuperuser crée le super utilisateur (équipe technique) : il ouvre ensuite le compte
        # du super administrateur du Ministère et les autres comptes.
        extra.setdefault("role", "super")
        return super().create_superuser(username, email, password, **extra)

    def par_fonction(self, fonction):
        return self.filter(fonction=fonction, is_active=True).first()

    def directeur_de(self, service):
        return self.filter(service=service, role="directeur", is_active=True).order_by("id").first()


class Utilisateur(AbstractUser):
    FONCTIONS = [
        ("", "—"),
        ("MINISTRE", "Ministre"),
        ("DIRCAB", "Directeur de cabinet"),
        ("SG", "Secrétaire général"),
    ]

    nom_affiche = models.CharField("nom affiché", max_length=150, blank=True, help_text="Ex. : Dr Gisèle Ndakala")
    service = models.ForeignKey("core.Service", on_delete=models.PROTECT, null=True, blank=True, related_name="utilisateurs")
    role = models.CharField(max_length=20, choices=list(ROLES.items()), default="agent")
    fonction = models.CharField(
        max_length=20, choices=FONCTIONS, blank=True, default="",
        help_text="Fonction utilisée pour construire les circuits (Ministre, Directeur de cabinet, SG).",
    )
    poste = models.CharField(max_length=150, blank=True)
    notifications_email = models.BooleanField("notifications par e-mail", default=True)
    signature_image = models.ImageField(upload_to="signatures/", null=True, blank=True)
    code_signature = models.CharField(max_length=128, blank=True, help_text="Code de confirmation de signature (haché).")
    supprime_le = models.DateTimeField("supprimé le", null=True, blank=True,
                                       help_text="Compte supprimé mais conservé pour l'historique (signatures, documents).")

    objects = GestionnaireUtilisateurs()

    class Meta:
        ordering = ["last_name", "first_name"]
        verbose_name = "utilisateur"

    def __str__(self):
        return self.nom_complet

    @property
    def nom_complet(self):
        return self.nom_affiche or self.get_full_name() or self.username

    def definir_code_signature(self, code):
        self.code_signature = make_password(code)

    def verifier_code_signature(self, code):
        return bool(self.code_signature) and check_password(code or "", self.code_signature)
