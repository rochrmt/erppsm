from rest_framework import serializers

from apps.gec.serializers import PieceJointeSerializer

from .models import Circuit, Etape


class EtapeSerializer(serializers.ModelSerializer):
    signataire_nom = serializers.CharField(source="signataire.nom_complet", read_only=True)
    signataire_poste = serializers.CharField(source="signataire.poste", read_only=True)
    action_libelle = serializers.CharField(source="get_action_display", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    url_image = serializers.SerializerMethodField()

    class Meta:
        model = Etape
        fields = ["id", "ordre", "signataire", "signataire_nom", "signataire_poste", "action", "action_libelle", "statut",
                  "statut_libelle", "date", "mode", "observation", "motif_rejet", "url_image",
                  "page_signature", "pos_x", "pos_y", "largeur"]

    def get_url_image(self, obj):
        return f"/api/parapheur/etapes/{obj.pk}/image/" if obj.image_signature else None


class DocumentResumeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    reference = serializers.CharField()
    titre = serializers.CharField()
    nature = serializers.CharField()
    nature_libelle = serializers.CharField(source="get_nature_display")
    statut = serializers.CharField()
    type_fichier = serializers.CharField()
    nom_fichier = serializers.CharField()
    note = serializers.CharField()
    service_nom = serializers.CharField(source="service.nom")
    auteur_nom = serializers.CharField(source="auteur.nom_complet")
    pieces_jointes = PieceJointeSerializer(many=True)


class CircuitSerializer(serializers.ModelSerializer):
    document = DocumentResumeSerializer(read_only=True)
    initiateur_nom = serializers.CharField(source="initiateur.nom_complet", read_only=True)
    service_nom = serializers.CharField(source="service.nom", read_only=True)
    etapes = EtapeSerializer(many=True, read_only=True)
    etat = serializers.CharField(read_only=True)
    mon_action = serializers.SerializerMethodField()
    url_pdf = serializers.SerializerMethodField()
    alfresco = serializers.SerializerMethodField()

    class Meta:
        model = Circuit
        fields = ["id", "code", "etat", "urgence", "document", "initiateur", "initiateur_nom", "service_nom", "empreinte",
                  "cree_le", "termine_le", "etapes", "mon_action", "url_pdf", "alfresco"]

    def get_mon_action(self, obj):
        e = obj.etape_courante
        user = self.context["request"].user
        return e.action if e and e.signataire_id == user.pk else None

    def get_url_pdf(self, obj):
        return f"/api/parapheur/circuits/{obj.pk}/pdf/"

    def get_alfresco(self, obj):
        """Archivage du PDF signé dans Alfresco : statut, chemin et lien vers Alfresco Workspace."""
        from apps.alfresco.services import lien

        a = getattr(obj, "archive_alfresco", None)
        if a is None:
            return None
        return {"statut": a.statut, "statut_libelle": a.get_statut_display(), "chemin": a.chemin, "lien": lien(a),
                "archive_le": a.archive_le}


class ValidationSerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Code personnel de signature")
    mode = serializers.ChoiceField(choices=["enregistree", "tracee", "importee"], required=False)
    image = serializers.ImageField(required=False, help_text="Signature jointe (PNG ou JPG)")
    image_base64 = serializers.CharField(required=False, help_text="Signature tracée : data:image/png;base64,...")
    observation = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    page = serializers.IntegerField(required=False, min_value=1, help_text="Page du PDF où apposer la signature")
    x = serializers.FloatField(required=False, min_value=0, max_value=1, help_text="Bord gauche, en fraction de la largeur")
    y = serializers.FloatField(required=False, min_value=0, max_value=1, help_text="Bord haut, en fraction de la hauteur")
    largeur = serializers.FloatField(required=False, min_value=0.05, max_value=0.6, help_text="Largeur, en fraction de la page")


class RejetSerializer(serializers.Serializer):
    motif = serializers.CharField(max_length=2000)


class DepotParapheurSerializer(serializers.Serializer):
    objet = serializers.CharField(max_length=255)
    urgence = serializers.ChoiceField(choices=["normal", "urgent"], default="normal")
    confidentialite = serializers.ChoiceField(choices=["public", "interne", "restreint", "confidentiel"], default="interne")
    note = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    document = serializers.FileField()
    pieces_jointes = serializers.ListField(child=serializers.FileField(), required=False)
    etapes = serializers.JSONField(help_text='[{"utilisateur": 12, "action": "visa"}, {"utilisateur": 3, "action": "signature"}]')


class DossierCreationSerializer(serializers.Serializer):
    objet = serializers.CharField(max_length=255)
    nature = serializers.ChoiceField(choices=["sig-min", "val-sg", "sig-dc"])
    urgence = serializers.ChoiceField(choices=["normal", "urgent"], default="normal")
    note = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    document = serializers.FileField()
    pieces_jointes = serializers.ListField(child=serializers.FileField(), required=False)
