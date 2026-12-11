from rest_framework import serializers

from .models import BonCarburant, Mission, Vehicule


class VehiculeSerializer(serializers.ModelSerializer):
    service_nom = serializers.CharField(source="service_affectation.nom", read_only=True)
    chauffeur_nom = serializers.CharField(source="chauffeur.nom", read_only=True, default=None)
    km_avant_vidange = serializers.SerializerMethodField()

    class Meta:
        model = Vehicule
        fields = ["id", "immatriculation", "type", "modele", "service_affectation", "service_nom", "chauffeur", "chauffeur_nom",
                  "kilometrage", "prochaine_vidange_km", "km_avant_vidange", "fin_assurance", "niveau_carburant", "etat"]

    def get_km_avant_vidange(self, obj):
        return obj.prochaine_vidange_km - obj.kilometrage


class MissionSerializer(serializers.ModelSerializer):
    vehicule_immat = serializers.CharField(source="vehicule.immatriculation", read_only=True, default=None)
    demandeur_nom = serializers.CharField(source="demandeur.nom_complet", read_only=True)
    service_nom = serializers.CharField(source="service_demandeur.nom", read_only=True)

    class Meta:
        model = Mission
        fields = ["id", "vehicule", "vehicule_immat", "destination", "objet", "du", "au", "service_demandeur", "service_nom",
                  "demandeur", "demandeur_nom", "statut"]
        read_only_fields = ["service_demandeur", "demandeur", "statut"]

    def validate(self, a):
        if a.get("du") and a.get("au") and a["au"] < a["du"]:
            raise serializers.ValidationError("Le retour précède le départ.")
        return a


class BonCarburantSerializer(serializers.ModelSerializer):
    class Meta:
        model = BonCarburant
        fields = ["id", "date", "vehicule", "litres", "delivre_par"]
        read_only_fields = ["delivre_par"]
