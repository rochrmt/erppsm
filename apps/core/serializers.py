from rest_framework import serializers

from .models import JournalAudit, Service


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = ["id", "code", "nom", "actif"]


class JournalAuditSerializer(serializers.ModelSerializer):
    utilisateur_nom = serializers.CharField(source="utilisateur.nom_complet", default=None, read_only=True)

    class Meta:
        model = JournalAudit
        fields = ["id", "date", "utilisateur", "utilisateur_nom", "action", "objet", "adresse_ip", "details"]
