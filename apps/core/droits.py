"""
Moteur de droits de l'ERP MSP.

Chaque utilisateur a un RÔLE et un SERVICE. Pour chaque module, le rôle donne
un NIVEAU (0 aucun accès, 1 lecture, 2 écriture, 3 validation) et une PORTÉE :
  - "soi"     : uniquement ses propres données
  - "service" : les données de son service
  - "tous"    : tous les services
Certains services métier (DRH, Direction de la Logistique) ont des droits
étendus sur leur domaine pour tout le ministère.

Cette matrice est la même que celle du prototype front-end.
"""
from django.db.models import Q

AUCUN, LECTURE, ECRITURE, VALIDATION = 0, 1, 2, 3
NIVEAUX = {AUCUN: "Aucun accès", LECTURE: "Lecture", ECRITURE: "Écriture", VALIDATION: "Validation"}
PORTEES = {"soi": "Ses données", "service": "Son service", "tous": "Tous les services"}

MODULES = [
    "gec", "parapheur", "dossiers", "verification", "rh", "logistique", "parc",
    "taches", "agenda", "messagerie", "reunions", "utilisateurs", "technique", "statistiques",
]

ROLES = {
    "dg": "Direction générale",
    "directeur": "Directeur / chef de service",
    "gestionnaire": "Gestionnaire",
    "agent": "Agent",
    "admin": "Super administrateur",
    "super": "Super utilisateur",
}

_COLLAB = {"agenda": (2, "soi"), "messagerie": (2, "soi"), "reunions": (2, "soi"), "verification": (1, "tous")}

BASE = {
    "dg": {"gec": (3, "tous"), "parapheur": (3, "tous"), "dossiers": (3, "tous"), "rh": (1, "tous"),
           "logistique": (1, "tous"), "parc": (1, "tous"), "taches": (3, "tous"), "utilisateurs": (0, "soi"),
           "statistiques": (1, "tous"), **_COLLAB},
    "directeur": {"gec": (3, "service"), "parapheur": (3, "service"), "dossiers": (2, "service"), "rh": (1, "service"),
                  "logistique": (2, "soi"), "parc": (2, "service"), "taches": (3, "service"), "utilisateurs": (0, "soi"),
                  "statistiques": (1, "service"), **_COLLAB},
    "gestionnaire": {"gec": (2, "service"), "parapheur": (2, "service"), "dossiers": (2, "soi"), "rh": (1, "soi"),
                     "logistique": (2, "soi"), "parc": (0, "soi"), "taches": (2, "service"), "utilisateurs": (0, "soi"), **_COLLAB},
    "agent": {"gec": (1, "service"), "parapheur": (1, "soi"), "dossiers": (2, "soi"), "rh": (1, "soi"),
              "logistique": (2, "soi"), "parc": (0, "soi"), "taches": (2, "soi"), "utilisateurs": (0, "soi"), **_COLLAB},
    # L'administrateur gère les comptes mais n'a pas accès aux données métier des autres services.
    "admin": {"gec": (1, "service"), "parapheur": (1, "soi"), "dossiers": (2, "soi"), "rh": (1, "soi"),
              "logistique": (2, "soi"), "parc": (0, "soi"), "taches": (2, "soi"), "utilisateurs": (3, "tous"),
              "statistiques": (1, "tous"), **_COLLAB},
    # Le super utilisateur (équipe technique) : comptes et droits, paramètres techniques,
    # et lecture de toutes les données métier pour le support. Il ne valide ni ne signe rien.
    "super": {"gec": (1, "tous"), "parapheur": (1, "tous"), "dossiers": (1, "tous"), "rh": (1, "tous"),
              "logistique": (1, "tous"), "parc": (1, "tous"), "taches": (1, "tous"), "utilisateurs": (3, "tous"),
              "technique": (3, "tous"), "statistiques": (1, "tous"), **_COLLAB},
}

