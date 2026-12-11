"""Archivage des documents signés dans Alfresco, contre un faux serveur Alfresco (API REST v1)."""
import json
import os
import re
import shutil
import tempfile
import threading
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote_plus
from unittest import mock

from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.alfresco import services
from apps.alfresco.models import ArchiveAlfresco
from apps.comptes.models import Utilisateur
from apps.core import parametres
from apps.core.models import JournalAudit
from apps.gec.models import Document
from apps.parapheur.models import Circuit
from apps.parapheur.services import creer_circuit

MEDIA = tempfile.mkdtemp()
API = "/alfresco/api/-default-/public/alfresco/versions/1"


class FauxAlfresco(BaseHTTPRequestHandler):
    """Répond comme Alfresco Content Services aux appels utilisés par l'ERP."""

    etat = {}

    def log_message(self, *a):
        pass

    def _repondre(self, code, corps=None):
        brut = json.dumps(corps or {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(brut)))
        self.end_headers()
        self.wfile.write(brut)

    def _auth_ok(self):
        if self.headers.get("Authorization") != "Basic c3ZjLWVycDpzZWNyZXQ=":  # svc-erp:secret
            self._repondre(401, {"error": {"statusCode": 401, "briefSummary": "Authentication failed"}})
            return False
        return True

    def do_GET(self):
        e = self.etat
        e["appels"].append(("GET", self.path))
        if not self._auth_ok():
            return
        if self.path == "/alfresco/api/discovery":
            return self._repondre(200, {"entry": {"repository": {"edition": "Community", "version": {"display": "7.4.2"}}}})
        if self.path == f"{API}/sites/erp-msp":
            return self._repondre(200, {"entry": {"id": "erp-msp"}}) if e["site"] else self._repondre(
                404, {"error": {"statusCode": 404, "briefSummary": "Site not found"}})
        if self.path.startswith(f"{API}/nodes/bib-0001?relativePath="):
            chemin = unquote_plus(self.path.split("relativePath=", 1)[1])
            if chemin in e["dossiers"]:
                return self._repondre(200, {"entry": {"id": e["dossiers"][chemin]}})
            return self._repondre(404, {"error": {"statusCode": 404, "briefSummary": "Path not found"}})
        if self.path == f"{API}/sites/erp-msp/containers/documentLibrary":
            return self._repondre(200, {"entry": {"id": "bib-0001", "folderId": "documentLibrary"}})
        self._repondre(404, {"error": {"statusCode": 404, "briefSummary": "Not found"}})

    def assertion(self, condition):
        if not condition:
            raise AssertionError("requête inattendue")

    def do_PUT(self):
        e = self.etat
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        e["appels"].append(("PUT", self.path))
        m = re.match(rf"{API}/nodes/(noeud-\d+)\?include=path$", self.path)
        if not (self._auth_ok() and m):
            return
        n = e["noeuds"][m.group(1)]
        n.update(name=corps.get("name", n["name"]), properties=corps["properties"])
        chemin = next(k for k, v in e["dossiers"].items() if v == n["parentId"])
        return self._repondre(200, {"entry": {"id": m.group(1), "parentId": n["parentId"], "name": n["name"],
                                              "properties": n["properties"],
                                              "path": {"name": "/Company Home/Sites/erp-msp/documentLibrary/" + chemin}}})

    def do_POST(self):
        e = self.etat
        corps = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        e["appels"].append(("POST", self.path))
        if not self._auth_ok():
            return
        if self.path == f"{API}/sites":
            e["site"] = json.loads(corps)
            return self._repondre(201, {"entry": {"id": e["site"]["id"]}})
        if self.path == f"{API}/nodes/bib-0001/children":
            d = json.loads(corps)  # création de dossier, en JSON
            self.assertion(d["nodeType"] == "cm:folder")
            chemin = "/".join(filter(None, [d.get("relativePath", ""), d["name"]]))
            e["dossiers"][chemin] = f"dossier-{len(e['dossiers']) + 1}"
            return self._repondre(201, {"entry": {"id": e["dossiers"][chemin], "name": d["name"]}})
        m = re.match(rf"{API}/nodes/(dossier-\d+)/children$", self.path)
        if m:
            msg = BytesParser(policy=HTTP).parsebytes(f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + corps)
            champs = {}
            for p in msg.iter_parts():
                nom = p.get_param("name", header="content-disposition")
                champs[nom] = p.get_payload(decode=True) if nom == "filedata" else p.get_content()
            e["depots"].append(champs)
            n = len(e["depots"])
            e["noeuds"][f"noeud-{n}"] = {"parentId": m.group(1), "name": champs["name"]}
            return self._repondre(201, {"entry": {"id": f"noeud-{n}", "parentId": m.group(1), "name": champs["name"]}})
        if re.match(rf"{API}/nodes/noeud-\d+/tags", self.path):
            e["etiquettes"].append(json.loads(corps))
            return self._repondre(201, {"list": {}})
        self._repondre(404, {"error": {"statusCode": 404, "briefSummary": "Not found"}})


