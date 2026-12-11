import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from pypdf import PdfReader
from rest_framework.test import APITestCase

from apps.comptes.models import Utilisateur
from apps.core import droits
from apps.core.models import JournalAudit
from apps.gec.models import Document
from apps.logistique.models import Article
from apps.rh.models import Agent

MEDIA = tempfile.mkdtemp()
CODE = "1234"


@override_settings(MEDIA_ROOT=MEDIA, REST_FRAMEWORK={
    **__import__("django.conf").conf.settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": [], "DEFAULT_THROTTLE_RATES": {
        "anon": None, "user": None, "verification": None, "connexion": None}})
class ERPTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def en_tant_que(self, login):
        self.client.force_authenticate(Utilisateur.objects.get(username=login))

    def pdf(self, nom="piece.pdf"):
        from reportlab.pdfgen import canvas

        b = io.BytesIO()
        c = canvas.Canvas(b)
        c.drawString(100, 750, "Test")
        c.save()
        return SimpleUploadedFile(nom, b.getvalue(), content_type="application/pdf")

    # --- Connexion et droits ---------------------------------------------------
    def test_connexion_jwt_renvoie_droits(self):
        r = self.client.post("/api/auth/connexion/", {"username": "c.zoumandji", "password": "Demo-MSP-2026!"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("access", r.data)
        self.assertEqual(r.data["utilisateur"]["droits"]["gec"]["portee"], "service")
        r = self.client.post("/api/auth/connexion/", {"username": "c.zoumandji", "password": "faux"})
        self.assertEqual(r.status_code, 401)

    def test_matrice_droits_speciaux(self):
        drh = Utilisateur.objects.get(username="p.yangere")
        self.assertEqual(droits.droit(drh, "rh"), (3, "tous"))
        mag = Utilisateur.objects.get(username="l.yakoma")
        self.assertEqual(droits.droit(mag, "parc"), (2, "tous"))
        agent = Utilisateur.objects.get(username="c.zoumandji")
        self.assertEqual(droits.droit(agent, "parc"), (0, "soi"))

    def test_agent_ne_voit_que_les_documents_de_son_service(self):
        self.en_tant_que("c.zoumandji")
        r = self.client.get("/api/gec/documents/")
        moi = Utilisateur.objects.get(username="c.zoumandji")
        for d in r.data["results"]:  # son service, ou ses propres documents (ex. sa demande de congé classée à la DRH)
            self.assertTrue(d["service_nom"] == "Direction des Études et de la Planification" or d["auteur"] == moi.pk, d["titre"])
        paie = Document.objects.get(titre__startswith="État de paie")
        self.assertEqual(self.client.get(f"/api/gec/documents/{paie.pk}/telecharger/").status_code, 404)

    def test_agent_sans_acces_administration(self):
        self.en_tant_que("c.zoumandji")
        self.assertEqual(self.client.get("/api/admin/utilisateurs/").status_code, 403)
        self.assertEqual(self.client.get("/api/parc/vehicules/").status_code, 403)
        self.en_tant_que("h.namsona")
        self.assertEqual(self.client.get("/api/admin/utilisateurs/").status_code, 200)

    def test_droits_personnalises_par_le_super_admin(self):
        zou = Utilisateur.objects.get(username="c.zoumandji")
        url = f"/api/admin/utilisateurs/{zou.pk}/droits/"
        # Un agent ne voit pas les quantités en stock ; on lui donne la gestion du stock de tous les services
        self.en_tant_que("g.ndakala")
        self.assertEqual(self.client.put(url, {"modules": {"logistique": {"niveau": 3, "portee": "tous"}}}, format="json").status_code, 403)
        self.en_tant_que("h.namsona")
        r = self.client.put(url, {"modules": {"logistique": {"niveau": 3, "portee": "tous"}, "parc": {"niveau": 1, "portee": "tous"}}},
                            format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["logistique"]["personnalise"])
        self.assertEqual((r.data["logistique"]["niveau_role"], r.data["logistique"]["niveau"]), (2, 3))
        # Le module des comptes ne se personnalise pas
        self.assertEqual(self.client.put(url, {"modules": {"utilisateurs": {"niveau": 3, "portee": "tous"}}}, format="json").status_code, 400)
        # Le droit s'applique tout de suite
        self.en_tant_que("c.zoumandji")
        self.assertIn("quantite", self.client.get("/api/logistique/articles/").data["results"][0])
        self.assertEqual(self.client.get("/api/moi/").data["droits"]["parc"]["niveau"], 1)
        self.assertEqual(self.client.get("/api/admin/utilisateurs/").status_code, 403)
        # Retour aux droits du rôle
        self.en_tant_que("h.namsona")
        r = self.client.put(url, {"modules": {"logistique": None, "parc": None}}, format="json")
        self.assertFalse(r.data["logistique"]["personnalise"])
        self.en_tant_que("c.zoumandji")
        self.assertNotIn("quantite", self.client.get("/api/logistique/articles/").data["results"][0])

    # --- RH : contrats, dossier, carrière, formations, soldes, attestation ---------------------
    def test_contrats_renouvellement_et_resiliation(self):
        from apps.rh.models import Agent

        mok = Agent.objects.get(utilisateur__username="f.mokpe")
        self.en_tant_que("n.selembi")  # gestionnaire DRH : écriture sur tout le personnel
        cid = next(c["id"] for c in self.client.get("/api/rh/contrats/", {"agent": mok.pk}).data["results"] if c["etat"] == "a_echeance")
        # Un second contrat pendant le contrat en cours : refusé
        r = self.client.post("/api/rh/contrats/", {"agent": mok.pk, "type": "cdi", "date_debut": "2026-12-01"}, format="multipart")
        self.assertEqual(r.status_code, 400)
        # CDD sans date de fin : refusé
        r = self.client.post(f"/api/rh/contrats/{cid}/renouveler/", {"date_fin": ""}, format="multipart")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/rh/contrats/{cid}/renouveler/", {"date_fin": "2028-01-31", "reference": "CTR/2027/R2"}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["renouvelle"], cid)
        self.assertEqual(self.client.post(f"/api/rh/contrats/{cid}/renouveler/", {"date_fin": "2029-01-31"}, format="multipart").status_code, 400)
        r = self.client.post(f"/api/rh/contrats/{r.data['id']}/resilier/", {"motif": "Fin du financement du projet"}, format="json")
        self.assertEqual(r.data["etat"], "resilie")
        # Un agent voit son contrat et son salaire ; pas celui des autres, et ne peut rien modifier
        self.en_tant_que("f.mokpe")
        mes = self.client.get("/api/rh/contrats/").data["results"]
        self.assertTrue(mes and all(c["agent"] == mok.pk for c in mes))
        self.assertIsNotNone(mes[0]["salaire_base"])
        self.assertEqual(self.client.post(f"/api/rh/contrats/{cid}/resilier/", {"motif": "x"}, format="json").status_code, 403)
        self.en_tant_que("g.ndakala")  # direction générale : lecture de tout le personnel, sans les salaires
        autres = self.client.get("/api/rh/contrats/", {"agent": mok.pk}).data["results"]
        self.assertTrue(autres and all(c["salaire_base"] is None for c in autres))

    def test_mouvements_dossier_et_formations(self):
        from apps.core.models import Service
        from apps.rh.models import Agent

        kot = Agent.objects.get(utilisateur__username="s.kotton")
        dl = Service.objects.get(code="DL")
        self.en_tant_que("p.yangere")
        r = self.client.post("/api/rh/mouvements/", {"agent": kot.pk, "type": "affectation", "date_effet": "2026-11-01",
                                                     "nouveau_service": dl.pk, "nouveau_poste": "Comptable matières (DL)",
                                                     "reference_acte": "Note de service n° 112"}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        kot.refresh_from_db()
        self.assertEqual((kot.service_id, kot.poste), (dl.pk, "Comptable matières (DL)"))
        self.assertEqual(r.data["ancien_service_nom"], "Direction des affaires financières")
        # Pièce du dossier et formation, avec fichier
        r = self.client.post("/api/rh/pieces/", {"agent": kot.pk, "categorie": "diplome", "titre": "BTS comptabilité",
                                                 "fichier": self.pdf("bts.pdf")}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        piece = r.data["url_fichier"]
        r = self.client.post("/api/rh/formations/", {"agent": kot.pk, "intitule": "SYSCOHADA révisé", "du": "2026-10-05",
                                                     "au": "2026-10-09", "certificat": self.pdf("cert.pdf")}, format="multipart")
        self.assertEqual(r.data["jours"], 5)
        d = self.client.get(f"/api/rh/agents/{kot.pk}/dossier/").data
        self.assertEqual(len(d["pieces"]), 1)
        self.assertTrue(d["peut_modifier"])
        # L'agent consulte son dossier et ses pièces ; un autre agent non
        self.en_tant_que("s.kotton")
        self.assertEqual(self.client.get(piece).status_code, 200)
        self.assertFalse(self.client.get(f"/api/rh/agents/{kot.pk}/dossier/").data["peut_modifier"])
        self.assertEqual(self.client.post("/api/rh/pieces/", {"agent": kot.pk, "titre": "x", "fichier": self.pdf()}, format="multipart").status_code, 403)
        self.en_tant_que("c.zoumandji")
        self.assertEqual(self.client.get(piece).status_code, 404)
        # Départ à la retraite : sortie des effectifs, contrat clos, compte désactivé
        self.en_tant_que("p.yangere")
        dop = Agent.objects.get(utilisateur__username="a.dopani")
        self.client.post("/api/rh/mouvements/", {"agent": dop.pk, "type": "retraite", "date_effet": "2026-11-20"}, format="multipart")
        dop.refresh_from_db()
        self.assertEqual(dop.statut, "sorti")
        self.assertIsNone(dop.contrat_en_cours)
        self.assertFalse(Utilisateur.objects.get(username="a.dopani").is_active)
        tb = self.client.get("/api/rh/agents/tableau-de-bord/").data
        self.assertEqual(tb["sortis"], 1)
        self.assertTrue(tb["contrats_a_echeance"])

    def test_solde_conge_et_attestation_signee_par_le_drh(self):
        from apps.rh.models import Agent

        zou = Agent.objects.get(utilisateur__username="c.zoumandji")
        self.en_tant_que("c.zoumandji")
        self.assertEqual(self.client.get(f"/api/rh/agents/{zou.pk}/solde/").data["restant"], 10)
        r = self.client.post("/api/rh/conges/", {"type": "annuel", "du": "2026-12-14", "au": "2026-12-31"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Solde", str(r.data))
        # Attestation : générée, transmise au DRH, signée, téléchargée avec la signature
        r = self.client.post(f"/api/rh/agents/{zou.pk}/attestation/")
        self.assertEqual(r.status_code, 201, r.data)
        cid, did = r.data["circuit"], r.data["document"]
        self.assertEqual(self.client.post(f"/api/rh/agents/{Agent.objects.get(utilisateur__username='d.gbazi').pk}/attestation/").status_code, 404)
        self.en_tant_que("p.yangere")
        self.assertIn(cid, [c["id"] for c in self.client.get("/api/parapheur/circuits/a-traiter/").data])
        r = self.client.post(f"/api/parapheur/circuits/{cid}/valider/", {"code": CODE, "image": self._png()}, format="multipart")
        self.assertEqual(r.data["etat"], "signe")
        self.en_tant_que("c.zoumandji")
        rep = self.client.get(f"/api/gec/documents/{did}/telecharger/")
        self.assertEqual(rep.status_code, 200)
        self.assertIn("ATTESTATION DE TRAVAIL", PdfReader(io.BytesIO(rep.content)).pages[0].extract_text())

    def test_dernier_administrateur_protege(self):
        self.en_tant_que("h.namsona")
        admin = Utilisateur.objects.get(username="h.namsona")
        r = self.client.patch(f"/api/admin/utilisateurs/{admin.pk}/", {"role": "agent"}, format="json")
        self.assertEqual(r.status_code, 400)

    # --- Dossiers, parapheur, QR, PDF -------------------------------------------
    def test_dossier_agent_jusqu_a_la_signature_du_ministre(self):
        self.en_tant_que("c.zoumandji")
        r = self.client.post("/api/dossiers/", {"objet": "Mission à Bambari", "nature": "sig-min", "urgence": "normal",
                                                "note": "Urgent", "document": self.pdf("demande.pdf"),
                                                "pieces_jointes": [self.pdf("annexe1.pdf"), self.pdf("annexe2.pdf")]},
                             format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        cid, code = r.data["id"], r.data["code"]
        self.assertEqual([e["signataire_nom"] for e in r.data["etapes"]], ["Dr Gisèle Ndakala", "Dandy Wanikomane", "Pierre Somsé"])
        self.assertEqual(len(r.data["document"]["pieces_jointes"]), 2)
        # Le Ministre ne peut pas signer avant son tour
        self.en_tant_que("p.somse")
        self.assertEqual(self.client.post(f"/api/parapheur/circuits/{cid}/valider/", {"code": CODE, "mode": "enregistree"}).status_code, 403)
        for login in ("g.ndakala", "d.wanikomane"):
            self.en_tant_que(login)
            self.assertIn(cid, [c["id"] for c in self.client.get("/api/parapheur/circuits/a-traiter/").data])
            # Mauvais code de signature refusé
            self.assertEqual(self.client.post(f"/api/parapheur/circuits/{cid}/valider/", {"code": "9999"}).status_code, 403)
            r = self.client.post(f"/api/parapheur/circuits/{cid}/valider/", {"code": CODE, "observation": "Avis favorable"})
            self.assertEqual(r.status_code, 200, r.data)
        self.en_tant_que("p.somse")
        # Aperçu du document à signer, avec un emplacement libre proposé
        rep = self.client.get(f"/api/parapheur/circuits/{cid}/apercu/")
        self.assertEqual(rep.status_code, 200)
        page, x, y = rep["X-Emplacement"].split(";")
        self.assertEqual(page, "1")
        r = self.client.post(f"/api/parapheur/circuits/{cid}/valider/",
                             {"code": CODE, "image": self._png(), "page": 1, "x": 0.5, "y": 0.4, "largeur": 0.3}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["etat"], "signe")
        signature = r.data["etapes"][-1]
        self.assertEqual((signature["page_signature"], signature["pos_x"], signature["pos_y"], signature["largeur"]), (1, 0.5, 0.4, 0.3))
        self.assertEqual(Document.objects.get(pk=r.data["document"]["id"]).statut, "signe")
        # PDF signé : 1 page d'origine + 1 page d'attestation
        self.en_tant_que("c.zoumandji")
        rep = self.client.get(f"/api/parapheur/circuits/{cid}/pdf/")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual(len(PdfReader(io.BytesIO(rep.content)).pages), 2)
        # Le document déposé se télécharge désormais signé ; l'original reste disponible avec ?original=1
        did = r.data["document"]["id"]
        signe = self.client.get(f"/api/gec/documents/{did}/telecharger/")
        self.assertEqual(signe.status_code, 200)
        self.assertIn("demande_signe.pdf", signe["Content-Disposition"])
        # Même document signé (les octets peuvent différer d'une génération à l'autre : date de création du PDF)
        texte = lambda b: [pg.extract_text() for pg in PdfReader(io.BytesIO(b)).pages]  # noqa: E731
        self.assertEqual(texte(signe.content), texte(rep.content))
        original = self.client.get(f"/api/gec/documents/{did}/telecharger/", {"original": "1"})
        self.assertEqual(len(PdfReader(io.BytesIO(b"".join(original.streaming_content))).pages), 1)
        # Pièce jointe téléchargeable par l'auteur, pas par un agent d'un autre service
        pj = r.data["document"]["pieces_jointes"][0]["id"]
        self.assertEqual(self.client.get(f"/api/gec/pieces-jointes/{pj}/telecharger/").status_code, 200)
        self.en_tant_que("d.gbazi")
        self.assertEqual(self.client.get(f"/api/gec/pieces-jointes/{pj}/telecharger/").status_code, 403)
        # Vérification publique sans connexion, avec l'adresse complète du QR code
        self.client.force_authenticate(None)
        v = self.client.get(f"/api/public/verification/{code}/")
        self.assertTrue(v.data["authentique"])
        self.assertEqual(v.data["etat"], "signe")
        self.assertEqual(self.client.get("/api/public/verification/MSP-FAUX-2026/").status_code, 404)
        ok = self.client.post(f"/api/public/verification/{code}/",
                              {"fichier": SimpleUploadedFile("signe.pdf", signe.content, "application/pdf")}, format="multipart")
        self.assertTrue(ok.data["identique"])
        i = self.client.post(f"/api/public/verification/{code}/", {"fichier": self.pdf("autre.pdf")}, format="multipart")
        self.assertIn("identique", i.data)

    def test_rejet_renvoie_en_brouillon(self):
        self.en_tant_que("l.yakoma")
        r = self.client.post("/api/dossiers/", {"objet": "Réforme de véhicules", "nature": "val-sg", "document": self.pdf()}, format="multipart")
        cid = r.data["id"]
        self.assertEqual(r.data["etapes"][0]["signataire_nom"], "Rodrigue Feïkoumon")  # visa du directeur d'abord
        self.en_tant_que("r.feikoumon")
        r = self.client.post(f"/api/parapheur/circuits/{cid}/rejeter/", {"motif": "Joindre le rapport d'expertise"})
        self.assertEqual(r.data["etat"], "rejete")
        self.assertEqual(Document.objects.get(pk=r.data["document"]["id"]).statut, "brouillon")

    # --- Congés --------------------------------------------------------------
    def test_conge_drh_dircab_ministre(self):
        self.en_tant_que("d.gbazi")
        r = self.client.post("/api/rh/conges/", {"type": "annuel", "du": "2026-12-01", "au": "2026-12-10"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["etape_courante"]["signataire"], "Paul Yangéré")
        cid = r.data["circuit_id"]
        # Un agent ne peut pas saisir pour un autre
        autre = Agent.objects.get(utilisateur__username="l.yakoma")
        self.assertEqual(self.client.post("/api/rh/conges/", {"agent": autre.pk, "type": "annuel", "du": "2027-01-01", "au": "2027-01-02"}, format="json").status_code, 403)
        for login in ("p.yangere", "d.wanikomane"):
            self.en_tant_que(login)
            self.assertTrue(any(c["circuit_id"] == cid for c in self.client.get("/api/rh/conges/?a_valider=1").data["results"]))
            self.client.post(f"/api/parapheur/circuits/{cid}/valider/", {"code": CODE})
        self.en_tant_que("p.somse")
        r = self.client.post(f"/api/parapheur/circuits/{cid}/valider/", {"code": CODE, "image": self._png()}, format="multipart")
        self.assertEqual(r.data["etat"], "signe")
        self.en_tant_que("d.gbazi")
        mes = self.client.get("/api/rh/conges/").data["results"]
        self.assertEqual(next(c for c in mes if c["circuit_id"] == cid)["statut"], "approuve")

    # --- Logistique ------------------------------------------------------------
    def test_stock_ne_devient_jamais_negatif(self):
        self.en_tant_que("l.yakoma")
        a = Article.objects.get(code="LOG-002")
        r = self.client.post(f"/api/logistique/articles/{a.pk}/mouvement/", {"sens": "sortie", "quantite": 999}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/logistique/articles/{a.pk}/mouvement/", {"sens": "sortie", "quantite": 1}, format="json")
        self.assertEqual(r.status_code, 201)
        a.refresh_from_db()
        self.assertEqual(a.quantite, 3)
        # Un agent voit le catalogue sans les quantités et ne peut pas sortir de stock
        self.en_tant_que("c.zoumandji")
        self.assertNotIn("quantite", self.client.get("/api/logistique/articles/").data["results"][0])
        self.assertEqual(self.client.post(f"/api/logistique/articles/{a.pk}/mouvement/", {"sens": "sortie", "quantite": 1}, format="json").status_code, 403)

    def test_bon_carburant_deduit_le_stock(self):
        self.en_tant_que("r.feikoumon")
        v = self.client.get("/api/parc/vehicules/").data["results"][0]
        r = self.client.post("/api/parc/bons-carburant/", {"vehicule": v["id"], "litres": 50}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Article.objects.get(code="LOG-004").quantite, 1800)

    # --- Collaboration ---------------------------------------------------------
    def test_messagerie_non_lus(self):
        self.en_tant_que("g.ndakala")
        canaux = {c["code"]: c for c in self.client.get("/api/messagerie/canaux/").data}
        self.assertIn("drh", canaux)  # la direction générale voit le canal DRH
        self.assertEqual(canaux["cabinet-sg"]["non_lus"], 1)
        self.client.get(f"/api/messagerie/canaux/{canaux['cabinet-sg']['id']}/messages/")
        canaux = {c["code"]: c for c in self.client.get("/api/messagerie/canaux/").data}
        self.assertEqual(canaux["cabinet-sg"]["non_lus"], 0)
        self.en_tant_que("c.zoumandji")
        self.assertNotIn("drh", {c["code"] for c in self.client.get("/api/messagerie/canaux/").data})

    def test_messagerie_fichiers(self):
        drh = Utilisateur.objects.get(username="p.yangere")
        # Message direct avec un fichier, sans texte
        self.en_tant_que("c.zoumandji")
        r = self.client.post(f"/api/messagerie/directs/{drh.pk}/envoyer/", {"fichier": self.pdf("certificat.pdf")}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["nom_fichier"], r.data["type_fichier"]), ("certificat.pdf", "PDF"))
        url = r.data["url_fichier"]
        self.assertEqual(self.client.get(url).status_code, 200)
        # Ni texte ni fichier : refusé ; fichier exécutable : refusé
        self.assertEqual(self.client.post(f"/api/messagerie/directs/{drh.pk}/envoyer/", {"texte": " "}, format="multipart").status_code, 400)
        exe = SimpleUploadedFile("outil.exe", b"MZ", "application/octet-stream")
        self.assertEqual(self.client.post(f"/api/messagerie/directs/{drh.pk}/envoyer/", {"fichier": exe}, format="multipart").status_code, 400)
        # Le destinataire y accède, un tiers non
        self.en_tant_que("p.yangere")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.en_tant_que("d.gbazi")
        self.assertEqual(self.client.get(url).status_code, 403)
        # Fichier dans un canal : visible des membres seulement
        self.en_tant_que("n.selembi")
        canal = next(c for c in self.client.get("/api/messagerie/canaux/").data if c["code"] == "drh")
        r = self.client.post(f"/api/messagerie/canaux/{canal['id']}/messages/", {"texte": "Note de service", "fichier": self.pdf("note.pdf")},
                             format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        url = r.data[-1]["url_fichier"]
        self.assertEqual(self.client.get(url).status_code, 200)
        self.en_tant_que("c.zoumandji")
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_reunion_cree_salle_jitsi_et_evenement(self):
        self.en_tant_que("c.zoumandji")
        u = Utilisateur.objects.get(username="d.gbazi")
        r = self.client.post("/api/reunions/", {"titre": "Point hebdo", "debut": "2026-12-01T10:00:00Z", "participants": [u.pk]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data["lien"].startswith("https://"))
        self.en_tant_que("d.gbazi")
        self.assertTrue(any(e["titre"] == "Point hebdo" for e in self.client.get("/api/agenda/evenements/").data["results"]))

    def _png(self):
        from PIL import Image

        b = io.BytesIO()
        Image.new("RGB", (200, 80), "white").save(b, "PNG")
        return SimpleUploadedFile("sig.png", b.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA, NOTIFICATIONS_EMAIL=True, EMAIL_ENVOI_IMMEDIAT=False,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", REST_FRAMEWORK={
    **__import__("django.conf").conf.settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": [], "DEFAULT_THROTTLE_RATES": {
        "anon": None, "user": None, "verification": None, "connexion": None}})
class NotificationsTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def en_tant_que(self, login):
        self.client.force_authenticate(Utilisateur.objects.get(username=login))

    def envoyer(self):
        from django.core import mail

        from apps.notifications.services import envoyer_en_attente

        mail.outbox.clear()
        envoyer_en_attente()
        return list(mail.outbox)

    def test_seed_sans_email(self):
        from apps.notifications.models import MailEnAttente

        self.assertEqual(MailEnAttente.objects.count(), 0)

    def test_circuit_notifie_signataire_puis_initiateur(self):
        from reportlab.pdfgen import canvas

        b = io.BytesIO()
        canvas.Canvas(b).save()
        self.en_tant_que("c.zoumandji")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/api/dossiers/", {"objet": "Mission", "nature": "sig-min", "urgence": "urgent",
                                                    "document": SimpleUploadedFile("d.pdf", b.getvalue(), "application/pdf")}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        mails = self.envoyer()
        self.assertEqual([m.to for m in mails], [[Utilisateur.objects.get(username="g.ndakala").email]])
        self.assertIn("Visa demandé", mails[0].subject)
        self.assertIn("urgent", mails[0].body)
        self.assertTrue(mails[0].alternatives)
        # Rejet : l'initiateur est prévenu, avec le motif
        self.en_tant_que("g.ndakala")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/parapheur/circuits/{r.data['id']}/rejeter/", {"motif": "Pièce manquante"}, format="json")
        mails = self.envoyer()
        self.assertEqual(mails[0].to, [Utilisateur.objects.get(username="c.zoumandji").email])
        self.assertIn("Pièce manquante", mails[0].body)

    def test_preferences_et_adresse_reservee_au_super_admin(self):
        self.en_tant_que("c.zoumandji")
        self.assertEqual(self.client.patch("/api/moi/preferences/", {"email": "pirate@x.org"}, format="json").status_code, 403)
        r = self.client.patch("/api/moi/preferences/", {"notifications_email": False}, format="json")
        self.assertFalse(r.data["notifications_email"])
        # Message direct à quelqu'un qui a coupé les e-mails : rien ; deux messages rapprochés : un seul e-mail
        self.en_tant_que("p.yangere")
        zou = Utilisateur.objects.get(username="c.zoumandji")
        self.client.post(f"/api/messagerie/directs/{zou.pk}/envoyer/", {"texte": "Bonjour"}, format="json")
        self.assertEqual(self.envoyer(), [])
        kot = Utilisateur.objects.get(username="s.kotton")
        for t in ("Un", "Deux"):
            self.client.post(f"/api/messagerie/directs/{kot.pk}/envoyer/", {"texte": t}, format="json")
        self.assertEqual(len(self.envoyer()), 1)

    def test_creation_de_compte_par_le_super_admin(self):
        donnees = {"username": "j.test", "first_name": "Jean", "last_name": "Test", "role": "agent",
                   "mot_de_passe_initial": "Msp-Bangui-2026!"}
        self.en_tant_que("g.ndakala")  # direction générale : pas le droit de créer des comptes
        self.assertEqual(self.client.post("/api/admin/utilisateurs/", donnees, format="json").status_code, 403)
        self.en_tant_que("h.namsona")
        self.assertEqual(self.client.post("/api/admin/utilisateurs/", donnees, format="json").status_code, 400)  # e-mail manquant
        r = self.client.post("/api/admin/utilisateurs/", {**donnees, "email": "J.Test@Sante.example"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["email"], "j.test@sante.example")
        mails = self.envoyer()
        self.assertEqual(mails[0].to, ["j.test@sante.example"])
        self.assertIn("j.test", mails[0].body)
        self.assertNotIn("Msp-Bangui-2026!", mails[0].body)
        # E-mail d'essai du super administrateur
        self.assertEqual(self.client.post("/api/admin/utilisateurs/tester-email/").status_code, 200)

    def test_modifier_un_rendez_vous(self):
        from datetime import datetime, timedelta

        from django.utils import timezone

        drh, kot, sel = (Utilisateur.objects.get(username=x) for x in ("p.yangere", "s.kotton", "n.selembi"))
        self.en_tant_que("p.yangere")
        debut = timezone.make_aware(datetime(2026, 12, 1, 10, 0))
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/api/agenda/evenements/", {"titre": "Point RH", "debut": debut, "fin": debut + timedelta(hours=1),
                                                             "participants": [kot.pk]}, format="json")
        eid = r.data["id"]
        self.envoyer()
        # Un invité ne peut pas modifier
        self.en_tant_que("s.kotton")
        self.assertEqual(self.client.patch(f"/api/agenda/evenements/{eid}/", {"lieu": "Salle B"}, format="json").status_code, 403)
        # Le créateur change l'horaire et remplace un invité
        self.en_tant_que("p.yangere")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(f"/api/agenda/evenements/{eid}/", {"debut": debut + timedelta(hours=2), "fin": debut + timedelta(hours=3),
                                                                     "participants": [sel.pk]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(set(r.data["participants"]), {drh.pk, sel.pk})
        sujets = {m.to[0]: m.subject for m in self.envoyer()}
        self.assertIn("Invitation", sujets[sel.email])
        self.assertIn("annulé", sujets[kot.email])
        # Fin avant début : refusé, même en ne modifiant que la fin
        self.assertEqual(self.client.patch(f"/api/agenda/evenements/{eid}/", {"fin": debut}, format="json").status_code, 400)


@override_settings(MEDIA_ROOT=MEDIA, NOTIFICATIONS_EMAIL=False, NOTIFICATIONS_APP=True, REST_FRAMEWORK={
    **__import__("django.conf").conf.settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": [], "DEFAULT_THROTTLE_RATES": {
        "anon": None, "user": None, "verification": None, "connexion": None}})
class NotificationsApplicationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def en_tant_que(self, login):
        self.client.force_authenticate(Utilisateur.objects.get(username=login))

    def test_cloche_compteur_lecture(self):
        from apps.notifications.models import Notification

        self.en_tant_que("p.yangere")
        c = self.client.get("/api/notifications/compteur/").data
        derniere = c["derniere"]
        # La SG confie une tâche au DRH : nouvelle notification, visible avec ?depuis=
        self.en_tant_que("g.ndakala")
        r = self.client.post("/api/taches/", {"titre": "Valider le plan de formation", "assignee": Utilisateur.objects.get(username="p.yangere").pk,
                                              "priorite": "haute", "echeance": "2026-12-15"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.en_tant_que("p.yangere")
        c2 = self.client.get("/api/notifications/compteur/", {"depuis": derniere}).data
        self.assertEqual(c2["non_lues"], c["non_lues"] + 1)
        self.assertEqual([n["titre"] for n in c2["nouvelles"]], ["Nouvelle tâche : Valider le plan de formation"])
        self.assertEqual(c2["nouvelles"][0]["lien"], "#taches")
        nid = c2["nouvelles"][0]["id"]
        self.assertTrue(self.client.post(f"/api/notifications/{nid}/lue/").data["lue"])
        # On ne voit ni ne lit les notifications des autres
        self.en_tant_que("g.ndakala")
        self.assertEqual(self.client.post(f"/api/notifications/{nid}/lue/").status_code, 404)
        self.assertNotIn(nid, [n["id"] for n in self.client.get("/api/notifications/").data["results"]])
        self.en_tant_que("p.yangere")
        self.client.post("/api/notifications/tout-lire/")
        self.assertEqual(self.client.get("/api/notifications/compteur/").data["non_lues"], 0)
        self.client.post("/api/notifications/effacer-lues/")
        self.assertEqual(Notification.objects.filter(destinataire__username="p.yangere").count(), 0)

    def test_alertes_stock_parc_et_demandes(self):
        from apps.logistique.models import Article
        from apps.notifications.alertes import alertes_quotidiennes
        from apps.notifications.models import Notification

        from django.db.models import F

        a = Article.objects.filter(seuil__gt=0, quantite__gte=F("seuil")).first()
        Notification.objects.all().delete()
        # Une demande de matériel prévient la Direction de la Logistique ; la livraison prévient le demandeur
        self.en_tant_que("c.zoumandji")
        d = self.client.post("/api/logistique/demandes/", {"article": a.pk, "quantite": a.quantite - a.seuil + 1}, format="json").data
        self.assertTrue(Notification.objects.filter(destinataire__username="l.yakoma", type="stock", titre__startswith="Demande").exists())
        self.en_tant_que("l.yakoma")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/logistique/demandes/{d['id']}/livrer/")
        self.assertTrue(Notification.objects.filter(destinataire__username="c.zoumandji", titre__contains="livrée").exists())
        # La sortie fait passer l'article sous le seuil : alerte « stock bas » à la logistique, une seule fois
        self.assertEqual(Notification.objects.filter(destinataire__username="r.feikoumon", cle=f"stock:{a.pk}").count(), 1)
        alertes_quotidiennes()
        self.assertEqual(Notification.objects.filter(destinataire__username="r.feikoumon", cle=f"stock:{a.pk}").count(), 1)
        self.assertTrue(Notification.objects.filter(destinataire__username="r.feikoumon", type="parc").exists())
        self.assertFalse(Notification.objects.filter(destinataire__username="c.zoumandji", type__in=["parc", "rh"]).exists())


@override_settings(MEDIA_ROOT=MEDIA, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", REST_FRAMEWORK={
    **__import__("django.conf").conf.settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": [], "DEFAULT_THROTTLE_RATES": {
        "anon": None, "user": None, "verification": None, "connexion": None}})
class SuperUtilisateurTests(APITestCase):
    """Super utilisateur : comptes, droits, paramètres techniques et lecture de toutes les données."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def tearDown(self):
        from apps.core import parametres

        parametres.invalider()

    def en_tant_que(self, login):
        self.client.force_authenticate(Utilisateur.objects.get(username=login))

    def test_droits_du_super_utilisateur(self):
        su = Utilisateur.objects.get(username="support.technique")
        self.assertEqual(su.role, "super")
        for m in ["gec", "parapheur", "dossiers", "rh", "logistique", "parc", "taches"]:
            self.assertEqual(droits.droit(su, m), (droits.LECTURE, "tous"), m)
        self.assertEqual(droits.droit(su, "utilisateurs"), (droits.VALIDATION, "tous"))
        self.assertEqual(droits.droit(su, "technique"), (droits.VALIDATION, "tous"))
        admin = Utilisateur.objects.get(username="h.namsona")
        self.assertEqual(droits.droit(admin, "technique")[0], droits.AUCUN)
        # Il voit les documents de tous les services, sans pouvoir en créer
        self.en_tant_que("support.technique")
        r = self.client.get("/api/gec/documents/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["count"], Document.objects.count())
        self.assertEqual(self.client.get("/api/rh/agents/").status_code, 200)
        self.assertEqual(self.client.post("/api/gec/documents/", {"titre": "x"}).status_code, 403)

    def test_creation_de_comptes_et_pas_d_elevation(self):
        nouveau = {"username": "t.essai", "nom_affiche": "Test Essai", "role": "agent", "email": "t.essai@sante.example",
                   "mot_de_passe_initial": "Essai-ERP-2026!"}
        self.en_tant_que("support.technique")
        r = self.client.post("/api/admin/utilisateurs/", {**nouveau, "role": "super"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        # Le super administrateur crée des comptes, mais ne nomme ni ne modifie un super utilisateur
        self.en_tant_que("h.namsona")
        r = self.client.post("/api/admin/utilisateurs/", nouveau | {"username": "t.agent", "email": "t.agent@sante.example"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        r = self.client.post("/api/admin/utilisateurs/", nouveau | {"username": "t.super", "email": "t.super@sante.example",
                                                                     "role": "super"}, format="json")
        self.assertEqual(r.status_code, 400)
        su = Utilisateur.objects.get(username="support.technique")
        self.assertEqual(self.client.patch(f"/api/admin/utilisateurs/{su.pk}/", {"is_active": False}, format="json").status_code, 400)
        agent = Utilisateur.objects.get(username="t.agent")
        self.assertEqual(self.client.patch(f"/api/admin/utilisateurs/{agent.pk}/", {"role": "super"}, format="json").status_code, 400)
        r = self.client.put(f"/api/admin/utilisateurs/{su.pk}/droits/", {"modules": {"rh": {"niveau": 0, "portee": "soi"}}}, format="json")
        self.assertEqual(r.status_code, 403)
        # Le super utilisateur modifie les droits, mais pas ceux qui suivent le rôle
        self.en_tant_que("support.technique")
        r = self.client.put(f"/api/admin/utilisateurs/{agent.pk}/droits/", {"modules": {"gec": {"niveau": 2, "portee": "service"}}},
                            format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["gec"]["personnalise"])
        r = self.client.put(f"/api/admin/utilisateurs/{agent.pk}/droits/", {"modules": {"technique": {"niveau": 3, "portee": "tous"}}},
                            format="json")
        self.assertEqual(r.status_code, 400)

    def test_ecran_technique_et_parametres(self):
        from apps.rh.models import Agent as A

        self.en_tant_que("h.namsona")
        self.assertEqual(self.client.get("/api/technique/").status_code, 403)
        self.en_tant_que("support.technique")
        r = self.client.get("/api/technique/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("en_echec", r.data["emails"])
        self.assertEqual(r.data["comptes"]["par_role"]["Super utilisateur"], 1)
        p = {x["cle"]: x for x in r.data["parametres"]}
        self.assertEqual(p["RH_AGE_RETRAITE"]["valeur"], 60)
        r = self.client.patch("/api/technique/parametres/", {"RH_AGE_RETRAITE": 62, "NOTIFICATIONS_EMAIL": False}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        p = {x["cle"]: x for x in r.data["parametres"]}
        self.assertEqual(p["RH_AGE_RETRAITE"]["valeur"], 62)
        self.assertTrue(p["NOTIFICATIONS_EMAIL"]["modifie"])
        agent = A.objects.exclude(date_naissance=None).first()
        if agent:
            n = agent.date_naissance
            self.assertEqual(agent.date_retraite.year, n.year + 62)
        # Valeur hors limites refusée, puis retour aux valeurs du fichier .env
        self.assertEqual(self.client.patch("/api/technique/parametres/", {"RH_AGE_RETRAITE": 90}, format="json").status_code, 400)
        r = self.client.patch("/api/technique/parametres/", {"RH_AGE_RETRAITE": None, "NOTIFICATIONS_EMAIL": None}, format="json")
        p = {x["cle"]: x for x in r.data["parametres"]}
        self.assertEqual(p["RH_AGE_RETRAITE"]["valeur"], 60)
        self.assertFalse(p["NOTIFICATIONS_EMAIL"]["modifie"])
        self.assertTrue(JournalAudit.objects.filter(action="Paramètres techniques modifiés").exists())

    def test_actions_de_maintenance(self):
        from apps.notifications.models import MailEnAttente

        self.en_tant_que("support.technique")
        m = MailEnAttente.objects.create(adresse="x@sante.example", type="test", sujet="Essai", texte="Essai", tentatives=3, erreur="refus")
        r = self.client.post("/api/technique/relancer-emails/")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(r.data["relances"], 1)
        self.assertEqual(self.client.post("/api/technique/alertes/").status_code, 200)
        r = self.client.get("/api/technique/sauvegarde/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        import json

        self.assertTrue(any(o["model"] == "comptes.utilisateur" for o in json.loads(r.content)))
        self.assertTrue(JournalAudit.objects.filter(action="Sauvegarde exportée").exists())
        m.refresh_from_db()
