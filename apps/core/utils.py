import hashlib
import secrets

from django.utils import timezone

from .models import Compteur, JournalAudit

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O ni 1/I pour éviter les confusions à la lecture


def code_verification() -> str:
    """Code aléatoire et non devinable du type MSP-K7QD-2MXA."""
    a = "".join(secrets.choice(ALPHABET) for _ in range(4))
    b = "".join(secrets.choice(ALPHABET) for _ in range(4))
    return f"MSP-{a}-{b}"


def sha256_fichier(fichier) -> str:
    h = hashlib.sha256()
    fichier.seek(0)
    for bloc in iter(lambda: fichier.read(1024 * 1024), b""):
        h.update(bloc)
    fichier.seek(0)
    return h.hexdigest()


def reference(prefixe: str) -> str:
    """Référence séquentielle : MSP/GEC/2026/0001."""
    annee = timezone.localdate().year
    n = Compteur.suivant(prefixe, annee)
    return f"MSP/{prefixe}/{annee}/{n:04d}"


def ip_client(request):
    if request is None:
        return None
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or None


def auditer(request, action, objet="", utilisateur=None, **details):
    JournalAudit.objects.create(
        utilisateur=utilisateur or (request.user if request and request.user.is_authenticated else None),
        action=action,
        objet=str(objet)[:255],
        adresse_ip=ip_client(request),
        details=details,
    )


def taille_lisible(octets: int) -> str:
    if octets >= 1024 * 1024:
        return f"{octets / 1048576:.1f} Mo".replace(".", ",")
    return f"{max(1, round(octets / 1024))} Ko"


def type_fichier(nom: str) -> str:
    ext = nom.rsplit(".", 1)[-1].upper() if "." in nom else ""
    if ext in {"PDF", "DOCX", "XLSX", "PPTX"}:
        return ext
    if ext in {"PNG", "JPG", "JPEG"}:
        return "IMG"
    return "AUTRE"
