"""
Client minimal de l'API REST publique d'Alfresco Content Services (v1), authentification Basic.

Documentation : https://docs.alfresco.com/content-services/latest/develop/rest-api-guide/
"""
import base64
import json
import unicodedata
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.conf import settings

API = "/alfresco/api/-default-/public/alfresco/versions/1"


class ErreurAlfresco(Exception):
    def __init__(self, message, statut=None):
        super().__init__(message)
        self.statut = statut


class Client:
    def __init__(self, url=None, utilisateur=None, mot_de_passe=None, delai=None):
        self.url = (url or settings.ALFRESCO_URL).rstrip("/")
        self.utilisateur = utilisateur or settings.ALFRESCO_UTILISATEUR
        self.mot_de_passe = mot_de_passe or settings.ALFRESCO_MOT_DE_PASSE
        self.delai = delai or settings.ALFRESCO_DELAI

    def _entetes(self):
        jeton = base64.b64encode(f"{self.utilisateur}:{self.mot_de_passe}".encode()).decode()
        return {"Authorization": f"Basic {jeton}", "Accept": "application/json"}

    def requete(self, methode, chemin, json_corps=None, corps=None, type_contenu=None, params=None, racine=API):
        url = self.url + racine + chemin + (("?" + urlencode(params)) if params else "")
        entetes = self._entetes()
        if json_corps is not None:
            corps, type_contenu = json.dumps(json_corps).encode(), "application/json"
        if type_contenu:
            entetes["Content-Type"] = type_contenu
        try:
            with urlopen(Request(url, data=corps, headers=entetes, method=methode), timeout=self.delai) as r:
                brut = r.read()
        except HTTPError as e:
            try:
                err = json.loads(e.read() or b"{}").get("error", {})
                detail = err.get("briefSummary") or err.get("errorKey") or e.reason
            except ValueError:
                detail = e.reason
            if e.code == 401:
                detail = "identifiant ou mot de passe du compte de service refusé"
            raise ErreurAlfresco(f"Alfresco a répondu {e.code} : {detail}", e.code) from None
        except (URLError, TimeoutError, OSError) as e:
            raise ErreurAlfresco(f"Serveur Alfresco injoignable ({self.url}) : {getattr(e, 'reason', e)}") from None
        return json.loads(brut) if brut else {}

    # --- Informations --------------------------------------------------------
    def version(self):
        """Version du serveur ; vérifie aussi l'identifiant et le mot de passe."""
        d = self.requete("GET", "/alfresco/api/discovery", racine="")
        v = d.get("entry", {}).get("repository", {})
        return f"{v.get('edition', 'Alfresco')} {v.get('version', {}).get('display', '')}".strip()

    # --- Site et bibliothèque ------------------------------------------------
    def bibliotheque(self, site, titre):
        """Identifiant de la bibliothèque (documentLibrary) du site, créé s'il n'existe pas (site privé)."""
        try:
            self.requete("GET", f"/sites/{quote(site)}")
        except ErreurAlfresco as e:
            if e.statut != 404:
                raise
            self.requete("POST", "/sites", {"id": site, "title": titre, "visibility": "PRIVATE",
                                            "description": "Documents signés dans l'ERP MSP, déposés automatiquement."})
        return self.requete("GET", f"/sites/{quote(site)}/containers/documentLibrary")["entry"]["id"]

    # --- Dossiers et dépôt ------------------------------------------------------
    def dossier(self, parent, chemin):
        """Identifiant du dossier parent/chemin (« Service/2026 »), créé avec ses dossiers intermédiaires s'il manque.
        Les noms passent en JSON (UTF-8) : les accents sont conservés quel que soit le réglage du serveur."""
        if not chemin:
            return parent
        try:
            return self.requete("GET", f"/nodes/{parent}", params={"relativePath": chemin})["entry"]["id"]
        except ErreurAlfresco as e:
            if e.statut != 404:
                raise
        *avant, dernier = chemin.split("/")
        corps = {"name": dernier, "nodeType": "cm:folder"}
        if avant:
            corps["relativePath"] = "/".join(avant)
        try:
            return self.requete("POST", f"/nodes/{parent}/children", corps)["entry"]["id"]
        except ErreurAlfresco as e:
            if e.statut != 409:  # créé entre-temps par un autre dépôt
                raise
            return self.requete("GET", f"/nodes/{parent}", params={"relativePath": chemin})["entry"]["id"]

    def deposer(self, dossier, nom, contenu, proprietes=None):
        """Dépose un PDF dans le dossier, puis fixe son nom définitif et ses propriétés (titre, description).
        Le fichier est d'abord envoyé sous un nom sans accents, renommé ensuite en JSON. Renvoie l'entrée du nœud."""
        nom_envoi = _ascii(nom)
        limite = uuid.uuid4().hex
        corps = (f'--{limite}\r\nContent-Disposition: form-data; name="name"\r\n\r\n{nom_envoi}\r\n'
                 f'--{limite}\r\nContent-Disposition: form-data; name="nodeType"\r\n\r\ncm:content\r\n'
                 f'--{limite}\r\nContent-Disposition: form-data; name="autoRename"\r\n\r\ntrue\r\n'
                 f'--{limite}\r\nContent-Disposition: form-data; name="filedata"; filename="{nom_envoi}"\r\n'
                 f"Content-Type: application/pdf\r\n\r\n").encode() + contenu + f"\r\n--{limite}--\r\n".encode()
        entree = self.requete("POST", f"/nodes/{dossier}/children", corps=corps,
                              type_contenu=f"multipart/form-data; boundary={limite}")["entry"]
        modif = {"properties": {k: v for k, v in (proprietes or {}).items() if v}}
        if entree.get("name") != nom:
            modif["name"] = nom
        try:
            return self.requete("PUT", f"/nodes/{entree['id']}", modif, params={"include": "path"})["entry"]
        except ErreurAlfresco as e:
            if e.statut != 409 or "name" not in modif:  # 409 : un document porte déjà ce nom, on garde le nom envoyé
                raise
            modif.pop("name")
            return self.requete("PUT", f"/nodes/{entree['id']}", modif, params={"include": "path"})["entry"]

    def etiqueter(self, noeud, etiquettes):
        self.requete("POST", f"/nodes/{noeud}/tags", [{"tag": t} for t in etiquettes])

    # --- Comptes utilisateurs (le compte de service doit être administrateur Alfresco) ---------------
    def personne(self, identifiant):
        """La fiche d'un compte Alfresco ; lève ErreurAlfresco 404 s'il n'existe pas."""
        return self.requete("GET", f"/people/{quote(identifiant)}")["entry"]

    def creer_personne(self, identifiant, prenom, nom, email, mot_de_passe):
        return self.requete("POST", "/people", {"id": identifiant, "firstName": prenom or identifiant,
                                                "lastName": nom or " ", "email": email or "",
                                                "password": mot_de_passe, "enabled": True})["entry"]

    def definir_mot_de_passe(self, identifiant, mot_de_passe):
        self.requete("PUT", f"/people/{quote(identifiant)}", {"password": mot_de_passe})

    def est_membre(self, site, identifiant):
        try:
            self.requete("GET", f"/sites/{quote(site)}/members/{quote(identifiant)}")
            return True
        except ErreurAlfresco as e:
            if e.statut == 404:
                return False
            raise

    def ajouter_membre(self, site, identifiant, role="SiteConsumer"):
        self.requete("POST", f"/sites/{quote(site)}/members", {"id": identifiant, "role": role})

    def ticket(self, identifiant, mot_de_passe):
        """Ouvre une session pour ce compte et renvoie le ticket (authentification par mot de passe,
        sans passer par le compte de service)."""
        url = self.url + "/alfresco/api/-default-/public/authentication/versions/1/tickets"
        corps = json.dumps({"userId": identifiant, "password": mot_de_passe}).encode()
        try:
            with urlopen(Request(url, data=corps, headers={"Content-Type": "application/json",
                                                           "Accept": "application/json"}, method="POST"),
                         timeout=self.delai) as r:
                return json.loads(r.read())["entry"]["id"]
        except HTTPError as e:
            if e.code in (401, 403):
                raise ErreurAlfresco("mot de passe du compte refusé", e.code) from None
            raise ErreurAlfresco(f"Alfresco a répondu {e.code} à l'ouverture de session", e.code) from None
        except (URLError, TimeoutError, OSError) as e:
            raise ErreurAlfresco(f"Serveur Alfresco injoignable ({self.url}) : {getattr(e, 'reason', e)}") from None


def _ascii(texte):
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return t.replace('"', "'") or "document.pdf"
