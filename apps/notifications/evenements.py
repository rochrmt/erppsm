"""Contenu des notifications envoyées par e-mail, par type d'événement."""
from django.utils import timezone

from .services import notifier


def _conge(circuit):
    return getattr(circuit, "conge", None) if circuit.document.nature == "conge" else None


def _quand(dt):
    return timezone.localtime(dt).strftime("%d/%m/%Y à %H:%M")


# ---------- Parapheur et congés ----------

def etape_a_traiter(etape):
    c, d, u = etape.circuit, etape.circuit.document, etape.signataire
    quoi = "votre visa" if etape.action == "visa" else "votre signature"
    cg = _conge(c)
    if cg:
        sujet = f"Demande de congé à {'viser' if etape.action == 'visa' else 'signer'} : {cg.agent.nom}"
        lignes = [f"Bonjour {u.nom_complet},",
                  f"La demande de congé de {cg.agent.nom} ({cg.get_type_display().lower()} du {cg.du:%d/%m/%Y} au {cg.au:%d/%m/%Y}, "
                  f"{cg.jours} jours) attend {quoi}.",
                  f"Étape {etape.ordre} sur {c.etapes.count()} du circuit."]
    else:
        sujet = f"{'Visa' if etape.action == 'visa' else 'Signature'} demandé{'' if etape.action == 'visa' else 'e'} : {d.titre}"
        lignes = [f"Bonjour {u.nom_complet},",
                  f"{c.initiateur.nom_complet} ({c.service.nom if c.service_id else ''}) vous transmet « {d.titre} » "
                  f"(référence {d.reference}) pour {quoi}.",
                  "Dossier urgent." if c.urgence == "urgent" else "",
                  f"Étape {etape.ordre} sur {c.etapes.count()} du circuit."]
    notifier([u], "conge" if cg else "parapheur", sujet, lignes, chemin="#signature", bouton="Ouvrir le parapheur")


def circuit_termine(circuit):
    d, cg = circuit.document, _conge(circuit)
    if cg:
        dest = [cg.agent.utilisateur, cg.cree_par]
        sujet = "Votre demande de congé est approuvée"
        lignes = [f"La demande de congé de {cg.agent.nom} ({cg.get_type_display().lower()} du {cg.du:%d/%m/%Y} au {cg.au:%d/%m/%Y}) "
                  "a été approuvée et signée par le Ministre.",
                  f"Code de vérification de la décision : {circuit.code}."]
        chemin = "#rh"
    else:
        dest = [circuit.initiateur, d.auteur]
        etat = {"val-sg": "validé"}.get(d.nature, "signé")
        sujet = f"Document {etat} : {d.titre}"
        lignes = [f"« {d.titre} » (référence {d.reference}) a été {etat} : le circuit est terminé.",
                  f"Le document signé, avec le QR code de vérification (code {circuit.code}), est disponible dans l'ERP."]
        chemin = "#dossiers" if d.nature else "#ged"
    notifier(dest, "conge" if cg else "parapheur", sujet, lignes, chemin=chemin)


def circuit_rejete(circuit, etape):
    d, cg = circuit.document, _conge(circuit)
    if cg:
        dest = [cg.agent.utilisateur, cg.cree_par]
        sujet = "Votre demande de congé est refusée"
        lignes = [f"La demande de congé de {cg.agent.nom} du {cg.du:%d/%m/%Y} au {cg.au:%d/%m/%Y} a été refusée "
                  f"par {etape.signataire.nom_complet} ({etape.signataire.poste}).", f"Motif : {etape.motif_rejet}"]
        chemin = "#rh"
    else:
        dest = [circuit.initiateur, d.auteur]
        sujet = f"Document rejeté : {d.titre}"
        lignes = [f"« {d.titre} » (référence {d.reference}) a été rejeté par {etape.signataire.nom_complet} "
                  f"({etape.signataire.poste}).", f"Motif : {etape.motif_rejet}",
                  "Corrigez le dossier puis soumettez-le de nouveau."]
        chemin = "#dossiers" if d.nature else "#ged"
    notifier(dest, "conge" if cg else "parapheur", sujet, lignes, chemin=chemin)


