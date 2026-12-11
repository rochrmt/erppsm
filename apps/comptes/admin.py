from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Utilisateur


@admin.register(Utilisateur)
class UtilisateurAdmin(UserAdmin):
    list_display = ("username", "nom_complet", "service", "role", "fonction", "is_active", "last_login")
    list_filter = ("role", "service", "is_active")
    search_fields = ("username", "nom_affiche", "first_name", "last_name")
    fieldsets = UserAdmin.fieldsets + (
        ("ERP MSP", {"fields": ("nom_affiche", "service", "role", "fonction", "poste", "signature_image")}),
    )
