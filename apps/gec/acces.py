from django.db.models import Q

from apps.core import droits


def filtre_documents_visibles(user):
    """Documents visibles : portée GEC, dossiers soumis dans sa portée, ou circuits où l'on intervient."""
    q = droits.filtre_portee(user, "gec", "service", "auteur")
    q |= Q(nature__gt="") & droits.filtre_portee(user, "dossiers", "service", "auteur")
    q |= Q(circuits__initiateur=user) | Q(circuits__etapes__signataire=user)
    return q


def peut_voir(user, document):
    from .models import Document

    return Document.objects.filter(filtre_documents_visibles(user), pk=document.pk).exists()


def peut_modifier(user, document):
    return document.auteur_id == user.pk or (
        droits.peut(user, "gec", droits.ECRITURE) and droits.dans_portee(user, "gec", document.service_id, document.auteur_id)
    )
