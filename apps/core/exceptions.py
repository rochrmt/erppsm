from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler


class ErreurMetier(Exception):
    """Règle métier non respectée (stock insuffisant, étape déjà traitée...). Renvoie HTTP 400."""

    def __init__(self, message, code="regle_metier", statut=status.HTTP_400_BAD_REQUEST):
        super().__init__(message)
        self.message, self.code, self.statut = message, code, statut


def gestionnaire_exceptions(exc, context):
    if isinstance(exc, ErreurMetier):
        return Response({"detail": exc.message, "code": exc.code}, status=exc.statut)
    if isinstance(exc, DjangoValidationError):
        return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
    return exception_handler(exc, context)
