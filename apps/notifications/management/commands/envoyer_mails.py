from django.core.management.base import BaseCommand

from apps.notifications.services import envoyer_en_attente


class Command(BaseCommand):
    help = "Envoie les e-mails de notification en attente (et renvoie ceux qui ont échoué)."

    def handle(self, *args, **o):
        ok, ko = envoyer_en_attente()
        if ok or ko:
            self.stdout.write(f"E-mails envoyés : {ok}, en échec : {ko}")