# ---------- Collaboration ----------

def tache_assignee(tache, par):
    lignes = [f"{par.nom_complet} vous a confié une tâche : « {tache.titre} ».",
              tache.description[:500] if tache.description else "",
              f"Échéance : {tache.echeance:%d/%m/%Y}." if tache.echeance else "",
              f"Priorité : {tache.get_priorite_display().lower()}."]
    notifier([tache.assignee], "tache", f"Nouvelle tâche : {tache.titre}", lignes, chemin="#taches", exclure=[par])


def invitation_agenda(evt, par, invites):
    lignes = [f"{par.nom_complet} vous invite : « {evt.titre} ».",
              f"Le {timezone.localtime(evt.debut):%d/%m/%Y}, de {timezone.localtime(evt.debut):%H:%M} à {timezone.localtime(evt.fin):%H:%M}.",
              f"Lieu : {evt.lieu}." if evt.lieu else ""]
    notifier(invites, "agenda", f"Invitation : {evt.titre}", lignes, chemin="#agenda", bouton="Voir mon agenda", exclure=[par])


def rendez_vous_modifie(evt, par, invites, changements):
    noms = {"debut": "l'horaire", "fin": "l'horaire", "lieu": "le lieu", "titre": "l'objet"}
    quoi = ", ".join(dict.fromkeys(noms[c] for c in changements))
    lignes = [f"{par.nom_complet} a modifié le rendez-vous « {evt.titre} » ({quoi}).",
              f"Nouvel horaire : le {timezone.localtime(evt.debut):%d/%m/%Y}, de {timezone.localtime(evt.debut):%H:%M} "
              f"à {timezone.localtime(evt.fin):%H:%M}.",
              f"Lieu : {evt.lieu}." if evt.lieu else "",
              f"Lien de la visioconférence : {evt.reunion.lien}" if evt.reunion_id else ""]
    notifier(invites, "agenda", f"Rendez-vous modifié : {evt.titre}", lignes, chemin="#agenda", bouton="Voir mon agenda", exclure=[par])


def rendez_vous_annule(evt, par, invites):
    lignes = [f"{par.nom_complet} a annulé votre participation au rendez-vous « {evt.titre} » "
              f"du {timezone.localtime(evt.debut):%d/%m/%Y} à {timezone.localtime(evt.debut):%H:%M}.",
              "Il a été retiré de votre agenda."]
    notifier(invites, "agenda", f"Rendez-vous annulé : {evt.titre}", lignes, chemin="#agenda", bouton="Voir mon agenda", exclure=[par])


def invitation_reunion(r, par, invites):
    lignes = [f"{par.nom_complet} vous invite à une réunion en visioconférence : « {r.titre} ».",
              f"Le {_quand(r.debut)}, durée {r.duree_minutes} minutes.",
              f"Lien de la salle : {r.lien}",
              "La salle s'ouvre aussi depuis le module Réunions de l'ERP."]
    notifier(invites, "reunion", f"Réunion en visioconférence : {r.titre}", lignes, chemin="#reunions", bouton="Ouvrir les réunions",
             exclure=[par])


def message_direct(m):
    """Un e-mail au plus toutes les 30 minutes par correspondant, pour ne pas inonder la boîte."""
    from datetime import timedelta

    apercu = (m.texte[:300] + ("…" if len(m.texte) > 300 else "")) if m.texte else ""
    lignes = [f"{m.auteur.nom_complet} vous a écrit dans la messagerie de l'ERP.",
              f"« {apercu} »" if apercu else "",
              f"Fichier joint : {m.nom_fichier}" if m.nom_fichier else ""]
    notifier([m.destinataire], "message", f"Nouveau message de {m.auteur.nom_complet}", lignes, chemin="#messagerie",
             bouton="Répondre", cle=f"dm:{m.auteur_id}", delai_doublon=timedelta(minutes=30))
