from django.apps import AppConfig


class AlfrescoConfig(AppConfig):
    name = "apps.alfresco"
    label = "alfresco"
    verbose_name = "GED MSP (Alfresco)"

    def ready(self):
        from . import recepteurs  # noqa: F401
