from rest_framework import permissions

from . import droits


class DroitModule(permissions.BasePermission):
    """
    Contrôle d'accès par module.
    La vue déclare `module` et, si besoin, `niveaux_actions = {"nom_action": niveau}`.
    Lecture = niveau 1, écriture = niveau 2 par défaut.
    """

    message = "Votre profil n'a pas accès à cette opération."

    def has_permission(self, request, view):
        module = getattr(view, "module", None)
        if module is None:
            return request.user and request.user.is_authenticated
        action = getattr(view, "action", None)
        requis = getattr(view, "niveaux_actions", {}).get(action)
        if requis is None:
            requis = droits.LECTURE if request.method in permissions.SAFE_METHODS else droits.ECRITURE
        return droits.peut(request.user, module, requis)


class PorteeQuerysetMixin:
    """Limite le queryset d'un ViewSet à la portée de l'utilisateur (soi / service / tous)."""

    module = None
    champ_service = None
    champ_proprietaire = None

    def filtrer_portee(self, qs):
        return qs.filter(
            droits.filtre_portee(self.request.user, self.module, self.champ_service, self.champ_proprietaire)
        )

    def get_queryset(self):
        return self.filtrer_portee(super().get_queryset())
