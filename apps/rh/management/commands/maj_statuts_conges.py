from django.core.management.base import BaseCommand

from apps.rh.services import mettre_a_jour_statuts


class Command(BaseCommand):
    help = "Met à jour la situation des agents selon les congés approuvés (à planifier chaque jour)."

    def handle(self, *args, **opts):
        n1, n2 = mettre_a_jour_statuts()
        self.stdout.write(self.style.SUCCESS(f"{n1} agent(s) passé(s) en congé, {n2} remis en activité."))