# Droits étendus des services métier, par code de service
SPECIAL = {
    "DRH": {"rh": {"directeur": (3, "tous"), "gestionnaire": (2, "tous"), "agent": (1, "service")}},
    "DL": {
        "logistique": {"directeur": (3, "tous"), "gestionnaire": (2, "tous"), "agent": (1, "tous")},
        "parc": {"directeur": (3, "tous"), "gestionnaire": (2, "tous"), "agent": (1, "tous")},
    },
}


# Les comptes et droits, et les paramètres techniques, suivent toujours le rôle :
# super administrateur et super utilisateur pour les comptes, super utilisateur seul pour la technique.
NON_PERSONNALISABLES = {"utilisateurs", "technique"}
GESTION_COMPTES = {"admin", "super"}


def personnalises(utilisateur):
    """Droits personnalisés de l'utilisateur {module: (niveau, portée)}, lus une fois par requête."""
    cache = getattr(utilisateur, "_droits_perso", None)
    if cache is None:
        from apps.core.models import DroitPersonnalise

        cache = {d.module: (d.niveau, d.portee) for d in DroitPersonnalise.objects.filter(utilisateur_id=utilisateur.pk)}
        utilisateur._droits_perso = cache
    return cache


def droit_du_role(utilisateur, module):
    """(niveau, portée) donnés par le rôle et le service, sans personnalisation."""
    niveau, portee = BASE.get(utilisateur.role, BASE["agent"]).get(module, (AUCUN, "soi"))
    code = utilisateur.service.code if utilisateur.service_id else None
    special = SPECIAL.get(code, {}).get(module, {}).get(utilisateur.role)
    if special and special[0] >= niveau:
        niveau, portee = special
    return niveau, portee


def droit(utilisateur, module):
    """Renvoie (niveau, portée) de l'utilisateur sur un module."""
    if not utilisateur or not utilisateur.is_authenticated or not utilisateur.is_active:
        return AUCUN, "soi"
    if module not in NON_PERSONNALISABLES:
        perso = personnalises(utilisateur).get(module)
        if perso:
            return perso
    return droit_du_role(utilisateur, module)


def peut(utilisateur, module, niveau_requis=LECTURE):
    return droit(utilisateur, module)[0] >= niveau_requis


def dans_portee(utilisateur, module, service_id=None, proprietaire_id=None):
    niveau, portee = droit(utilisateur, module)
    if niveau == AUCUN:
        return False
    if portee == "tous":
        return True
    if portee == "service" and service_id is not None and service_id == utilisateur.service_id:
        return True
    return proprietaire_id is not None and proprietaire_id == utilisateur.pk


def filtre_portee(utilisateur, module, champ_service=None, champ_proprietaire=None):
    """Construit un filtre Q limitant un queryset à la portée de l'utilisateur."""
    niveau, portee = droit(utilisateur, module)
    if niveau == AUCUN:
        return Q(pk__in=[])
    if portee == "tous":
        # Q(pk__isnull=False) et non Q() : un Q() vide disparaît quand on le combine avec | (Q() | X == X)
        return Q(pk__isnull=False)
    q = Q(pk__in=[])
    if portee == "service" and champ_service:
        q |= Q(**{champ_service: utilisateur.service_id})
    if champ_proprietaire:
        q |= Q(**{champ_proprietaire: utilisateur.pk})
    return q


def matrice(utilisateur):
    """Droits effectifs, pour l'affichage côté front-end."""
    out = {}
    for m in MODULES:
        n, p = droit(utilisateur, m)
        dn, dp = droit_du_role(utilisateur, m) if utilisateur.is_active else (AUCUN, "soi")
        out[m] = {"niveau": n, "niveau_libelle": NIVEAUX[n], "portee": p, "portee_libelle": PORTEES[p],
                  "personnalise": m in personnalises(utilisateur) and m not in NON_PERSONNALISABLES,
                  "modifiable": m not in NON_PERSONNALISABLES, "niveau_role": dn, "portee_role": dp}
    return out
