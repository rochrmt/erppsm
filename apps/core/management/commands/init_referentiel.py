from django.core.management.base import BaseCommand
from django.db import transaction

from apps.collaboration.models import Canal
from apps.core.models import Service
from apps.gec.models import Repertoire

SERVICES = [
    ("CAB", "Cabinet du Ministre"), ("SG", "Secrétariat général"), ("IG", "Inspection générale"),
    ("DRH", "Direction des ressources humaines"), ("DAF", "Direction des affaires financières"),
    ("DPH", "Direction de la Pharmacie"), ("DL", "Direction de la Logistique"),
    ("DEP", "Direction des Études et de la Planification"), ("SI", "Service informatique"),
]
REPERTOIRES = [
    ("Cabinet du Ministre", "CAB"), ("Secrétariat général", "SG"), ("Courrier arrivé", "SG"), ("Courrier départ", "SG"),
    ("Inspection générale", "IG"), ("DRH", "DRH"), ("DAF", "DAF"), ("Direction de la Pharmacie", "DPH"),
    ("Direction de la Logistique", "DL"), ("Direction des Études et de la Planification", "DEP"), ("Service informatique", "SI"),
]
CANAUX = [
    ("general", "général", True, [], False), ("cabinet-sg", "cabinet-sg", False, ["CAB", "SG"], False),
    ("drh", "drh", False, ["DRH"], True), ("logistique", "logistique-parc", False, ["DL"], True),
    ("daf", "daf", False, ["DAF"], True), ("pharmacie", "pharmacie", False, ["DPH"], False),
    ("ig", "inspection-generale", False, ["IG"], False), ("dep", "etudes-planification", False, ["DEP"], False),
    ("informatique", "informatique", False, ["SI"], False),
]


class Command(BaseCommand):
    help = "Crée le référentiel de base (services, répertoires de la GEC, canaux). Sans risque en production : idempotent."

    @transaction.atomic
    def handle(self, *args, **opts):
        svc = {}
        for code, nom in SERVICES:
            svc[code], _ = Service.objects.update_or_create(code=code, defaults={"nom": nom})
        for nom, code in REPERTOIRES:
            Repertoire.objects.update_or_create(nom=nom, defaults={"service": svc[code]})
        for code, nom, tous, services, dg in CANAUX:
            c, _ = Canal.objects.update_or_create(code=code, defaults={"nom": nom, "pour_tous": tous, "direction_generale": dg})
            c.services.set([svc[s] for s in services])
        self.stdout.write(self.style.SUCCESS(f"{len(SERVICES)} services, {len(REPERTOIRES)} répertoires, {len(CANAUX)} canaux."))
