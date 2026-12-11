"""Circuit choisi au dépôt, statistiques d'utilisation et suppression de comptes."""
import base64
import io
import json
import shutil
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from PIL import Image, ImageDraw
from rest_framework.test import APITestCase

from apps.comptes.models import Utilisateur
from apps.core.models import JournalAudit, Service
from apps.parapheur.models import Circuit, Etape

MEDIA = tempfile.mkdtemp()
U = lambda n: Utilisateur.objects.get(username=n)  # noqa: E731


def pdf(nom="note.pdf"):
    from reportlab.pdfgen import canvas

    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(100, 750, "Note de service")
    c.save()
    return SimpleUploadedFile(nom, b.getvalue(), content_type="application/pdf")


def trace():
    im = Image.new("RGBA", (200, 80), (255, 255, 255, 0))
    ImageDraw.Draw(im).line([(10, 60), (80, 20), (190, 50)], fill=(20, 40, 120, 255), width=4)
    b = io.BytesIO()
    im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


@override_settings(MEDIA_ROOT=MEDIA, ALFRESCO_URL="", EMAIL_ENVOI_IMMEDIAT=False)
class BaseTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def deposer(self, qui, etapes, **extra):
        self.client.force_authenticate(U(qui))
        return self.client.post("/api/parapheur/circuits/deposer/", {
            "objet": "Note de service sur les horaires", "urgence": "normal", "document": pdf(),
            "etapes": json.dumps([{"utilisateur": U(n).pk, "action": a} for n, a in etapes]), **extra}, format="multipart")

    def agir(self, qui, circuit_id):
        self.client.force_authenticate(U(qui))
        c = Circuit.objects.get(pk=circuit_id)
        e = c.etapes.get(signataire__username=qui, statut="en_attente")
        corps = {"code": "1234"} if e.action == "visa" else {"code": "1234", "mode": "tracee", "image_base64": trace()}
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/parapheur/circuits/{circuit_id}/valider/", corps, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        return r.data


