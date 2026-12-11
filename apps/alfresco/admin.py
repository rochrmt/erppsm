from django.contrib import admin

from .models import ArchiveAlfresco


@admin.register(ArchiveAlfresco)
class ArchiveAlfrescoAdmin(admin.ModelAdmin):
    list_display = ("circuit", "statut", "tentatives", "archive_le", "chemin")
    list_filter = ("statut",)
    search_fields = ("circuit__document__reference", "chemin", "noeud")
    readonly_fields = [f.name for f in ArchiveAlfresco._meta.fields]
