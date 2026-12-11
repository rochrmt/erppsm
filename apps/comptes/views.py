from django.utils import timezone
from rest_framework import decorators, mixins, response, status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.core import droits
from apps.core.permissions import DroitModule
from apps.core.utils import auditer
from apps.core.exceptions import ErreurMetier
from apps.notifications.services import notifier

from apps.core.models import DroitPersonnalise

from .models import Utilisateur
from .serializers import (
    ChangementMotDePasseSerializer, CodeSignatureSerializer, ConnexionSerializer, MoiSerializer,
    SignatureImageSerializer, UtilisateurAdminSerializer, UtilisateurCourtSerializer,
)


class ConnexionView(TokenObtainPairView):
    """Connexion : renvoie les jetons JWT et le profil avec ses droits."""

    serializer_class = ConnexionSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "connexion"

    def post(self, request, *args, **kwargs):
        rep = super().post(request, *args, **kwargs)
        if rep.status_code == 200:
            user = Utilisateur.objects.get(pk=rep.data["utilisateur"]["id"])
            auditer(request, "Connexion", user.username, utilisateur=user)
        else:
            auditer(request, "Échec de connexion", request.data.get("username", ""))
        return rep


class MoiViewSet(viewsets.GenericViewSet):
    """Profil de l'utilisateur connecté, signature enregistrée et code de signature."""

    permission_classes = [IsAuthenticated]
    serializer_class = MoiSerializer

    def list(self, request):
        return response.Response(MoiSerializer(request.user).data)

    @decorators.action(detail=False, methods=["get", "post", "delete"], url_path="signature")
    def signature(self, request):
        user = request.user
        if request.method == "GET":
            from apps.core.fichiers import servir_fichier

            return servir_fichier(user.signature_image, "signature.png", "image/png")
        if request.method == "DELETE":
            user.signature_image.delete(save=True)
            auditer(request, "Suppression de la signature enregistrée", user.username)
            return response.Response(status=status.HTTP_204_NO_CONTENT)
        s = SignatureImageSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if user.signature_image:
            user.signature_image.delete(save=False)
        user.signature_image.save(f"{user.pk}.png", s.validated_data["image"], save=True)
        auditer(request, "Signature enregistrée", user.username)
        return response.Response(MoiSerializer(user).data)

    @decorators.action(detail=False, methods=["patch"], url_path="preferences")
    def preferences(self, request):
        """Préférences personnelles. L'adresse e-mail n'est modifiable que par le super administrateur."""
        if "email" in request.data:
            raise ErreurMetier("Votre adresse e-mail est gérée par le super administrateur.", statut=status.HTTP_403_FORBIDDEN)
        if "notifications_email" in request.data:
            v = request.data["notifications_email"]
            request.user.notifications_email = v in (True, "true", "1", 1, "on")
            request.user.save(update_fields=["notifications_email"])
        return response.Response(MoiSerializer(request.user).data)

    @decorators.action(detail=False, methods=["post"], url_path="code-signature")
    def code_signature(self, request):
        s = CodeSignatureSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        request.user.definir_code_signature(s.validated_data["code"])
        request.user.save(update_fields=["code_signature"])
        auditer(request, "Code de signature défini", request.user.username)
        return response.Response({"detail": "Code de signature enregistré."})

    @decorators.action(detail=False, methods=["post"], url_path="mot-de-passe")
    def mot_de_passe(self, request):
        s = ChangementMotDePasseSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        request.user.set_password(s.validated_data["nouveau"])
        request.user.save()
        auditer(request, "Changement de mot de passe", request.user.username)
        return response.Response({"detail": "Mot de passe modifié."})


class AnnuaireViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Annuaire des comptes actifs (pour choisir un destinataire, un signataire, un invité)."""

    queryset = Utilisateur.objects.filter(is_active=True).select_related("service")
    serializer_class = UtilisateurCourtSerializer
    pagination_class = None
    search_fields = ["nom_affiche", "first_name", "last_name", "username"]
    filterset_fields = ["service", "role"]


# Objets effacés avec le compte sans perte d'historique : droits personnalisés, notifications, jetons de connexion.
_EFFACABLES = {"comptes.utilisateur", "core.droitpersonnalise", "notifications.notification", "notifications.mailenattente",
               "token_blacklist.outstandingtoken", "token_blacklist.blacklistedtoken", "comptes.utilisateur_groups",
               "comptes.utilisateur_user_permissions"}


def _sans_historique(u):
    """Vrai si effacer le compte n'emporte ni ne bloque aucune donnée métier."""
    from django.db import router
    from django.db.models.deletion import Collector, ProtectedError, RestrictedError

    c = Collector(using=router.db_for_write(Utilisateur))
    try:
        c.collect([u])
    except (ProtectedError, RestrictedError):
        return False
    modeles = {m._meta.label_lower for m, objets in c.data.items() if objets}
    modeles |= {qs.model._meta.label_lower for qs in c.fast_deletes if qs.exists()}
    return modeles <= _EFFACABLES


