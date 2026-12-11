"""
Paramètres techniques modifiables dans l'application par le super utilisateur.

Chaque paramètre a une valeur par défaut dans le fichier .env (settings). Une valeur enregistrée
dans l'application (modèle Parametre) la remplace ; la supprimer rétablit celle du fichier .env.
"""
import time

from django.conf import settings

PARAMETRES = {
    "NOTIFICATIONS_APP": {"type": "bool", "libelle": "Notifications dans l'application (cloche)", "groupe": "Notifications"},
    "NOTIFICATIONS_EMAIL": {"type": "bool", "libelle": "Notifications par e-mail", "groupe": "Notifications"},
    "ALFRESCO_ARCHIVAGE": {"type": "bool", "libelle": "Archivage automatique des documents signés dans la GED MSP (Alfresco)", "groupe": "GED MSP"},
    "RH_AGE_RETRAITE": {"type": "int", "min": 50, "max": 75, "libelle": "Âge de départ à la retraite (ans)", "groupe": "Ressources humaines"},
    "RH_JOURS_CONGE_ANNUEL": {"type": "int", "min": 0, "max": 60, "libelle": "Jours de congé annuel", "groupe": "Ressources humaines"},
    "RH_ALERTE_CONTRAT_JOURS": {"type": "int", "min": 1, "max": 365, "libelle": "Alerte avant la fin d'un contrat (jours)",
                                "groupe": "Ressources humaines"},
}

_CACHE = {"t": 0.0, "v": {}}
_DUREE = 30  # secondes


def invalider():
    _CACHE["t"] = 0.0


def _enregistres():
    if time.monotonic() - _CACHE["t"] > _DUREE:
        from .models import Parametre

        try:
            _CACHE["v"] = dict(Parametre.objects.values_list("cle", "valeur"))
        except Exception:  # table pas encore créée (avant la migration)
            _CACHE["v"] = {}
        _CACHE["t"] = time.monotonic()
    return _CACHE["v"]


def convertir(cle, brut):
    """Convertit et contrôle une valeur ; lève ValueError avec un message lisible si elle est invalide."""
    p = PARAMETRES[cle]
    if p["type"] == "bool":
        if isinstance(brut, bool):
            return brut
        if str(brut).lower() in ("1", "true", "oui", "on"):
            return True
        if str(brut).lower() in ("0", "false", "non", "off"):
            return False
        raise ValueError(f"{p['libelle']} : oui ou non attendu.")
    try:
        v = int(brut)
    except (TypeError, ValueError):
        raise ValueError(f"{p['libelle']} : nombre entier attendu.")
    if not p["min"] <= v <= p["max"]:
        raise ValueError(f"{p['libelle']} : entre {p['min']} et {p['max']}.")
    return v


def valeur(cle):
    brut = _enregistres().get(cle)
    if brut is None:
        return getattr(settings, cle)
    try:
        return convertir(cle, brut)
    except ValueError:
        return getattr(settings, cle)


def tous():
    """Liste pour l'écran technique : valeur appliquée, valeur du fichier .env, modifiée ou non."""
    enr = _enregistres()
    return [{"cle": k, **p, "valeur": valeur(k), "defaut": getattr(settings, k), "modifie": k in enr} for k, p in PARAMETRES.items()]
