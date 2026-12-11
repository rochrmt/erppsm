import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from apps.alfresco.services import archiver_en_attente
from apps.notifications.services import envoyer_en_attente, purger


class Command(BaseCommand):
    help = ("Tâches périodiques : envoi des e-mails et dépôts dans Alfresco toutes les minutes ; une fois par jour, statuts de congé, "
            "alertes RH (contrats à échéance, retraites) et purge des e-mails envoyés.")

    def add_arguments(self, parser):
        parser.add_argument("--intervalle", type=int, default=60, help="Secondes entre deux envois d'e-mails")

    def handle(self, *args, **o):
        dernier_jour = None
        self.stdout.write("Planificateur démarré.")
        while True:
            try:
                ok, ko = envoyer_en_attente()
                if ok or ko:
                    self.stdout.write(f"{timezone.localtime():%d/%m %H:%M} e-mails envoyés : {ok}, en échec : {ko}")
                ok, ko = archiver_en_attente()
                if ok or ko:
                    self.stdout.write(f"{timezone.localtime():%d/%m %H:%M} documents déposés dans Alfresco : {ok}, en échec : {ko}")
                jour = timezone.localdate()
                if jour != dernier_jour:
                    call_command("maj_statuts_conges")
                    from apps.notifications.alertes import alertes_quotidiennes

                    alertes_quotidiennes()  # contrats, retraites, stock bas, assurances, vidanges
                    purger()
                    dernier_jour = jour
            except Exception as e:  # on ne s'arrête jamais : nouvel essai au tour suivant
                self.stderr.write(f"Erreur du planificateur : {e}")
            finally:
                close_old_connections()
            time.sleep(o["intervalle"])
