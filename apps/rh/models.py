from datetime import date, timedelta

from django.conf import settings
from django.db import models

from apps.core import parametres
from apps.core.models import Horodatage


class Agent(Horodatage):
    SEXES = [("F", "Féminin"), ("M", "Masculin"), ("", "—")]
    SITUATIONS = [("celibataire", "Célibataire"), ("marie", "Marié(e)"), ("divorce", "Divorcé(e)"), ("veuf", "Veuf / veuve"),
                  ("union", "Union libre")]
    STATUTS = [("actif", "Actif"), ("en_conge", "En congé"), ("mission", "Mission"), ("formation", "Formation"), ("sorti", "Sorti des effectifs")]

    matricule = models.CharField(max_length=20, unique=True)
    nom = models.CharField("nom complet", max_length=150)
    sexe = models.CharField(max_length=1, choices=SEXES, blank=True)
    grade = models.CharField(max_length=120, blank=True)
    service = models.ForeignKey("core.Service", on_delete=models.PROTECT, related_name="agents")
    poste = models.CharField(max_length=150, blank=True)
    statut = models.CharField(max_length=12, choices=STATUTS, default="actif", db_index=True)
    date_entree = models.DateField(null=True, blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    utilisateur = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="agent")
    # État civil et situation administrative
    date_naissance = models.DateField(null=True, blank=True)
    lieu_naissance = models.CharField(max_length=120, blank=True)
    nationalite = models.CharField(max_length=60, blank=True, default="Centrafricaine")
    situation_familiale = models.CharField(max_length=12, choices=SITUATIONS, blank=True)
    nombre_enfants = models.PositiveSmallIntegerField(default=0)
    adresse = models.CharField(max_length=255, blank=True)
    email_personnel = models.EmailField(blank=True)
    personne_a_prevenir = models.CharField(max_length=150, blank=True, help_text="Nom et téléphone")
    numero_cnss = models.CharField("n° CNSS", max_length=30, blank=True)
    corps = models.CharField(max_length=120, blank=True, help_text="Ex. : Médecins, Infirmiers, Administrateurs civils")
    categorie = models.CharField(max_length=10, blank=True, help_text="Ex. : A1, A2, B1, C")
    echelon = models.CharField(max_length=10, blank=True)
    diplome = models.CharField("diplôme le plus élevé", max_length=150, blank=True)
    date_sortie = models.DateField(null=True, blank=True)
    motif_sortie = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return f"{self.matricule} — {self.nom}"

    @property
    def age(self):
        if not self.date_naissance:
            return None
        t = date.today()
        return t.year - self.date_naissance.year - ((t.month, t.day) < (self.date_naissance.month, self.date_naissance.day))

    @property
    def date_retraite(self):
        if not self.date_naissance:
            return None
        n, age = self.date_naissance, parametres.valeur("RH_AGE_RETRAITE")
        try:
            return n.replace(year=n.year + age)
        except ValueError:  # 29 février
            return n.replace(year=n.year + age, day=28)

    @property
    def contrat_en_cours(self):
        return self.contrats.filter(resilie_le__isnull=True).filter(
            models.Q(date_fin__isnull=True) | models.Q(date_fin__gte=date.today())).order_by("-date_debut").first()


class Conge(Horodatage):
    TYPES = [("annuel", "Congé annuel"), ("permission", "Permission exceptionnelle"), ("maladie", "Congé de maladie"),
             ("maternite", "Congé de maternité"), ("paternite", "Congé de paternité")]

    agent = models.ForeignKey(Agent, on_delete=models.PROTECT, related_name="conges")
    type = models.CharField(max_length=20, choices=TYPES, default="annuel")
    du = models.DateField()
    au = models.DateField()
    motif = models.TextField(blank=True)
    circuit = models.OneToOneField("parapheur.Circuit", null=True, blank=True, on_delete=models.PROTECT, related_name="conge")
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "congé"
        constraints = [models.CheckConstraint(condition=models.Q(au__gte=models.F("du")), name="conge_dates_coherentes")]

    @property
    def jours(self):
        return (self.au - self.du).days + 1

    @property
    def statut(self):
        if not self.circuit_id:
            return "en_attente"
        return {"signe": "approuve", "rejete": "rejete"}.get(self.circuit.etat, "en_attente")


