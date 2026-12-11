from django.contrib import admin

from .models import BonCarburant, Mission, Vehicule


@admin.register(Vehicule)
class VehiculeAdmin(admin.ModelAdmin):
    list_display = ("immatriculation", "type", "modele", "service_affectation", "etat", "kilometrage", "fin_assurance")
    list_filter = ("type", "etat", "service_affectation")


@admin.register(Mission)
class MissionAdmin(admin.ModelAdmin):
    list_display = ("destination", "vehicule", "du", "au", "service_demandeur", "statut")
    list_filter = ("statut",)


admin.site.register(BonCarburant)
