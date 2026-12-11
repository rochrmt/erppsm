from django.contrib import admin

from .models import Document, PieceJointe, Repertoire


class PieceJointeInline(admin.TabularInline):
    model = PieceJointe
    extra = 0
    readonly_fields = ("empreinte", "taille", "ajoutee_par")


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("reference", "titre", "service", "auteur", "statut", "nature", "cree_le")
    list_filter = ("statut", "nature", "service", "confidentialite")
    search_fields = ("reference", "titre")
    readonly_fields = ("empreinte", "taille", "reference")
    inlines = [PieceJointeInline]


admin.site.register(Repertoire)
