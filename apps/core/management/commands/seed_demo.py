"""
Données de démonstration (fictives) identiques au prototype front-end.
À NE PAS lancer sur la base de production : utiliser init_referentiel puis créer les vrais comptes.
"""
import io
from datetime import date, datetime, timedelta

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from apps.collaboration.models import Canal, Evenement, Message, Reunion, Tache
from apps.comptes.models import Utilisateur
from apps.core.models import Service
from apps.core.utils import reference, sha256_fichier
from apps.gec.models import Document, PieceJointe, Repertoire
from apps.logistique.models import Article, DemandeMateriel
from apps.parapheur.services import circuit_dossier, creer_circuit, valider_etape
from apps.parc.models import Mission, Vehicule
from apps.rh.models import Agent
from apps.rh.services import creer_conge

# identifiant, nom affiché, prénom, nom, sexe, grade, service, poste, rôle, fonction, statut, date d'entrée
PERSONNES = [
    ("p.somse", "Pierre Somsé", "Pierre", "Somsé", "M", "Membre du Gouvernement", "CAB", "Ministre de la Santé et de la Population", "dg", "MINISTRE", "actif", "2025-01-06"),
    ("g.ndakala", "Dr Gisèle Ndakala", "Gisèle", "Ndakala", "F", "Médecin de santé publique", "SG", "Secrétaire générale", "dg", "SG", "actif", "2009-03-02"),
    ("d.wanikomane", "Dandy Wanikomane", "Dandy", "Wanikomane", "M", "Administrateur civil", "CAB", "Directeur de cabinet", "dg", "DIRCAB", "actif", "2011-07-15"),
    ("p.yangere", "Paul Yangéré", "Paul", "Yangéré", "M", "Administrateur civil", "DRH", "Directeur des ressources humaines", "directeur", "", "actif", "2012-01-10"),
    ("a.banguimbaya", "Aline Bangui-Mbaya", "Aline", "Bangui-Mbaya", "F", "Inspectrice du Trésor", "DAF", "Directrice des affaires financières", "directeur", "", "mission", "2013-09-01"),
    ("s.kosseyo", "Dr Serge Kosseyo", "Serge", "Kosseyo", "M", "Pharmacien", "DPH", "Directeur de la pharmacie", "directeur", "", "actif", "2014-02-17"),
    ("r.feikoumon", "Rodrigue Feïkoumon", "Rodrigue", "Feïkoumon", "M", "Attaché d'administration", "DL", "Directeur de la logistique", "directeur", "", "actif", "2015-05-04"),
    ("p.ouambe", "Prisca Ouambé", "Prisca", "Ouambé", "F", "Secrétaire de direction", "SG", "Assistante de direction", "gestionnaire", "", "actif", "2016-11-21"),
    ("h.namsona", "Hervé Namsona", "Hervé", "Namsona", "M", "Ingénieur informaticien", "SI", "Responsable systèmes", "admin", "", "actif", "2017-03-13"),
    ("c.zoumandji", "Clarisse Zoumandji", "Clarisse", "Zoumandji", "F", "Infirmière d'État", "DEP", "Chargée de suivi-évaluation", "agent", "", "actif", "2017-08-01"),
    ("d.gbazi", "Didier Gbazi", "Didier", "Gbazi", "M", "Chauffeur", "DL", "Chauffeur", "agent", "", "actif", "2018-04-09"),
    ("f.mokpe", "Fabrice Mokpé", "Fabrice", "Mokpé", "M", "Chauffeur", "DL", "Chauffeur", "agent", "", "mission", "2018-10-22"),
    ("s.kotton", "Sandrine Kotton", "Sandrine", "Kotton", "F", "Comptable", "DAF", "Comptable matières", "gestionnaire", "", "actif", "2019-02-04"),
    ("a.dopani", "Arsène Dopani", "Arsène", "Dopani", "M", "Inspecteur de santé", "IG", "Inspecteur général", "directeur", "", "formation", "2019-06-17"),
    ("n.selembi", "Nadège Sélémbi", "Nadège", "Sélémbi", "F", "Gestionnaire RH", "DRH", "Chargée de la carrière", "gestionnaire", "", "actif", "2020-01-06"),
    ("l.yakoma", "Luc Yakoma", "Luc", "Yakoma", "M", "Magasinier", "DL", "Magasinier principal", "gestionnaire", "", "actif", "2021-09-13"),
    ("e.koyassambia", "Esther Koyassambia", "Esther", "Koyassambia", "F", "Documentaliste", "SG", "Responsable du courrier et de l'archivage", "gestionnaire", "", "actif", "2022-03-01"),
]


