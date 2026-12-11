from django.db import transaction

from apps.core.exceptions import ErreurMetier

from .models import Article, Mouvement


@transaction.atomic
def mouvementer(article, sens, quantite, origine, auteur):
    """Entrée ou sortie de stock, verrouillée pour éviter les stocks négatifs en cas d'accès simultanés."""
    if sens not in ("entree", "sortie"):
        raise ErreurMetier("Le sens doit être « entree » ou « sortie ».")
    if quantite <= 0:
        raise ErreurMetier("La quantité doit être positive.")
    a = Article.objects.select_for_update().get(pk=article.pk)
    if sens == "sortie" and quantite > a.quantite:
        raise ErreurMetier(f"Stock insuffisant : {a.quantite} {a.unite} disponible(s).", code="stock_insuffisant")
    avant = a.quantite
    a.quantite += quantite if sens == "entree" else -quantite
    a.save(update_fields=["quantite"])
    if a.seuil and a.quantite < a.seuil <= avant:  # vient de passer sous le seuil
        from apps.notifications.alertes import stock_bas

        transaction.on_commit(lambda: stock_bas(Article.objects.get(pk=a.pk)))
    return Mouvement.objects.create(article=a, sens=sens, quantite=quantite, origine_destination=origine, auteur=auteur)
