from django.contrib import admin

from .models import Circuit, Etape


class EtapeInline(admin.TabularInline):
    model = Etape
    extra = 0
    readonly_fields = ("date", "mode", "adresse_ip", "image_signature")


@admin.register(Circuit)
class CircuitAdmin(admin.ModelAdmin):
    list_display = ("code", "document", "initiateur", "service", "urgence", "cree_le", "termine_le")
    search_fields = ("code", "document__reference", "document__titre")
    list_filter = ("urgence", "service")
    readonly_fields = ("code", "empreinte")
    inlines = [EtapeInline]
