from django.conf import settings
from rest_framework import serializers

from apps.comptes.models import Utilisateur
from apps.core.utils import type_fichier

from .models import Canal, Evenement, Message, Reunion, Tache


class TacheSerializer(serializers.ModelSerializer):
    assignee_nom = serializers.CharField(source="assignee.nom_complet", read_only=True)
    creee_par_nom = serializers.CharField(source="creee_par.nom_complet", read_only=True)

    class Meta:
        model = Tache
        fields = ["id", "titre", "description", "assignee", "assignee_nom", "creee_par", "creee_par_nom", "echeance",
                  "priorite", "statut", "cree_le"]
        read_only_fields = ["creee_par"]


class EvenementSerializer(serializers.ModelSerializer):
    participants = serializers.PrimaryKeyRelatedField(many=True, queryset=Utilisateur.objects.filter(is_active=True), required=False)
    lien_visio = serializers.CharField(source="reunion.lien", read_only=True, default=None)

    class Meta:
        model = Evenement
        fields = ["id", "titre", "debut", "fin", "lieu", "type", "pour_tous", "participants", "cree_par", "reunion", "lien_visio"]
        read_only_fields = ["cree_par", "reunion"]

    def validate(self, a):
        debut = a.get("debut", getattr(self.instance, "debut", None))
        fin = a.get("fin", getattr(self.instance, "fin", None))
        if debut and fin and fin <= debut:
            raise serializers.ValidationError("L'heure de fin doit suivre l'heure de début.")
        return a


class ReunionSerializer(serializers.ModelSerializer):
    participants = serializers.PrimaryKeyRelatedField(many=True, queryset=Utilisateur.objects.filter(is_active=True), required=False)
    organisateur_nom = serializers.CharField(source="organisateur.nom_complet", read_only=True)
    lien = serializers.CharField(read_only=True)
    ajouter_agenda = serializers.BooleanField(write_only=True, default=True)

    class Meta:
        model = Reunion
        fields = ["id", "titre", "debut", "duree_minutes", "organisateur", "organisateur_nom", "participants", "salle", "lien",
                  "ajouter_agenda"]
        read_only_fields = ["organisateur", "salle"]


class CanalSerializer(serializers.ModelSerializer):
    non_lus = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Canal
        fields = ["id", "code", "nom", "pour_tous", "direction_generale", "non_lus"]


EXTENSIONS_INTERDITES = {"exe", "bat", "cmd", "com", "msi", "scr", "js", "vbs", "ps1", "sh", "jar", "apk", "dll", "html", "htm", "svg"}


class MessageSerializer(serializers.ModelSerializer):
    auteur_nom = serializers.CharField(source="auteur.nom_complet", read_only=True)
    fichier = serializers.FileField(write_only=True, required=False, allow_null=True)
    url_fichier = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ["id", "date", "auteur", "auteur_nom", "texte", "fichier", "url_fichier", "nom_fichier", "taille", "type_fichier"]
        read_only_fields = ["auteur", "nom_fichier", "taille", "type_fichier"]
        extra_kwargs = {"texte": {"required": False, "allow_blank": True}}

    def get_url_fichier(self, m):
        return f"/api/messagerie/fichiers/{m.pk}/" if m.fichier else None

    def validate_fichier(self, f):
        if f is None:
            return f
        if f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise serializers.ValidationError(f"Fichier trop volumineux (maximum {settings.MAX_UPLOAD_MB} Mo).")
        ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
        if ext in EXTENSIONS_INTERDITES:
            raise serializers.ValidationError("Ce type de fichier n'est pas autorisé dans la messagerie.")
        return f

    def validate(self, data):
        if not (data.get("texte") or "").strip() and not data.get("fichier"):
            raise serializers.ValidationError("Écrivez un message ou joignez un fichier.")
        return data

    def create(self, data):
        f = data.get("fichier")
        if f:
            data.update(nom_fichier=f.name[:255], taille=f.size, type_fichier=type_fichier(f.name))
        data["texte"] = (data.get("texte") or "").strip()
        return super().create(data)
