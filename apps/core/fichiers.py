from urllib.parse import quote

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse


def servir_fichier(champ, nom_telechargement, content_type=None):
    """
    Sert un fichier après contrôle des droits.
    En production derrière Nginx (USE_X_ACCEL_REDIRECT=True), Django renvoie seulement
    l'en-tête X-Accel-Redirect et Nginx transmet le fichier depuis un emplacement interne.
    """
    if not champ:
        raise Http404("Fichier absent.")
    disposition = f"attachment; filename*=UTF-8''{quote(nom_telechargement)}"
    if settings.USE_X_ACCEL_REDIRECT:
        rep = HttpResponse()
        rep["X-Accel-Redirect"] = "/fichiers-proteges/" + champ.name
        rep["Content-Type"] = content_type or ""
        rep["Content-Disposition"] = disposition
        return rep
    try:
        f = champ.open("rb")
    except FileNotFoundError:
        raise Http404("Fichier introuvable sur le serveur.")
    rep = FileResponse(f, as_attachment=True, filename=nom_telechargement)
    if content_type:
        rep["Content-Type"] = content_type
    return rep