class UtilisateurAdminViewSet(viewsets.ModelViewSet):
    """Administration des comptes et des rôles (administrateur système uniquement)."""

    queryset = Utilisateur.objects.select_related("service").order_by("service__nom", "last_name")
    serializer_class = UtilisateurAdminSerializer
    permission_classes = [DroitModule]
    module = "utilisateurs"
    niveaux_actions = {a: droits.VALIDATION for a in ["list", "retrieve", "create", "update", "partial_update", "destroy", "droits", "tester_email"]}
    filterset_fields = ["service", "role", "is_active"]
    search_fields = ["username", "nom_affiche", "first_name", "last_name"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list" and self.request.query_params.get("supprimes") != "1":
            qs = qs.filter(supprime_le__isnull=True)
        return qs

    def destroy(self, request, *args, **kwargs):
        """
        Suppression d'un compte. Sans historique (aucun document, visa, signature, congé, mouvement…), le compte est
        effacé. Sinon il est retiré des listes et ne peut plus se connecter : son nom reste sur les documents qu'il
        a déposés, visés ou signés, comme l'exige la traçabilité.
        """
        u = self.get_object()
        moi = request.user
        if u.pk == moi.pk:
            raise ErreurMetier("Vous ne pouvez pas supprimer votre propre compte.")
        if u.role == "super" and moi.role != "super":
            raise ErreurMetier("Seul un super utilisateur peut supprimer un super utilisateur.", statut=status.HTTP_403_FORBIDDEN)
        if u.role == "admin" and u.is_active and not Utilisateur.objects.filter(
                role="admin", is_active=True, supprime_le__isnull=True).exclude(pk=u.pk).exists():
            raise ErreurMetier("Il faut au moins un super administrateur actif.")
        nom, ident = u.nom_complet, u.username
        if _sans_historique(u):
            u.delete()
            auditer(request, "Suppression de compte", ident, definitive=True, nom=nom)
            return response.Response({"detail": f"Compte de {nom} supprimé.", "definitive": True})
        u.is_active = False
        u.supprime_le = timezone.now()
        u.save(update_fields=["is_active", "supprime_le"])
        auditer(request, "Suppression de compte", ident, definitive=False, nom=nom)
        return response.Response({"detail": f"Compte de {nom} supprimé. Son nom reste sur les documents déposés, visés ou "
                                            f"signés avec ce compte.", "definitive": False})

    def perform_create(self, serializer):
        u = serializer.save()
        auditer(self.request, "Création de compte", f"{u.username} ({u.get_role_display()})")
        notifier([u], "compte", "Votre compte ERP MSP est ouvert", [
            f"Bonjour {u.nom_complet},",
            f"L'administration de l'ERP vous a ouvert un compte dans l'ERP du Ministère de la Santé et de la Population "
            f"({u.get_role_display()}{', ' + u.service.nom if u.service_id else ''}).",
            f"Votre identifiant : {u.username}",
            "Votre mot de passe initial vous est remis par l'administration de l'ERP. Changez-le dès votre première connexion "
            "(menu « Mon profil »), puis définissez votre code de signature.",
        ], bouton="Se connecter")

    @decorators.action(detail=False, methods=["post"], url_path="tester-email")
    def tester_email(self, request):
        """Envoie un e-mail d'essai à l'adresse du compte connecté, et l'envoie tout de suite."""
        from apps.notifications.services import envoyer_essai

        return response.Response({"detail": envoyer_essai(request.user)})

    def perform_update(self, serializer):
        avant = {k: getattr(serializer.instance, k) for k in ("role", "service_id", "is_active", "fonction")}
        u = serializer.save()
        if u.is_active and u.supprime_le:  # réactiver un compte supprimé le rétablit
            u.supprime_le = None
            u.save(update_fields=["supprime_le"])
        apres = {k: getattr(u, k) for k in avant}
        modifs = {k: [avant[k], apres[k]] for k in avant if avant[k] != apres[k]}
        auditer(self.request, "Modification des droits", u.username, modifications=modifs)

    @decorators.action(detail=True, methods=["get", "put"])
    def droits(self, request, pk=None):
        """
        GET : droits effectifs du compte, module par module (avec ceux que donne son rôle).
        PUT : {"modules": {"gec": {"niveau": 2, "portee": "tous"}, "rh": null}} fixe ou retire des droits personnalisés.
        Réservé au super administrateur et au super utilisateur ; seul un super utilisateur touche aux droits d'un autre.
        """
        u = self.get_object()
        if request.method == "PUT":
            if request.user.role not in droits.GESTION_COMPTES:
                raise ErreurMetier("Seuls le super administrateur et le super utilisateur peuvent modifier les droits.",
                                   statut=status.HTTP_403_FORBIDDEN)
            if u.role == "super" and request.user.role != "super":
                raise ErreurMetier("Seul un super utilisateur peut modifier les droits d'un super utilisateur.",
                                   statut=status.HTTP_403_FORBIDDEN)
            modules = request.data.get("modules")
            if not isinstance(modules, dict) or not modules:
                raise ErreurMetier("Indiquez les modules à modifier.")
            changes = []
            for m, v in modules.items():
                if m not in droits.MODULES:
                    raise ErreurMetier(f"Module inconnu : {m}.")
                if m in droits.NON_PERSONNALISABLES:
                    raise ErreurMetier("Les comptes, les droits et les paramètres techniques dépendent du rôle "
                                       "(super administrateur ou super utilisateur) : changez le rôle.")
                if v is None:
                    if DroitPersonnalise.objects.filter(utilisateur=u, module=m).delete()[0]:
                        changes.append(f"{m} : droits du rôle rétablis")
                    continue
                try:
                    niveau, portee = int(v.get("niveau")), v.get("portee")
                except (TypeError, ValueError, AttributeError):
                    raise ErreurMetier(f"Niveau invalide pour {m}.")
                if niveau not in droits.NIVEAUX or portee not in droits.PORTEES:
                    raise ErreurMetier(f"Niveau ou portée invalide pour {m}.")
                if (niveau, portee) == droits.droit_du_role(u, m):
                    DroitPersonnalise.objects.filter(utilisateur=u, module=m).delete()
                else:
                    DroitPersonnalise.objects.update_or_create(utilisateur=u, module=m, defaults={
                        "niveau": niveau, "portee": portee, "modifie_par": request.user})
                changes.append(f"{m} : {droits.NIVEAUX[niveau]} / {droits.PORTEES[portee]}")
            u._droits_perso = None
            if changes:
                auditer(request, "Modification des droits", u.username, modifications=changes)
        return response.Response(droits.matrice(u))

    @decorators.action(detail=False, methods=["get"], url_path="matrice")
    def matrice_roles(self, request):
        """Matrice des droits par rôle et droits étendus par service."""
        return response.Response({
            "roles": droits.ROLES, "niveaux": droits.NIVEAUX, "portees": droits.PORTEES,
            "base": {r: {m: list(v) for m, v in mods.items()} for r, mods in droits.BASE.items()},
            "special": {s: {m: {r: list(v) for r, v in rs.items()} for m, rs in mods.items()} for s, mods in droits.SPECIAL.items()},
        })