class CircuitChoisiTests(BaseTests):
    def test_depot_avec_visas_et_signature_dans_l_ordre_choisi(self):
        # Un gestionnaire choisit : visa d'un gestionnaire, visa du Dircab, signature du Ministre
        r = self.deposer("e.koyassambia", [("p.ouambe", "visa"), ("d.wanikomane", "visa"), ("p.somse", "signature")])
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data["document"]["reference"].startswith("MSP/PAR/"))
        self.assertEqual([(e["signataire_nom"], e["action"], e["statut"]) for e in r.data["etapes"]], [
            (U("p.ouambe").nom_complet, "visa", "en_attente"), (U("d.wanikomane").nom_complet, "visa", "a_venir"),
            (U("p.somse").nom_complet, "signature", "a_venir")])
        self.assertTrue(JournalAudit.objects.filter(action="Dépôt au parapheur").exists())
        # Le circuit avance dans l'ordre choisi
        self.agir("p.ouambe", r.data["id"])
        self.agir("d.wanikomane", r.data["id"])
        fin = self.agir("p.somse", r.data["id"])
        self.assertEqual(fin["etat"], "signe")

    def test_regles_du_circuit(self):
        cas = [
            ([("p.ouambe", "visa")], "se terminer par une signature"),
            ([("c.zoumandji", "signature")], "peut viser mais pas signer"),
            ([("p.somse", "visa"), ("p.somse", "signature")], "deux fois"),
            ([("h.namsona", "visa"), ("p.somse", "signature")], "n'existe pas"),  # super administrateur : hors circuit
            ([], "au moins une personne"),
        ]
        for etapes, message in cas:
            r = self.deposer("e.koyassambia", etapes)
            self.assertEqual(r.status_code, 400, (etapes, r.data))
            self.assertIn(message, r.data["detail"])
        # Un agent (parapheur en lecture) ne dépose pas au parapheur : il passe par « Mes dossiers »
        self.assertEqual(self.deposer("c.zoumandji", [("p.somse", "signature")]).status_code, 403)

    def test_gec_circuit_avec_visas(self):
        self.client.force_authenticate(U("e.koyassambia"))
        doc = self.client.post("/api/gec/documents/", {"titre": "Rapport", "repertoire": U("e.koyassambia").service.repertoires.first().pk,
                                                         "fichier": pdf()}, format="multipart")
        self.assertEqual(doc.status_code, 201, doc.data)
        r = self.client.post(f"/api/gec/documents/{doc.data['id']}/circuit/", {"etapes": [
            {"utilisateur": U("p.ouambe").pk, "action": "visa"}, {"utilisateur": U("g.ndakala").pk, "action": "signature"}]},
            format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual([e["action"] for e in r.data["etapes"]], ["visa", "signature"])
        # L'ancienne forme (signataires seuls) reste acceptée
        doc2 = self.client.post("/api/gec/documents/", {"titre": "Rapport 2", "repertoire": doc.data["repertoire"], "fichier": pdf()},
                                format="multipart")
        r = self.client.post(f"/api/gec/documents/{doc2.data['id']}/circuit/", {"signataires": [U("g.ndakala").pk]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)


class StatistiquesTests(BaseTests):
    def test_statistiques_par_compte_et_par_fonction(self):
        aujourd_hui = timezone.localdate()
        jour = {"du": aujourd_hui.isoformat(), "au": aujourd_hui.isoformat()}
        self.client.force_authenticate(U("p.somse"))
        avant = self.client.get("/api/statistiques/utilisateurs/", jour).data
        base = lambda d, f, k: d["fonctions"].get(f, {}).get(k, 0)  # noqa: E731
        lignes_avant = {u["nom"]: u for u in avant["utilisateurs"]}
        r = self.deposer("e.koyassambia", [("d.wanikomane", "visa"), ("p.somse", "signature")])
        self.agir("d.wanikomane", r.data["id"])
        self.agir("p.somse", r.data["id"])
        self.client.force_authenticate(U("p.somse"))
        s = self.client.get("/api/statistiques/utilisateurs/", jour)
        self.assertEqual(s.status_code, 200, s.data)
        self.assertEqual(s.data["periode"]["granularite"], "jour")
        ministre = s.data["fonctions"]["MINISTRE"]
        self.assertEqual(ministre["nom"], U("p.somse").nom_complet)
        self.assertEqual(ministre["signatures"], base(avant, "MINISTRE", "signatures") + 1)
        self.assertEqual(s.data["fonctions"]["DIRCAB"]["visas"], base(avant, "DIRCAB", "visas") + 1)
        lignes = {u["nom"]: u for u in s.data["utilisateurs"]}
        nom = U("e.koyassambia").nom_complet
        self.assertEqual(lignes[nom]["deposes"], lignes_avant.get(nom, {}).get("deposes", 0) + 1)
        self.assertIsNotNone(lignes[U("p.somse").nom_complet]["delai_moyen_h"])
        self.assertEqual(sum(p["signatures"] for p in s.data["serie"]), s.data["totaux"]["signatures"])
        # Une autre période ne compte pas ces actions
        hier = aujourd_hui - timedelta(days=1)
        s2 = self.client.get("/api/statistiques/utilisateurs/", {"du": hier.isoformat(), "au": hier.isoformat()})
        self.assertEqual(s2.data["serie"][0]["cle"], hier.isoformat())
        self.assertEqual(s2.data["totaux"]["signatures"], sum(p["signatures"] for p in s2.data["serie"]))
        # Année entière : série par mois ; export CSV
        s3 = self.client.get("/api/statistiques/utilisateurs/", {"du": f"{aujourd_hui.year}-01-01", "au": f"{aujourd_hui.year}-12-31"})
        self.assertEqual((s3.data["periode"]["granularite"], len(s3.data["serie"])), ("mois", 12))
        csv = self.client.get("/api/statistiques/utilisateurs/", {"export": "csv"})
        self.assertIn("Signatures;Visas", csv.content.decode("utf-8-sig"))
        self.assertEqual(self.client.get("/api/statistiques/utilisateurs/", {"du": "2026-05-01", "au": "2026-04-01"}).status_code, 400)

    def test_portee_des_statistiques(self):
        # Un directeur ne voit que son service ; un agent n'y a pas accès
        directeur = Utilisateur.objects.filter(role="directeur", is_active=True).first()
        self.client.force_authenticate(directeur)
        s = self.client.get("/api/statistiques/utilisateurs/")
        self.assertEqual(s.status_code, 200)
        self.assertEqual(s.data["portee"], "service")
        self.assertEqual({u["service"] for u in s.data["utilisateurs"]}, {directeur.service.nom})
        self.client.force_authenticate(U("c.zoumandji"))
        self.assertEqual(self.client.get("/api/statistiques/utilisateurs/").status_code, 403)
        self.client.force_authenticate(U("h.namsona"))
        self.assertEqual(self.client.get("/api/statistiques/utilisateurs/").data["portee"], "tous")


class SuppressionCompteTests(BaseTests):
    def creer(self, qui="h.namsona", **champs):
        self.client.force_authenticate(U(qui))
        r = self.client.post("/api/admin/utilisateurs/", {"username": "x.nouveau", "nom_affiche": "X Nouveau", "email": "x@sante.example",
                                                           "service": Service.objects.first().pk, "role": "agent",
                                                           "mot_de_passe_initial": "Azerty-12345!", **champs}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        return r.data["id"]

    def test_compte_sans_historique_efface(self):
        pk = self.creer()
        r = self.client.delete(f"/api/admin/utilisateurs/{pk}/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["definitive"])
        self.assertFalse(Utilisateur.objects.filter(pk=pk).exists())
        self.assertTrue(JournalAudit.objects.filter(action="Suppression de compte", objet="x.nouveau").exists())

    def test_compte_avec_historique_retire_mais_conserve(self):
        signataire = U("p.somse")
        self.assertTrue(Etape.objects.filter(signataire=signataire).exists())
        self.client.force_authenticate(U("h.namsona"))
        r = self.client.delete(f"/api/admin/utilisateurs/{signataire.pk}/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertFalse(r.data["definitive"])
        signataire.refresh_from_db()
        self.assertFalse(signataire.is_active)
        self.assertIsNotNone(signataire.supprime_le)
        # Retiré de la liste et de l'annuaire ; ses signatures restent ; connexion refusée
        noms = [u["username"] for u in self.client.get("/api/admin/utilisateurs/", {"page_size": 200}).data["results"]]
        self.assertNotIn("p.somse", noms)
        self.assertIn("p.somse", [u["username"] for u in self.client.get("/api/admin/utilisateurs/", {"supprimes": "1", "page_size": 200}).data["results"]])
        self.assertTrue(Etape.objects.filter(signataire=signataire, statut="signe").exists())
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post("/api/auth/connexion/", {"username": "p.somse", "password": "Demo-MSP-2026!"}).status_code, 401)
        # Réactivé, le compte revient
        self.client.force_authenticate(U("h.namsona"))
        self.client.patch(f"/api/admin/utilisateurs/{signataire.pk}/", {"is_active": True}, format="json")
        signataire.refresh_from_db()
        self.assertIsNone(signataire.supprime_le)

    def test_garde_fous(self):
        self.client.force_authenticate(U("h.namsona"))
        moi = U("h.namsona")
        self.assertIn("propre compte", self.client.delete(f"/api/admin/utilisateurs/{moi.pk}/").data["detail"])
        self.assertEqual(self.client.delete(f"/api/admin/utilisateurs/{U('support.technique').pk}/").status_code, 403)
        # Le super utilisateur ne peut pas supprimer le dernier super administrateur
        self.client.force_authenticate(U("support.technique"))
        r = self.client.delete(f"/api/admin/utilisateurs/{moi.pk}/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("au moins un super administrateur", r.data["detail"])
        # Un directeur n'a pas ce droit
        self.client.force_authenticate(Utilisateur.objects.filter(role="directeur").first())
        self.assertEqual(self.client.delete(f"/api/admin/utilisateurs/{U('c.zoumandji').pk}/").status_code, 403)
