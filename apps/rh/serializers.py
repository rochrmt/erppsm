from django.conf import settings
from rest_framework import serializers

from apps.core import droits

from .models import Agent, Conge, Contrat, Formation, MouvementCarriere, PieceDossier


def est_drh(user):
    """Écriture au fichier du personnel : DRH (portée « tous les services »)."""
    n, p = droits.droit(user, "rh")
    return n >= droits.ECRITURE and p == "tous"


def _taille_max(f):
    if f and f.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise serializers.ValidationError(f"Fichier trop volumineux (maximum {settings.MAX_UPLOAD_MB} Mo).")
    return f


class AgentSerializer(serializers.ModelSerializer):
    service_nom = serializers.CharField(source="service.nom", read_only=True)
    statut_libelle = serializers.CharField(source="get_statut_display", read_only=True)
    situation_libelle = serializers.CharField(source="get_situation_familiale_display", read_only=True)
    age = serializers.IntegerField(read_only=True)
    date_retraite = serializers.DateField(read_only=True)
    contrat_type = serializers.SerializerMethodField()

    class Meta:
        model = Agent
        fields = ["id", "matricule", "nom", "sexe", "grade", "service", "service_nom", "poste", "statut", "statut_libelle",
                  "date_entree", "telephone", "utilisateur", "date_naissance", "lieu_naissance", "nationalite",
                  "situation_familiale", "situation_libelle", "nombre_enfants", "adresse", "email_personnel",
                  "personne_a_prevenir", "numero_cnss", "corps", "categorie", "echelon", "diplome", "date_sortie",
                  "motif_sortie", "age", "date_retraite", "contrat_type"]
        read_only_fields = ["date_sortie", "motif_sortie"]

    def get_contrat_type(self, a):
        c = a.contrat_en_cours
        return c.get_type_display() if c else None


class CongeSerializer(serializers.ModelSerializer):
    agent_nom = serializers.CharField(source="agent.nom", read_only=True)
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    jours = serializers.IntegerField(read_only=True)
    statut = serializers.CharField(read_only=True)
    etape_courante = serializers.SerializerMethodField()
    circuit_id = serializers.IntegerField(source="circuit.pk", read_only=True)
    code_verification = serializers.CharField(source="circuit.code", read_only=True)
    agent = serializers.PrimaryKeyRelatedField(queryset=Agent.objects.all(), required=False)

    class Meta:
        model = Conge
        fields = ["id", "agent", "agent_nom", "type", "type_libelle", "du", "au", "jours", "motif", "statut",
                  "etape_courante", "circuit_id", "code_verification", "cree_le"]

    def get_etape_courante(self, obj):
        e = obj.circuit.etape_courante if obj.circuit_id else None
        if not e:
            return None
        return {"signataire": e.signataire.nom_complet, "action": e.action, "ordre": e.ordre, "total": obj.circuit.etapes.count()}


class FichierMixin:
    """Adresse de téléchargement protégée au lieu du chemin du fichier."""

    url_base = ""
    champ_fichier = "fichier"

    def get_url_fichier(self, o):
        return f"/api/rh/{self.url_base}/{o.pk}/fichier/" if getattr(o, self.champ_fichier) else None


class ContratSerializer(FichierMixin, serializers.ModelSerializer):
    url_base = "contrats"
    agent_nom = serializers.CharField(source="agent.nom", read_only=True)
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    service_nom = serializers.CharField(source="service.nom", read_only=True, default=None)
    etat = serializers.CharField(read_only=True)
    url_fichier = serializers.SerializerMethodField()
    fichier = serializers.FileField(write_only=True, required=False, allow_null=True, validators=[_taille_max])

    class Meta:
        model = Contrat
        fields = ["id", "agent", "agent_nom", "type", "type_libelle", "reference", "date_debut", "date_fin", "fin_periode_essai",
                  "poste", "service", "service_nom", "categorie", "salaire_base", "financement", "fichier", "url_fichier",
                  "renouvelle", "resilie_le", "motif_resiliation", "observations", "etat", "cree_le"]
        read_only_fields = ["renouvelle", "resilie_le", "motif_resiliation"]

    def validate(self, a):
        debut = a.get("date_debut", getattr(self.instance, "date_debut", None))
        fin = a.get("date_fin", getattr(self.instance, "date_fin", None))
        if debut and fin and fin < debut:
            raise serializers.ValidationError("La date de fin précède la date de début.")
        t = a.get("type", getattr(self.instance, "type", None))
        if t in ("cdd", "stage", "vacation") and not fin:
            raise serializers.ValidationError({"date_fin": "Obligatoire pour ce type de contrat."})
        return a

    def to_representation(self, o):
        d = super().to_representation(o)
        u = self.context["request"].user
        # Le salaire n'est visible que de la DRH et de l'agent lui-même
        if not (est_drh(u) or o.agent.utilisateur_id == u.pk):
            d["salaire_base"] = None
        return d


class PieceDossierSerializer(FichierMixin, serializers.ModelSerializer):
    url_base = "pieces"
    categorie_libelle = serializers.CharField(source="get_categorie_display", read_only=True)
    url_fichier = serializers.SerializerMethodField()
    fichier = serializers.FileField(write_only=True, validators=[_taille_max])
    ajoute_par_nom = serializers.CharField(source="ajoute_par.nom_complet", read_only=True, default=None)

    class Meta:
        model = PieceDossier
        fields = ["id", "agent", "categorie", "categorie_libelle", "titre", "date_document", "fichier", "url_fichier",
                  "nom_fichier", "taille", "ajoute_par_nom", "cree_le"]
        read_only_fields = ["nom_fichier", "taille"]


class MouvementSerializer(FichierMixin, serializers.ModelSerializer):
    url_base = "mouvements"
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    ancien_service_nom = serializers.CharField(source="ancien_service.nom", read_only=True, default=None)
    nouveau_service_nom = serializers.CharField(source="nouveau_service.nom", read_only=True, default=None)
    url_fichier = serializers.SerializerMethodField()
    fichier = serializers.FileField(write_only=True, required=False, allow_null=True, validators=[_taille_max])

    class Meta:
        model = MouvementCarriere
        fields = ["id", "agent", "type", "type_libelle", "date_effet", "reference_acte", "ancien_service", "ancien_service_nom",
                  "nouveau_service", "nouveau_service_nom", "ancien_poste", "nouveau_poste", "ancien_grade", "nouveau_grade",
                  "nouvel_echelon", "fichier", "url_fichier", "observations", "cree_le"]
        read_only_fields = ["ancien_service", "ancien_poste", "ancien_grade"]


class FormationSerializer(FichierMixin, serializers.ModelSerializer):
    url_base = "formations"
    champ_fichier = "certificat"
    agent_nom = serializers.CharField(source="agent.nom", read_only=True)
    type_libelle = serializers.CharField(source="get_type_display", read_only=True)
    url_fichier = serializers.SerializerMethodField()
    certificat = serializers.FileField(write_only=True, required=False, allow_null=True, validators=[_taille_max])
    jours = serializers.SerializerMethodField()

    class Meta:
        model = Formation
        fields = ["id", "agent", "agent_nom", "intitule", "type", "type_libelle", "organisme", "lieu", "du", "au", "jours",
                  "financement", "certificat", "url_fichier", "observations", "cree_le"]

    def get_jours(self, f):
        return (f.au - f.du).days + 1

    def validate(self, a):
        du, au = a.get("du", getattr(self.instance, "du", None)), a.get("au", getattr(self.instance, "au", None))
        if du and au and au < du:
            raise serializers.ValidationError("La date de fin précède la date de début.")
        return a