@override_settings(MEDIA_ROOT=MEDIA, EMAIL_ENVOI_IMMEDIAT=False, ALFRESCO_UTILISATEUR="svc-erp", ALFRESCO_MOT_DE_PASSE="secret", ALFRESCO_SITE="erp-msp",
                   ALFRESCO_DOSSIER="", VERIFICATION_BASE_URL="https://erp.example.org/verifier/")
class AlfrescoTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxAlfresco)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.serveur.server_port}"
        cls.env = mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"})
        cls.env.start()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.env.stop()
        cls.serveur.shutdown()
        shutil.rmtree(MEDIA, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def setUp(self):
        FauxAlfresco.etat = {"site": None, "appels": [], "depots": [], "etiquettes": [], "dossiers": {}, "noeuds": {}}
        services._bibliotheque.clear()
        parametres.invalider()
        self.reglages = override_settings(ALFRESCO_URL=self.url, ALFRESCO_WORKSPACE_URL="https://ged-msp.com/")
        self.reglages.enable()
        # Le dépôt part normalement dans un fil d'exécution : ici, tout de suite, dans la même transaction
        self.fond = mock.patch.object(services, "lancer_en_fond", side_effect=lambda: services.archiver_en_attente())
        self.fond.start()

    def tearDown(self):
        self.fond.stop()
        self.reglages.disable()

    @staticmethod
    def trace():
        import base64
        import io

        from PIL import Image, ImageDraw

        im = Image.new("RGBA", (200, 80), (255, 255, 255, 0))
        ImageDraw.Draw(im).line([(10, 60), (80, 20), (190, 50)], fill=(20, 40, 120, 255), width=4)
        b = io.BytesIO()
        im.save(b, "PNG")
        return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()

    def signer_un_document(self, doc=None):
        doc = doc or Document.objects.filter(statut="a_traiter").select_related("service").first() or Document.objects.first()
        circuit = creer_circuit(doc, doc.auteur, [(Utilisateur.objects.get(username="g.ndakala"), "signature")])
        self.client.force_authenticate(Utilisateur.objects.get(username="g.ndakala"))
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/parapheur/circuits/{circuit.pk}/valider/",
                                 {"code": "1234", "mode": "tracee", "image_base64": self.trace()}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["etat"], "signe")
        return Circuit.objects.get(pk=circuit.pk)

    def test_document_signe_depose_dans_alfresco(self):
        c = self.signer_un_document()
        e = FauxAlfresco.etat
        # Site créé (privé), puis dépôt dans Service › Année avec titre, description et PDF signé
        self.assertEqual(e["site"]["visibility"], "PRIVATE")
        self.assertEqual(len(e["depots"]), 1)
        d = e["depots"][0]
        annee = c.termine_le.astimezone().year
        # Dossier Service › Année créé en JSON (accents conservés), puis PDF signé déposé dedans
        self.assertEqual(list(e["dossiers"]), [f"{c.document.service.nom}/{annee}"])
        self.assertTrue(d["filedata"].startswith(b"%PDF"))
        self.assertEqual(d["autoRename"], "true")
        n = e["noeuds"]["noeud-1"]
        self.assertTrue(n["name"].startswith(c.document.reference.replace("/", "-") + " - "))
        self.assertTrue(n["name"].endswith(".pdf"))
        self.assertEqual(n["properties"]["cm:title"], f"{c.document.reference} — {c.document.titre}")
        self.assertIn(c.code, n["properties"]["cm:description"])
        self.assertEqual(e["etiquettes"][0], [{"tag": "erp-msp"}, {"tag": "signé"}])
        a = ArchiveAlfresco.objects.get(circuit=c)
        self.assertEqual((a.statut, a.noeud, a.dossier), ("archive", "noeud-1", "dossier-1"))
        self.assertEqual(a.chemin, f"ERP MSP › {c.document.service.nom} › {annee} › {n['name']}")
        # Un second document du même service et de la même année va dans le même dossier
        self.signer_un_document(Document.objects.filter(service=c.document.service).exclude(pk=c.document.pk).first())
        self.assertEqual(len(e["dossiers"]), 1)
        self.assertEqual(e["noeuds"]["noeud-2"]["parentId"], "dossier-1")
        self.assertTrue(JournalAudit.objects.filter(action="Archivage Alfresco", objet=c.document.reference).exists())
        # Le circuit indique l'archivage et le lien vers Alfresco Workspace
        r = self.client.get(f"/api/parapheur/circuits/{c.pk}/")
        self.assertEqual(r.data["alfresco"]["statut"], "archive")
        self.assertEqual(r.data["alfresco"]["lien"], "https://ged-msp.com/#/libraries/dossier-1/(viewer:view/noeud-1)")
        self.assertEqual(self.client.get("/api/moi/").data["alfresco_workspace"], "https://ged-msp.com/")

    def test_serveur_injoignable_puis_relance(self):
        with override_settings(ALFRESCO_URL="http://127.0.0.1:9"):
            c = self.signer_un_document()
            a = ArchiveAlfresco.objects.get(circuit=c)
            self.assertEqual((a.statut, a.tentatives), ("en_attente", 1))
            self.assertIn("injoignable", a.erreur)
            # Pas de nouvel essai avant le délai
            self.assertEqual(services.archiver_en_attente(), (0, 0))
        # Le serveur revient : le super utilisateur relance depuis l'écran Technique
        self.client.force_authenticate(Utilisateur.objects.get(username="support.technique"))
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/api/technique/alfresco-relancer/")
        self.assertEqual(r.status_code, 200, r.data)
        a.refresh_from_db()
        self.assertEqual(a.statut, "archive")
        etat = self.client.get("/api/technique/").data["alfresco"]
        self.assertEqual((etat["archives"], etat["en_attente"], etat["en_echec"]), (1, 0, 0))

    def test_mauvais_mot_de_passe_et_archivage_desactive(self):
        self.client.force_authenticate(Utilisateur.objects.get(username="support.technique"))
        with override_settings(ALFRESCO_MOT_DE_PASSE="faux"):
            r = self.client.post("/api/technique/alfresco-tester/")
            self.assertEqual(r.status_code, 400)
            self.assertIn("compte de service refusé", r.data["detail"])
        r = self.client.post("/api/technique/alfresco-tester/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("Community 7.4.2", r.data["detail"])
        # Archivage coupé dans les paramètres techniques : le document attend dans la file
        self.client.patch("/api/technique/parametres/", {"ALFRESCO_ARCHIVAGE": False}, format="json")
        parametres.invalider()
        c = self.signer_un_document()
        self.assertEqual(ArchiveAlfresco.objects.get(circuit=c).statut, "en_attente")
        self.assertEqual(FauxAlfresco.etat["depots"], [])
        # Réservé au super utilisateur
        self.client.force_authenticate(Utilisateur.objects.get(username="h.namsona"))
        self.assertEqual(self.client.post("/api/technique/alfresco-tester/").status_code, 403)

    def test_rattrapage_des_documents_deja_signes(self):
        signes = [c for c in Circuit.objects.filter(termine_le__isnull=False) if c.etat == "signe"]
        self.assertTrue(signes)
        self.client.force_authenticate(Utilisateur.objects.get(username="support.technique"))
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/api/technique/alfresco-rattraper/")
        self.assertEqual(r.data["en_file"], len(signes))
        self.assertEqual(ArchiveAlfresco.objects.filter(statut="archive").count(), len(signes))
        self.assertEqual(len(FauxAlfresco.etat["depots"]), len(signes))
        # Un second rattrapage ne dépose rien deux fois
        self.assertEqual(self.client.post("/api/technique/alfresco-rattraper/").data["en_file"], 0)

    def test_sans_configuration_rien_n_est_mis_en_file(self):
        with override_settings(ALFRESCO_URL=""):
            c = self.signer_un_document()
            self.assertFalse(ArchiveAlfresco.objects.filter(circuit=c).exists())
            self.client.force_authenticate(Utilisateur.objects.get(username="support.technique"))
            r = self.client.post("/api/technique/alfresco-tester/")
            self.assertEqual(r.status_code, 400)
            self.assertIn("pas configuré", r.data["detail"])

    def test_noms_acceptes_par_alfresco(self):
        self.assertEqual(services.nom_valide('Note : "urgent" / RH?'), "Note - -urgent- - RH-")
        self.assertEqual(services.nom_valide("Rapport final.  "), "Rapport final")
        self.assertEqual(services.nom_valide(""), "Sans titre")