def pdf_demo(titre, ref):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(60, 780, titre[:80])
    c.setFont("Helvetica", 10)
    c.drawString(60, 760, f"Référence : {ref}")
    c.drawString(60, 740, "Document fictif de démonstration — ERP MSP.")
    for i in range(25):
        c.line(60, 700 - i * 22, 535, 700 - i * 22)
    c.save()
    return ContentFile(buf.getvalue(), name=ref.replace("/", "-") + ".pdf")


class Command(BaseCommand):
    help = "Charge les données de démonstration (fictives). Refuse de s'exécuter si des documents existent déjà."

    def add_arguments(self, parser):
        parser.add_argument("--mot-de-passe", default="Demo-MSP-2026!", help="Mot de passe de tous les comptes de démonstration")
        parser.add_argument("--code-signature", default="1234", help="Code de signature de tous les comptes de démonstration")

    def handle(self, *args, **o):
        # Données fictives : aucune notification par e-mail
        with override_settings(NOTIFICATIONS_EMAIL=False), transaction.atomic():
            self._charger(*args, **o)

    def _charger(self, *args, **o):
        if Document.objects.exists():
            raise CommandError("La base contient déjà des documents : données de démonstration non chargées.")
        call_command("init_referentiel")
        S = {s.code: s for s in Service.objects.all()}
        U = {}
        for (login, aff, pre, nom, sexe, grade, sc, poste, role, fonction, statut, entree) in PERSONNES:
            u = Utilisateur(username=login, nom_affiche=aff, first_name=pre, last_name=nom, service=S[sc], role=role,
                            fonction=fonction, poste=poste, email=f"{login}@sante.example")
            u.set_password(o["mot_de_passe"])
            u.definir_code_signature(o["code_signature"])
            u.save()
            U[login] = u
            Agent.objects.create(matricule=f"MSP-{len(U):05d}", nom=aff, sexe=sexe, grade=grade, service=S[sc], poste=poste,
                                 statut=statut, date_entree=date.fromisoformat(entree), utilisateur=u)
        # Compte technique du super utilisateur (équipe informatique) : sans fiche agent, il n'apparaît pas au personnel
        tech = Utilisateur(username="support.technique", nom_affiche="Support technique ERP", first_name="Support",
                           last_name="technique", service=S["SI"], role="super", poste="Super utilisateur (équipe technique)",
                           email="support.technique@sante.example")
        tech.set_password(o["mot_de_passe"])
        tech.save()
        U[tech.username] = tech
        R = {r.nom: r for r in Repertoire.objects.all()}

        def doc(titre, rep, auteur, statut="archive", conf="interne", pj=()):
            ref = reference("GEC")
            f = pdf_demo(titre, ref)
            d = Document.objects.create(reference=ref, titre=titre, repertoire=R[rep], service=R[rep].service, auteur=U[auteur],
                                        fichier=f, nom_fichier=f.name, type_fichier="PDF", taille=f.size,
                                        empreinte=sha256_fichier(f), statut=statut, confidentialite=conf)
            for nom in pj:
                g = pdf_demo(nom, ref + "-PJ")
                PieceJointe.objects.create(document=d, fichier=g, nom=nom, taille=g.size, type_fichier="PDF",
                                           empreinte=sha256_fichier(g), ajoutee_par=U[auteur])
            return d

        d1 = doc("Arrêté portant nomination des chefs de service", "Cabinet du Ministre", "d.wanikomane", "a_traiter", "restreint",
                 ["Liste_des_chefs_de_service.pdf"])
        doc("Plan de travail annuel 2027 — version 2", "Secrétariat général", "g.ndakala", "brouillon")
        doc("État de paie — octobre 2026", "DRH", "n.selembi", "archive", "confidentiel")
        d4 = doc("Note de service — horaires de travail", "Secrétariat général", "e.koyassambia", "a_traiter", "public")
        d5 = doc("Bon de commande — consommables informatiques", "DAF", "s.kotton", "a_traiter", "interne", ["Facture_proforma.pdf"])
        doc("Rapport d'inventaire — magasin central", "Direction de la Logistique", "l.yakoma")
        doc("Courrier OMS — mission conjointe de supervision", "Courrier arrivé", "e.koyassambia", "a_traiter")
        doc("Liste des médicaments essentiels — mise à jour", "Direction de la Pharmacie", "s.kosseyo", "archive", "public")
        doc("Rapport de suivi-évaluation — 3e trimestre 2026", "Direction des Études et de la Planification", "c.zoumandji")

        code = o["code_signature"]
        c1 = creer_circuit(d1, U["d.wanikomane"], [(U["d.wanikomane"], "signature"), (U["g.ndakala"], "signature"), (U["p.somse"], "signature")], "urgent")
        valider_etape(c1, U["d.wanikomane"], code, mode="importee", image=None, image_base64=_trait())
        c5 = creer_circuit(d5, U["s.kotton"], [(U["a.banguimbaya"], "signature"), (U["g.ndakala"], "signature")])
        valider_etape(c5, U["a.banguimbaya"], code, image_base64=_trait())
        c4 = creer_circuit(d4, U["e.koyassambia"], [(U["g.ndakala"], "signature")])
        valider_etape(c4, U["g.ndakala"], code, image_base64=_trait())

        # Dossier soumis par un agent pour signature du Ministre
        dd = Document.objects.create(reference=reference("DOS"), titre="Demande d'autorisation d'enquête de terrain — couverture vaccinale",
                                     repertoire=R["Direction des Études et de la Planification"], service=S["DEP"], auteur=U["c.zoumandji"],
                                     fichier=pdf_demo("Demande d'autorisation d'enquête", "DOS"), nom_fichier="Demande_autorisation_enquete.pdf",
                                     type_fichier="PDF", nature="sig-min", note="Enquête prévue dans 4 régions sanitaires en janvier 2027.")
        dd.empreinte = sha256_fichier(dd.fichier)
        dd.save()
        creer_circuit(dd, U["c.zoumandji"], circuit_dossier(U["c.zoumandji"], "sig-min"))

        # Dossiers individuels : état civil, contrats, carrière, formations (fictifs)
        from apps.rh.models import Contrat, Formation, MouvementCarriere

        # Personnes réelles (Ministre, Directeur de cabinet) : aucune donnée personnelle inventée
        ETAT = {  # identifiant : (naissance, lieu, situation, enfants, corps, catégorie, échelon, diplôme, contrat, fin de contrat, salaire)
            "g.ndakala": ("1971-09-03", "Bambari", "mariee", 3, "Médecins", "A1", "9", "Doctorat en médecine, master de santé publique", "titulaire", None, 685000),
            "p.yangere": ("1967-03-15", "Bossangoa", "marie", 5, "Administrateurs civils", "A1", "10", "Maîtrise en droit public", "titulaire", None, 610000),
            "a.banguimbaya": ("1978-11-30", "Bangui", "mariee", 2, "Inspecteurs du Trésor", "A1", "7", "Master en finances publiques", "titulaire", None, 590000),
            "s.kosseyo": ("1972-06-08", "Bouar", "marie", 3, "Pharmaciens", "A1", "9", "Doctorat en pharmacie", "titulaire", None, 620000),
            "r.feikoumon": ("1980-01-19", "Bangui", "marie", 2, "Attachés d'administration", "A2", "6", "Licence en gestion", "titulaire", None, 470000),
            "p.ouambe": ("1986-05-27", "Bangui", "celibataire", 1, "Secrétaires", "B1", "5", "BTS secrétariat de direction", "titulaire", None, 290000),
            "h.namsona": ("1988-08-14", "Bimbo", "marie", 2, "Ingénieurs", "A1", "4", "Master en informatique", "cdi", None, 520000),
            "c.zoumandji": ("1990-12-02", "Mbaïki", "celibataire", 0, "Infirmiers", "B1", "4", "Diplôme d'État d'infirmier, licence en santé publique", "cdd", 75, 310000),
            "d.gbazi": ("1984-07-22", "Bangui", "marie", 4, "Personnel d'appui", "C", "5", "Permis C, CAP mécanique", "titulaire", None, 165000),
            "f.mokpe": ("1993-03-09", "Damara", "celibataire", 1, "Personnel d'appui", "C", "2", "Permis C", "cdd", 40, 150000),
            "s.kotton": ("1985-10-11", "Bangui", "mariee", 2, "Comptables", "B1", "5", "BTS comptabilité", "titulaire", None, 300000),
            "a.dopani": ("1966-12-28", "Kaga-Bandoro", "marie", 6, "Inspecteurs de santé", "A1", "10", "Doctorat en médecine", "titulaire", None, 640000),
            "n.selembi": ("1991-04-04", "Bangui", "mariee", 1, "Gestionnaires RH", "B1", "3", "Licence en gestion des ressources humaines", "cdi", None, 330000),
            "l.yakoma": ("1979-09-17", "Sibut", "marie", 3, "Magasiniers", "C", "6", "BEPC, formation logistique", "titulaire", None, 210000),
            "e.koyassambia": ("1995-01-25", "Bangui", "celibataire", 0, "Documentalistes", "B2", "1", "Licence en sciences de l'information", "stage", 120, 75000),
        }
        aujourd = date.today()
        for login, (nais, lieu, sit, enf, corps, cat, ech, dipl, typ, fin, sal) in ETAT.items():
            a = Agent.objects.get(utilisateur=U[login])
            Agent.objects.filter(pk=a.pk).update(date_naissance=date.fromisoformat(nais), lieu_naissance=lieu,
                                                 situation_familiale=sit.replace("mariee", "marie"), nombre_enfants=enf, corps=corps,
                                                 categorie=cat, echelon=ech, diplome=dipl, telephone=f"+236 72 {a.pk:02d} {a.pk * 7 % 100:02d} 18",
                                                 numero_cnss=f"CF-{a.pk:03d}-{a.date_entree.year if a.date_entree else 2020}")
            debut = a.date_entree or date(2020, 1, 1)
            if typ == "cdd":  # contrat d'un an renouvelé, qui arrive à échéance
                c0 = Contrat.objects.create(agent=a, type="cdd", reference=f"CTR/{debut.year}/{a.pk:03d}", date_debut=debut,
                                            date_fin=aujourd - timedelta(days=365 - fin), poste=a.poste, service=a.service,
                                            categorie=cat, salaire_base=sal, financement="Projet d'appui au système de santé")
                Contrat.objects.create(agent=a, type="cdd", reference=f"CTR/{aujourd.year - 1}/{a.pk:03d}-R1", renouvelle=c0,
                                       date_debut=c0.date_fin + timedelta(days=1), date_fin=aujourd + timedelta(days=fin), poste=a.poste,
                                       service=a.service, categorie=cat, salaire_base=sal, financement=c0.financement)
            else:
                Contrat.objects.create(agent=a, type=typ, reference=(f"Arrêté n° {debut.year}/{a.pk:03d}/MSP" if typ == "titulaire"
                                                                     else f"CTR/{debut.year}/{a.pk:03d}"),
                                       date_debut=debut, date_fin=aujourd + timedelta(days=fin) if fin else None, poste=a.poste,
                                       service=a.service, categorie=cat, salaire_base=sal,
                                       financement="Budget de l'État" if typ != "stage" else "Gratification de stage")
            MouvementCarriere.objects.create(agent=a, type="recrutement", date_effet=debut, nouveau_service=a.service,
                                             nouveau_poste=a.poste, nouveau_grade=a.grade, reference_acte=f"Décision n° {debut.year}/{a.pk:03d}")
        MouvementCarriere.objects.create(agent=Agent.objects.get(utilisateur=U["p.yangere"]), type="nomination", date_effet=date(2021, 3, 1),
                                         nouveau_poste="Directeur des ressources humaines", reference_acte="Décret n° 21.084",
                                         ancien_poste="Chef de service du personnel")
        MouvementCarriere.objects.create(agent=Agent.objects.get(utilisateur=U["s.kotton"]), type="avancement_echelon",
                                         date_effet=date(2025, 1, 1), nouvel_echelon="5", ancien_grade="Comptable", reference_acte="Arrêté n° 25.012/MSP/DRH")
        for login, intit, org, lieu, du, au, typ in [
            ("c.zoumandji", "Suivi-évaluation des programmes de santé", "OMS", "Bangui", "2026-03-09", "2026-03-13", "seminaire"),
            ("n.selembi", "Gestion prévisionnelle des emplois et des compétences", "ENAM", "Bangui", "2026-05-18", "2026-05-29", "continue"),
            ("h.namsona", "Administration de serveurs Linux et sauvegardes", "Formation en ligne", "—", "2026-02-02", "2026-02-27", "en_ligne"),
            ("l.yakoma", "Gestion des stocks de médicaments essentiels", "UNICEF", "Bangui", "2026-09-14", "2026-09-18", "continue"),
        ]:
            Formation.objects.create(agent=Agent.objects.get(utilisateur=U[login]), intitule=intit, organisme=org, lieu=lieu,
                                     du=date.fromisoformat(du), au=date.fromisoformat(au), type=typ, financement=org)

        # Congés
        ag = {a.utilisateur.username: a for a in Agent.objects.select_related("utilisateur")}
        cg = creer_conge(ag["c.zoumandji"], "annuel", date(2026, 11, 16), date(2026, 12, 5), "", U["c.zoumandji"])
        for login in ("p.yangere", "d.wanikomane", "p.somse"):
            valider_etape(cg.circuit, U[login], code, image_base64=_trait() if login == "p.somse" else None)
        cg2 = creer_conge(ag["l.yakoma"], "annuel", date(2026, 12, 14), date(2026, 12, 31), "", U["l.yakoma"])
        valider_etape(cg2.circuit, U["p.yangere"], code, observation="Avis favorable.")
        creer_conge(ag["p.ouambe"], "permission", date(2026, 11, 27), date(2026, 11, 28), "Raison familiale", U["p.ouambe"])

        # Logistique
        for code_a, des, cat, u_, q, s_, mag in [
            ("LOG-001", "Rame de papier A4 80 g", "Fournitures de bureau", "rame", 46, 60, "Magasin central"),
            ("LOG-002", "Cartouche toner HP 26A", "Consommables informatiques", "unité", 4, 10, "Magasin central"),
            ("LOG-003", "Stylos à bille (boîte de 50)", "Fournitures de bureau", "boîte", 22, 10, "Magasin central"),
            ("LOG-004", "Carburant gasoil (bons)", "Carburant", "litre", 1850, 1000, "Dépôt carburant"),
            ("LOG-005", "Ordinateur portable", "Équipements informatiques", "unité", 7, 3, "Magasin central"),
            ("LOG-006", "Onduleur 1500 VA", "Équipements informatiques", "unité", 2, 4, "Magasin central"),
            ("LOG-009", "Kit Starlink standard", "Connectivité", "kit", 5, 2, "Magasin central"),
        ]:
            Article.objects.create(code=code_a, designation=des, categorie=cat, unite=u_, quantite=q, seuil=s_, magasin=mag)
        DemandeMateriel.objects.create(demandeur=U["n.selembi"], service=S["DRH"], article=Article.objects.get(code="LOG-002"), quantite=2)
        DemandeMateriel.objects.create(demandeur=U["p.ouambe"], service=S["SG"], article=Article.objects.get(code="LOG-001"), quantite=10)

        # Parc
        auj = timezone.localdate()
        for im, t, mod, sc, ch, km, vid, assur, carb, etat in [
            ("MSP 001 AA", "auto", "Toyota Land Cruiser 200", "CAB", "d.gbazi", 84250, 85000, "2027-03-31", 70, "disponible"),
            ("MSP 007 AB", "auto", "Toyota Land Cruiser 79 Pick-up", "DL", "f.mokpe", 132400, 135000, "2026-12-05", 40, "en_mission"),
            ("MSP 012 AC", "auto", "Toyota Hilux", "SG", "d.gbazi", 61900, 62000, "2027-06-30", 85, "disponible"),
            ("MSP 019 AD", "auto", "Toyota Prado", "IG", None, 148700, 150000, "2026-11-30", 15, "en_panne"),
            ("MSP 101 MA", "moto", "Yamaha AG 100", "SG", "l.yakoma", 23100, 24000, "2027-01-31", 60, "disponible"),
            ("MSP 108 MB", "moto", "Honda XL 125", "DPH", None, 15400, 18000, "2027-04-30", 90, "en_mission"),
        ]:
            Vehicule.objects.create(immatriculation=im, type=t, modele=mod, service_affectation=S[sc], chauffeur=ag.get(ch) if ch else None,
                                    kilometrage=km, prochaine_vidange_km=vid, fin_assurance=date.fromisoformat(assur),
                                    niveau_carburant=carb, etat=etat)
        Mission.objects.create(vehicule=Vehicule.objects.get(immatriculation="MSP 007 AB"), destination="Berbérati", objet="Livraison de kits Starlink",
                               du=auj - timedelta(days=2), au=auj + timedelta(days=3), service_demandeur=S["DL"], demandeur=U["r.feikoumon"], statut="en_cours")
        Mission.objects.create(destination="Mbaïki", objet="Recensement du personnel de la région sanitaire", du=auj + timedelta(days=9),
                               au=auj + timedelta(days=10), service_demandeur=S["DRH"], demandeur=U["p.yangere"], statut="demandee")

        # Collaboration
        Tache.objects.create(titre="Valider le plan de travail annuel 2027", assignee=U["g.ndakala"], creee_par=U["g.ndakala"], echeance=auj + timedelta(days=2), priorite="haute", statut="en_cours")
        Tache.objects.create(titre="Préparer le dossier du conseil de cabinet", assignee=U["p.ouambe"], creee_par=U["g.ndakala"], echeance=auj + timedelta(days=1), priorite="haute")
        Tache.objects.create(titre="Relancer l'assurance du véhicule MSP 019 AD", assignee=U["r.feikoumon"], creee_par=U["g.ndakala"], echeance=auj + timedelta(days=5))
        tz = timezone.get_current_timezone()
        def dt(j, h, m=0):
            return datetime.combine(auj + timedelta(days=j), datetime.min.time()).replace(hour=h, minute=m, tzinfo=tz)
        e = Evenement.objects.create(titre="Réunion de coordination des directeurs", debut=dt(0, 8, 30), fin=dt(0, 10), lieu="Salle de conférence", cree_par=U["g.ndakala"])
        e.participants.set([U[k] for k in ("g.ndakala", "d.wanikomane", "p.yangere", "a.banguimbaya", "s.kosseyo", "r.feikoumon", "a.dopani", "h.namsona")])
        Evenement.objects.create(titre="Assemblée générale du personnel", debut=dt(4, 15), fin=dt(4, 16, 30), lieu="Grande salle", type="interne", pour_tous=True, cree_par=U["g.ndakala"])
        r = Reunion.objects.create(titre="Comité de pilotage connectivité des sites", debut=dt(3, 14), duree_minutes=90, organisateur=U["h.namsona"])
        r.participants.set([U[k] for k in ("h.namsona", "g.ndakala", "r.feikoumon", "a.banguimbaya")])
        ev = Evenement.objects.create(titre=r.titre, debut=r.debut, fin=r.debut + timedelta(minutes=90), lieu="Visioconférence", cree_par=U["h.namsona"], reunion=r)
        ev.participants.set(r.participants.all())
        gen = Canal.objects.get(code="general")
        Message.objects.create(canal=gen, auteur=U["e.koyassambia"], texte="Bonjour à tous. La note de service sur les horaires est disponible dans la GEC.")
        Message.objects.create(canal=gen, auteur=U["h.namsona"], texte="Rappel : maintenance du réseau ce vendredi de 17 h à 19 h.")
        Message.objects.create(canal=Canal.objects.get(code="cabinet-sg"), auteur=U["d.wanikomane"], texte="Le Ministre souhaite l'arrêté de nomination avant le conseil de demain.")
        Message.objects.create(auteur=U["d.wanikomane"], destinataire=U["g.ndakala"], texte="Pouvez-vous me confirmer votre présence à l'audience OMS ?")

        # Alertes du jour (contrats, retraites, stock bas, assurances, vidanges) : notifications dans l'application
        transaction.on_commit(lambda: __import__("apps.notifications.alertes", fromlist=["x"]).alertes_quotidiennes())

        self.stdout.write(self.style.SUCCESS(
            f"Données de démonstration chargées : {len(U)} comptes (mot de passe : {o['mot_de_passe']}, code de signature : {code})."))


def _trait():
    """Petite signature manuscrite factice (PNG en base64) pour les données de démonstration."""
    import base64

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (420, 140), "white")
    d = ImageDraw.Draw(im)
    d.line([(20, 100), (90, 40), (150, 110), (230, 45), (300, 105), (400, 70)], fill=(20, 48, 107), width=5)
    b = io.BytesIO()
    im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
