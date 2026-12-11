from django.apps import AppConfig


class RhConfig(AppConfig):
    name = "apps.rh"
    label = "rh"
    verbose_name = "Ressources humaines"

    def ready(self):
        from . import recepteurs  # noqa: F401
