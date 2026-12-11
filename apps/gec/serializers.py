from rest_framework import serializers

from apps.core import droits
from apps.core.utils import sha256_fichier, type_fichier

from .models import Document, PieceJointe, Repertoire


class RepertoireSerializer(serializers.ModelSerializer):
    service_nom = serializers.CharField(source="service.nom", read_only=True)

    class Meta:
        model = Repertoire
        fields = ["id", "nom", "service", "service_nom"]


class PieceJointeSerializer(serializers.ModelSerializer):
    url_telechargement = serializers.SerializerMethodField()

    class Meta:
        model = PieceJointe
        fields = ["id", "nom", "taille", "type_fichier", "empreinte", "cree_le", "url_telechargement"]

    def get_url_telechargement(self, obj):
        return f"/api/gec/pieces-jointes/{obj.pk}/telecharger/"


class DocumentSerializer(serializers.ModelSerializer):
    auteur_nom = serializers.CharField(source="auteur.nom_complet", read_only=True)
    service_nom = serializers.CharField(source="service.nom", read_only=True)
    repertoire_nom = serializers.CharField(source="repertoire.nom", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    nature_libelle = serializers.CharField(source="get_nature_display", read_only=True)
    pieces_jointes = PieceJointeSerializer(many=True, read_only=True)
    circuit = serializers.SerializerMethodField()
    fichier = serializers.FileField(write_only=True, required=True)

    class Meta:
        model = Document
        fields = ["id", "reference", "titre", "repertoire", "repertoire_nom", "service", "service_nom", "auteur", "auteur_nom",
                  "nom_fichier", "type_fichier", "taille", "empreinte", "statut", "statut_libelle", "confidentialite",
                  "nature", "nature_libelle", "note", "cree_le", "pieces_jointes", "circuit", "fichier"]
        read_only_fields = ["reference", "service", "auteur", "nom_fichier", "type_fichier", "taille", "empreinte",
                            "statut", "nature", "cree_le"]

    def get_circuit(self, obj):
        c = obj.circuits.order_by("-cree_le").first()
        return {"id": c.pk, "code": c.code, "etat": c.etat} if c else None

    def validate_repertoire(self, rep):
        user = self.context["request"].user
        if not droits.dans_portee(user, "gec", rep.service_id, None):
            raise serializers.ValidationError("Ce répertoire n'appartient pas à votre service.")
        return rep

    def get_fields(self):
        fields = super().get_fields()
        if self.instance is not None:  # en modification, le fichier n'est pas remplacé
            fields["fichier"].required = False
            fields["repertoire"].read_only = True
        return fields

    def create(self, data):
        from apps.core.utils import reference

        f = data.pop("fichier")
        rep = data["repertoire"]
        return Document.objects.create(
            reference=reference("GEC"), service=rep.service, auteur=self.context["request"].user,
            fichier=f, nom_fichier=f.name, type_fichier=type_fichier(f.name), taille=f.size,
            empreinte=sha256_fichier(f), **data,
        )


class AjoutPiecesJointesSerializer(serializers.Serializer):
    fichiers = serializers.ListField(child=serializers.FileField(), allow_empty=False)


class CircuitLibreSerializer(serializers.Serializer):
    # Soit « etapes » (visas et signatures, dans l'ordre), soit « signataires » (signatures seules, ancienne forme)
    etapes = serializers.JSONField(required=False)
    signataires = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=5, required=False)
    urgence = serializers.ChoiceField(choices=["normal", "urgent"], default="normal")
