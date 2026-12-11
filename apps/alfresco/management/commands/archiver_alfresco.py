from django.core.management.base import BaseCommand

from apps.alfresco import services
from apps.alfresco.client import Client, ErreurAlfresco


class Command(BaseCommand):
    help = "Dépose dans Alfresco les documents signés en attente (--rattraper : aussi ceux signés avant la mise en service)."

    def add_arguments(self, parser):
        parser.add_argument("--tester", action="store_true", help="Vérifie seulement la connexion à Alfresco")
        parser.add_argument("--rattraper", action="store_true", help="Met en file les documents signés jamais archivés")
        parser.add_argument("--relancer", action="store_true", help="Remet en file les dépôts en échec")

    def handle(self, *args, **o):
        if not services.configure():
            self.stderr.write("Alfresco n'est pas configuré : renseignez ALFRESCO_URL, ALFRESCO_UTILISATEUR et ALFRESCO_MOT_DE_PASSE.")
            return
        if o["tester"]:
            try:
                self.stdout.write(f"Connexion réussie : {Client().version()}")
            except ErreurAlfresco as e:
                self.stderr.write(str(e))
            return
        if o["rattraper"]:
            self.stdout.write(f"{services.rattraper()} document(s) signé(s) mis en file.")
        if o["relancer"]:
            self.stdout.write(f"{services.relancer()} dépôt(s) remis en file.")
        total_ok = total_ko = 0
        while True:
            ok, ko = services.archiver_en_attente()
            total_ok, total_ko = total_ok + ok, total_ko + ko
            if not ok or ko:
                break
        self.stdout.write(f"Déposés : {total_ok}, échecs : {total_ko}.")
