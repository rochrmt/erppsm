from rest_framework import serializers

from .models import Article, DemandeMateriel, Mouvement


class ArticleSerializer(serializers.ModelSerializer):
    sous_seuil = serializers.BooleanField(read_only=True)

    class Meta:
        model = Article
        fields = ["id", "code", "designation", "categorie", "unite", "quantite", "seuil", "magasin", "sous_seuil"]
        read_only_fields = ["quantite"]


class CatalogueSerializer(serializers.ModelSerializer):
    """Vue « catalogue » pour les agents : disponibilité sans les quantités."""

    disponible = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = ["id", "code", "designation", "categorie", "unite", "disponible"]

    def get_disponible(self, obj):
        return obj.quantite > 0


class MouvementSerializer(serializers.ModelSerializer):
    article_designation = serializers.CharField(source="article.designation", read_only=True)
    auteur_nom = serializers.CharField(source="auteur.nom_complet", read_only=True)

    class Meta:
        model = Mouvement
        fields = ["id", "date", "article", "article_designation", "sens", "quantite", "origine_destination", "auteur_nom"]


class DemandeSerializer(serializers.ModelSerializer):
    demandeur_nom = serializers.CharField(source="demandeur.nom_complet", read_only=True)
    service_nom = serializers.CharField(source="service.nom", read_only=True)
    article_designation = serializers.CharField(source="article.designation", read_only=True)

    class Meta:
        model = DemandeMateriel
        fields = ["id", "demandeur", "demandeur_nom", "service", "service_nom", "article", "article_designation", "quantite",
                  "statut", "commentaire", "cree_le", "traitee_par"]
        read_only_fields = ["demandeur", "service", "statut", "traitee_par"]

    def validate_quantite(self, v):
        if v <= 0:
            raise serializers.ValidationError("La quantité doit être positive.")
        return v
