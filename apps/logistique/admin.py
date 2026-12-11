from django.contrib import admin

from .models import Article, DemandeMateriel, Mouvement


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("code", "designation", "categorie", "quantite", "seuil", "magasin")
    search_fields = ("code", "designation")


@admin.register(Mouvement)
class MouvementAdmin(admin.ModelAdmin):
    list_display = ("date", "article", "sens", "quantite", "origine_destination", "auteur")

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register(DemandeMateriel)
