from django.contrib import admin

from .models import MailEnAttente


@admin.register(MailEnAttente)
class MailEnAttenteAdmin(admin.ModelAdmin):
    list_display = ["cree_le", "adresse", "type", "sujet", "envoye_le", "tentatives"]
    list_filter = ["type", ("envoye_le", admin.EmptyFieldListFilter)]
    search_fields = ["adresse", "sujet"]
    readonly_fields = [f.name for f in MailEnAttente._meta.fields]
