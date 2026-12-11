from django.contrib import admin

from .models import Canal, Evenement, Message, Reunion, Tache


@admin.register(Canal)
class CanalAdmin(admin.ModelAdmin):
    list_display = ("nom", "code", "pour_tous", "direction_generale")
    filter_horizontal = ("services",)


@admin.register(Tache)
class TacheAdmin(admin.ModelAdmin):
    list_display = ("titre", "assignee", "echeance", "priorite", "statut")
    list_filter = ("statut", "priorite")


admin.site.register(Evenement)
admin.site.register(Reunion)
admin.site.register(Message)
