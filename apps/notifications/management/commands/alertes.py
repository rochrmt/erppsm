from django.core.management.base import BaseCommand

from apps.notifications.alertes import alertes_quotidiennes


class Command(BaseCommand):
    help = "Lance la tournée d'alertes (RH, stock, parc) : notifications dans l'application et par e-mail."

    def handle(self, *args, **o):
        self.stdout.write(f"Alertes : {alertes_quotidiennes()}")
