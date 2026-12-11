import io

from django.contrib.auth.password_validation import validate_password
from django.core.files.base import ContentFile
from PIL import Image
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from apps.core import droits
from apps.core.serializers import ServiceSerializer

from .models import Utilisateur


class UtilisateurCourtSerializer(serializers.ModelSerializer):
    nom = serializers.CharField(source="nom_complet", read_only=True)
    service_nom = serializers.CharField(source="service.nom", read_only=True, default=None)
    service_code = serializers.CharField(source="service.code", read_only=True, default=None)

    class Meta:
        model = Utilisateur
        fields = ["id", "nom", "poste", "service", "service_nom", "service_code", "role", "fonction"]


class MoiSerializer(serializers.ModelSerializer):
    nom = serializers.CharField(source="nom_complet", read_only=True)
    service = ServiceSerializer(read_only=True)
    role_libelle = serializers.CharField(source="get_role_display", read_only=True)
    droits = serializers.SerializerMethodField()
    a_une_signature = serializers.SerializerMethodField()
    a_un_code_signature = serializers.SerializerMethodField()
    alfresco_workspace = serializers.SerializerMethodField()

    class Meta:
        model = Utilisateur
        fields = ["id", "username", "nom", "email", "poste", "service", "role", "role_libelle", "fonction",
                  "droits", "a_une_signature", "a_un_code_signature", "last_login", "notifications_email",
                  "alfresco_workspace"]
        read_only_fields = fields

    def get_droits(self, obj):
        return droits.matrice(obj)

    def get_a_une_signature(self, obj):
        return bool(obj.signature_image)

    def get_a_un_code_signature(self, obj):
        return bool(obj.code_signature)

    def get_alfresco_workspace(self, obj):
        """Adresse d'Alfresco Workspace pour le module « GED Alfresco » (vide si non configuré)."""
        from django.conf import settings

        return settings.ALFRESCO_WORKSPACE_URL


class ConnexionSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        data["utilisateur"] = MoiSerializer(self.user).data
        return data


def nettoyer_signature(fichier):
    """Redimensionne l'image et rend le fond clair transparent. Renvoie un PNG."""
    if fichier.size > 2 * 1024 * 1024:
        raise serializers.ValidationError("Image trop lourde (2 Mo maximum).")
    try:
        im = Image.open(fichier)
        im.verify()
        fichier.seek(0)
        im = Image.open(fichier).convert("RGBA")
    except Exception:
        raise serializers.ValidationError("Image illisible : utilisez un PNG ou un JPG.")
    im.thumbnail((600, 220))
    px = im.load()
    for x in range(im.width):
        for y in range(im.height):
            r, g, b, a = px[x, y]
            if (r + g + b) / 3 > 215:
                px[x, y] = (r, g, b, 0)
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return ContentFile(out.getvalue(), name="signature.png")


class SignatureImageSerializer(serializers.Serializer):
    image = serializers.ImageField()

    def validate_image(self, value):
        return nettoyer_signature(value)


class CodeSignatureSerializer(serializers.Serializer):
    mot_de_passe = serializers.CharField(write_only=True)
    code = serializers.RegexField(r"^\d{4,8}$", write_only=True, error_messages={"invalid": "Le code doit compter 4 à 8 chiffres."})

    def validate_mot_de_passe(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Mot de passe incorrect.")
        return value


class ChangementMotDePasseSerializer(serializers.Serializer):
    ancien = serializers.CharField(write_only=True)
    nouveau = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["ancien"]):
            raise serializers.ValidationError({"ancien": "Mot de passe actuel incorrect."})
        validate_password(attrs["nouveau"], user)
        return attrs


class UtilisateurAdminSerializer(serializers.ModelSerializer):
    """Gestion des comptes par le super administrateur ou le super utilisateur (seuls habilités à créer les comptes
    et à fixer leur adresse e-mail). Seul un super utilisateur crée, modifie ou nomme un super utilisateur."""

    nom = serializers.CharField(source="nom_complet", read_only=True)
    service_nom = serializers.CharField(source="service.nom", read_only=True, default=None)
    role_libelle = serializers.CharField(source="get_role_display", read_only=True)
    mot_de_passe_initial = serializers.CharField(write_only=True, required=False)

    class Meta:
        model = Utilisateur
        fields = ["id", "username", "nom", "nom_affiche", "first_name", "last_name", "email", "service", "service_nom",
                  "role", "role_libelle", "fonction", "poste", "is_active", "last_login", "date_joined",
                  "mot_de_passe_initial", "notifications_email", "supprime_le"]
        read_only_fields = ["last_login", "date_joined", "supprime_le"]

    def validate(self, attrs):
        inst = self.instance
        auteur = self.context["request"].user
        if auteur.role != "super" and ((inst and inst.role == "super") or attrs.get("role") == "super"):
            raise serializers.ValidationError("Seul un super utilisateur peut créer, modifier ou nommer un super utilisateur.")
        retire_admin = inst and inst.role == "admin" and (
            attrs.get("role", inst.role) != "admin" or attrs.get("is_active", inst.is_active) is False
        )
        if retire_admin and Utilisateur.objects.filter(role="admin", is_active=True).exclude(pk=inst.pk).count() == 0:
            raise serializers.ValidationError("Il faut au moins un super administrateur actif.")
        fonction = attrs.get("fonction")
        if fonction:
            doublon = Utilisateur.objects.filter(fonction=fonction, is_active=True)
            if inst:
                doublon = doublon.exclude(pk=inst.pk)
            if doublon.exists():
                raise serializers.ValidationError({"fonction": "Cette fonction est déjà attribuée à un compte actif."})
        if not inst and not (attrs.get("email") or "").strip():
            raise serializers.ValidationError({"email": "Obligatoire : les notifications de l'ERP sont envoyées à cette adresse."})
        email = (attrs.get("email") or "").strip().lower()
        if email:
            doublon = Utilisateur.objects.filter(email__iexact=email)
            if inst:
                doublon = doublon.exclude(pk=inst.pk)
            if doublon.exists():
                raise serializers.ValidationError({"email": "Cette adresse e-mail est déjà utilisée par un autre compte."})
            attrs["email"] = email
        if not inst and not attrs.get("mot_de_passe_initial"):
            raise serializers.ValidationError({"mot_de_passe_initial": "Obligatoire à la création du compte."})
        if attrs.get("mot_de_passe_initial"):
            validate_password(attrs["mot_de_passe_initial"])
        return attrs

    def create(self, data):
        mdp = data.pop("mot_de_passe_initial")
        user = Utilisateur(**data)
        user.set_password(mdp)
        user.save()
        return user

    def update(self, inst, data):
        mdp = data.pop("mot_de_passe_initial", None)
        for k, v in data.items():
            setattr(inst, k, v)
        if mdp:
            inst.set_password(mdp)
        inst.save()
        return inst
