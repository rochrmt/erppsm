from django.contrib import admin

from .models import Agent, Conge


@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = ("matricule", "nom", "service", "poste", "statut")
    list_filter = ("service", "statut")
    search_fields = ("matricule", "nom")


@admin.register(Conge)
class CongeAdmin(admin.ModelAdmin):
    list_display = ("agent", "type", "du", "au", "statut")
    list_filter = ("type",)