class Contrat(Horodatage):
    """Contrat ou acte d'engagement de l'agent. Un seul contrat en cours à la fois ; les renouvellements gardent l'historique."""

    TYPES = [("titulaire", "Fonctionnaire titulaire"), ("cdi", "Contractuel (CDI)"), ("cdd", "Contractuel (CDD)"),
             ("stage", "Stage"), ("vacation", "Vacation / consultance"), ("volontaire", "Volontaire / bénévole")]

    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name="contrats")
    type = models.CharField(max_length=12, choices=TYPES)
    reference = models.CharField(max_length=60, blank=True, help_text="N° du contrat, de l'arrêté ou de la décision")
    date_debut = models.DateField()
    date_fin = models.DateField(null=True, blank=True, help_text="Vide pour un contrat sans terme")
    fin_periode_essai = models.DateField(null=True, blank=True)
    poste = models.CharField(max_length=150, blank=True)
    service = models.ForeignKey("core.Service", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    categorie = models.CharField(max_length=10, blank=True)
    salaire_base = models.DecimalField("salaire de base mensuel (FCFA)", max_digits=12, decimal_places=0, null=True, blank=True)
    financement = models.CharField(max_length=120, blank=True, help_text="Ex. : budget de l'État, projet, partenaire")
    fichier = models.FileField(upload_to="rh/contrats/%Y/", null=True, blank=True)
    renouvelle = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="renouvellements")
    resilie_le = models.DateField(null=True, blank=True)
    motif_resiliation = models.CharField(max_length=255, blank=True)
    observations = models.TextField(blank=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date_debut"]
        constraints = [models.CheckConstraint(condition=models.Q(date_fin__isnull=True) | models.Q(date_fin__gte=models.F("date_debut")),
                                              name="contrat_dates_coherentes")]

    def __str__(self):
        return f"{self.agent.nom} · {self.get_type_display()} · {self.date_debut:%d/%m/%Y}"

    @property
    def etat(self):
        aujourdhui = date.today()
        if self.resilie_le:
            return "resilie"
        if self.date_debut > aujourdhui:
            return "a_venir"
        if self.date_fin and self.date_fin < aujourdhui:
            return "renouvele" if self.renouvellements.exists() else "expire"
        if self.date_fin and self.date_fin <= aujourdhui + timedelta(days=parametres.valeur("RH_ALERTE_CONTRAT_JOURS")):
            return "en_cours" if self.renouvellements.exists() else "a_echeance"
        return "en_cours"


class PieceDossier(Horodatage):
    """Pièce du dossier individuel de l'agent (état civil, diplômes, actes, évaluations...)."""

    CATEGORIES = [("etat_civil", "État civil"), ("diplome", "Diplôme / attestation"), ("acte", "Acte administratif"),
                  ("contrat", "Contrat"), ("evaluation", "Évaluation"), ("autre", "Autre")]

    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name="pieces")
    categorie = models.CharField(max_length=12, choices=CATEGORIES, default="autre")
    titre = models.CharField(max_length=200)
    date_document = models.DateField(null=True, blank=True)
    fichier = models.FileField(upload_to="rh/dossiers/%Y/")
    nom_fichier = models.CharField(max_length=255, blank=True)
    taille = models.PositiveIntegerField(default=0)
    ajoute_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["categorie", "-date_document", "-cree_le"]
        verbose_name = "pièce du dossier"


class MouvementCarriere(Horodatage):
    """Événement de carrière : recrutement, affectation, nomination, avancement, détachement, départ."""

    TYPES = [("recrutement", "Recrutement / prise de service"), ("affectation", "Affectation / mutation"),
             ("nomination", "Nomination à un poste"), ("avancement_grade", "Avancement de grade"),
             ("avancement_echelon", "Avancement d'échelon"), ("detachement", "Détachement"),
             ("disponibilite", "Mise en disponibilité"), ("reintegration", "Réintégration"),
             ("retraite", "Départ à la retraite"), ("demission", "Démission"), ("fin_contrat", "Fin de contrat"),
             ("revocation", "Révocation / licenciement"), ("deces", "Décès")]
    DEPARTS = {"retraite", "demission", "fin_contrat", "revocation", "deces"}

    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name="mouvements")
    type = models.CharField(max_length=20, choices=TYPES)
    date_effet = models.DateField()
    reference_acte = models.CharField("référence de l'acte", max_length=80, blank=True)
    ancien_service = models.ForeignKey("core.Service", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    nouveau_service = models.ForeignKey("core.Service", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ancien_poste = models.CharField(max_length=150, blank=True)
    nouveau_poste = models.CharField(max_length=150, blank=True)
    ancien_grade = models.CharField(max_length=120, blank=True)
    nouveau_grade = models.CharField(max_length=120, blank=True)
    nouvel_echelon = models.CharField(max_length=10, blank=True)
    fichier = models.FileField(upload_to="rh/actes/%Y/", null=True, blank=True)
    observations = models.TextField(blank=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-date_effet", "-cree_le"]
        verbose_name = "mouvement de carrière"


class Formation(Horodatage):
    TYPES = [("continue", "Formation continue"), ("seminaire", "Séminaire / atelier"), ("diplomante", "Formation diplômante"),
             ("stage", "Stage de perfectionnement"), ("en_ligne", "Formation en ligne")]

    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name="formations")
    intitule = models.CharField(max_length=200)
    type = models.CharField(max_length=12, choices=TYPES, default="continue")
    organisme = models.CharField(max_length=150, blank=True)
    lieu = models.CharField(max_length=120, blank=True)
    du = models.DateField()
    au = models.DateField()
    financement = models.CharField(max_length=120, blank=True)
    certificat = models.FileField(upload_to="rh/formations/%Y/", null=True, blank=True)
    observations = models.TextField(blank=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-du"]
        constraints = [models.CheckConstraint(condition=models.Q(au__gte=models.F("du")), name="formation_dates_coherentes")]
