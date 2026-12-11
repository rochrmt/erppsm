# ERP MSP — Back-end (Django + PostgreSQL)

API de l'ERP du Ministère de la Santé et de la Population (République centrafricaine), niveau central.
Elle reprend toutes les règles du prototype : comptes et droits par service, GEC, parapheur avec visas et
signatures, QR code de vérification, dossiers soumis au Ministère, congés (DRH → Directeur de cabinet → Ministre),
logistique, parc auto et moto, tâches, agenda, messagerie et réunions Jitsi.

- **Langage et cadriciel** : Python 3.12, Django 5.1, Django REST Framework
- **Base de données** : PostgreSQL 16
- **Authentification** : jetons JWT (connexion, rafraîchissement, déconnexion avec révocation)
- **PDF et QR code** : ReportLab et pypdf (aucun service externe)
- **Déploiement** : Docker Compose (PostgreSQL, API sous Gunicorn, Nginx, tâche quotidienne)

---

## 1. Installation sur le serveur

Prérequis : un serveur Linux (Ubuntu 22.04 ou 24.04 conseillé, 4 Go de RAM, 2 cœurs, 50 Go de disque)
avec Docker et le plugin Docker Compose.

```bash
# 1. Copier le projet sur le serveur
sudo mkdir -p /opt/erp-msp && cd /opt/erp-msp
# (copier ici le contenu de l'archive)

# 2. Créer le fichier de configuration et le remplir
cp .env.example .env
nano .env        # clé secrète, mot de passe PostgreSQL, nom de domaine...

# 3. Construire et démarrer
docker compose up -d --build

# 4. Créer le super utilisateur (équipe technique) : il ouvre ensuite le compte du super administrateur
#    du Ministère et les autres comptes, et règle les paramètres techniques
docker compose exec web python manage.py createsuperuser
```

Au démarrage, le conteneur `web` applique les migrations et crée le référentiel de base :
9 services, 11 répertoires de la GEC et 9 canaux de discussion (commande `init_referentiel`, sans risque si elle est relancée).

Vérifier que tout fonctionne :

- `http://ADRESSE/sante/` → `{"statut": "ok"}`
- `http://ADRESSE/api/docs/` → documentation interactive de l'API
- `http://ADRESSE/admin/` → administration Django

### Données de démonstration (serveur de test uniquement)

```bash
docker compose exec web python manage.py seed_demo
```

Cette commande crée 18 comptes fictifs (mêmes personnes que le prototype, plus le super utilisateur `support.technique`). Le mot de passe de tous les comptes est
`Demo-MSP-2026!` et leur code de signature `1234`. Elle refuse de s'exécuter si la base contient déjà des documents.
**Ne pas l'utiliser en production.**

### Mise en production réelle

1. Le **super utilisateur** ouvre le compte du **super administrateur** du Ministère ; l'un ou l'autre crée ensuite les
   comptes réels dans l'application (menu « Utilisateurs & droits ») ou via `/admin/`.
   Chaque compte a un service, un rôle et une **adresse e-mail** (obligatoire, unique) : l'utilisateur reçoit un e-mail
   d'ouverture de compte avec son identifiant ; le mot de passe initial lui est remis par l'administration de l'ERP.
   Les utilisateurs ne peuvent pas changer eux-mêmes leur adresse e-mail.
2. Attribuer les **fonctions** `MINISTRE`, `DIRCAB` et `SG` : ce sont elles qui construisent les circuits automatiques.
   Il faut aussi un compte de rôle « Directeur » à la DRH, pour le circuit des congés.
3. Relier chaque compte à sa fiche agent (RH → agents → champ « utilisateur »), sinon l'agent ne peut pas demander de congé.
4. Chaque signataire définit son **code de signature** (4 à 8 chiffres) dans son profil, et peut enregistrer l'image de sa signature.

### Notifications dans l'application

Chaque alerte apparaît aussi dans l'application : une **cloche** en haut de l'écran affiche le nombre de notifications
non lues ; un clic ouvre la liste (toutes / non lues) et chaque notification mène à la bonne page. L'application
interroge le serveur toutes les 30 secondes : une nouvelle notification fait sonner la cloche et s'affiche en bandeau ;
si l'utilisateur l'autorise, le navigateur l'affiche aussi quand l'onglet n'est pas au premier plan.

Ces notifications ne dépendent pas de l'adresse e-mail ni de la préférence « e-mails » du profil. API :
`GET /api/notifications/` (`?non_lues=1`), `GET /api/notifications/compteur/` (`?depuis=<id>`),
`POST /api/notifications/{id}/lue/`, `POST /api/notifications/tout-lire/`, `POST /api/notifications/effacer-lues/`.

Alertes de gestion, en plus de celles du parapheur, des congés, des tâches, de l'agenda, des réunions et de la messagerie :

| Alerte | Destinataires | Quand |
|---|---|---|
| Stock sous le seuil d'alerte | gestionnaires de la logistique | dès qu'une sortie fait passer sous le seuil, puis chaque jour |
| Demande de matériel reçue, puis livrée ou refusée | logistique, puis le demandeur | aussitôt |
| Assurance d'un véhicule expirée ou à renouveler (30 jours) | gestionnaires du parc | chaque jour |
| Vidange à prévoir (500 km avant l'échéance) | gestionnaires du parc | chaque jour |
| Contrat à échéance, départ à la retraite | DRH | chaque jour |

La tournée quotidienne est lancée par le conteneur `planificateur` ; on peut la lancer à la main avec
`python manage.py alertes`.

### Notifications par e-mail

Renseigner le serveur d'envoi dans `.env` (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
`EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL`, `URL_APPLICATION`), puis `docker compose up -d`. Le super administrateur
vérifie l'envoi avec le bouton « Tester l'envoi d'e-mails » (menu « Utilisateurs & droits »).

| Événement | Destinataire |
|---|---|
| Document ou demande de congé à viser ou signer | le signataire dont c'est le tour |
| Circuit terminé (document signé, congé approuvé) | l'initiateur, l'auteur, l'agent concerné |
| Rejet (avec le motif) | l'initiateur, l'auteur, l'agent concerné |
| Tâche confiée | la personne assignée |
| Invitation dans l'agenda, réunion en visioconférence (avec le lien) | les invités |
| Message direct | le destinataire (un e-mail au plus toutes les 30 minutes par correspondant) |
| Ouverture de compte | le nouvel utilisateur |

Les e-mails passent par une file d'attente (table « e-mails » dans `/admin/`) : ils partent aussitôt, et ceux qui
échouent (coupure réseau, serveur indisponible) sont renvoyés chaque minute par le conteneur `planificateur`, jusqu'à
5 tentatives. Chaque utilisateur peut couper les e-mails dans son profil. Sans `EMAIL_HOST`, les e-mails sont
seulement écrits dans le journal du serveur.

### GED MSP (Alfresco)

Chaque document dont le circuit se termine (toutes les étapes signées) est déposé automatiquement dans Alfresco,
en PDF signé (visas, signatures, QR code et attestation) : courriers, arrêtés, dossiers soumis au Ministère,
décisions de congé, attestations RH. Classement :

```
Site « erp-msp » (privé, créé s'il n'existe pas) › Bibliothèque › <Service> › <Année> › <Référence> - <Titre>.pdf
```

Le titre Alfresco reprend la référence et l'intitulé ; la description cite le code de vérification, les visas et
signatures datés et l'adresse de vérification ; les étiquettes `erp-msp` et `signé` facilitent la recherche.
Le dépôt part aussitôt après la dernière signature. Si Alfresco ne répond pas, le planificateur réessaie avec un
délai croissant (5 min, 10 min… jusqu'à 6 h), 12 fois au plus ; le document reste disponible dans l'ERP.

Configuration dans `.env` :

```
ALFRESCO_URL=https://ged-msp.com                 # sans / final
ALFRESCO_UTILISATEUR=svc-erp                     # compte de service Alfresco (créé par l'administrateur Alfresco)
ALFRESCO_MOT_DE_PASSE=...
ALFRESCO_WORKSPACE_URL=https://ged-msp.com/      # page affichée dans le module « GED MSP »
ALFRESCO_SITE=erp-msp                            # site de classement
ALFRESCO_DOSSIER=                                # dossier facultatif entre le site et les services
```

Côté Alfresco :

1. Créer un **compte de service** (par exemple `svc-erp`) avec un mot de passe long. S'il crée le site, il en est
   gestionnaire ; ajouter ensuite au site, en lecture, les agents qui doivent consulter les documents signés.
2. Le serveur de l'ERP doit pouvoir joindre `ALFRESCO_URL` en HTTPS (sortie Internet ou réseau du Ministère).
3. **Affichage dans l'ERP** : le module « GED MSP » montre Alfresco Workspace (ged-msp.com) dans un cadre. Vérifié le
   9 décembre 2026 : la page d'accueil de ged-msp.com n'envoie ni `X-Frame-Options` ni `Content-Security-Policy`,
   elle s'affiche donc dans l'ERP sans réglage. Chaque agent s'y connecte avec son propre compte Alfresco.
   Recommandé : limiter cet affichage à l'ERP (aujourd'hui, n'importe quel site peut afficher ged-msp.com dans
   un cadre), dans la configuration nginx de ged-msp.com, bloc `location /` :

```nginx
add_header Content-Security-Policy "frame-ancestors 'self' https://erp.sante.gouv.cf" always;
```

   Ne pas ajouter `X-Frame-Options: SAMEORIGIN` à cette page : l'ERP ne pourrait plus l'afficher. Le bouton
   « Ouvrir dans un nouvel onglet » du module reste disponible en secours.

Vérifications et reprise (aussi possibles depuis l'écran « Technique » du super utilisateur) :

```bash
docker compose exec web python manage.py archiver_alfresco --tester      # connexion, compte de service, version
docker compose exec web python manage.py archiver_alfresco --rattraper   # dépose les documents signés avant la mise en service
docker compose exec web python manage.py archiver_alfresco --relancer    # remet en file les dépôts en échec
```

L'archivage peut être suspendu sans redémarrage dans l'écran « Technique » (paramètre « Archivage automatique
des documents signés dans Alfresco ») : les documents signés attendent alors dans la file.

### HTTPS

1. Obtenir un certificat, par exemple avec certbot. Copier `fullchain.pem` et `privkey.pem` dans `nginx/certs/`.
2. Remplacer `nginx/default.conf` par `nginx/https.conf.exemple`, en adaptant le nom de domaine.
3. Dans `.env`, mettre `SECURE_SSL_REDIRECT=True` et des adresses en `https://`.
4. Lancer `docker compose up -d`.

### Sauvegardes

```bash
./scripts/sauvegarde.sh                     # base (pg_dump) + fichiers déposés, conservation 30 jours
./scripts/restauration.sh sauvegardes/base_2026-11-24_0200.dump sauvegardes/fichiers_2026-11-24_0200.tar.gz
```

À planifier chaque nuit (crontab du serveur) :

```
0 2 * * * cd /opt/erp-msp && ./scripts/sauvegarde.sh >> /var/log/erp-msp-sauvegarde.log 2>&1
```

Copier aussi régulièrement le dossier `sauvegardes/` hors du serveur (disque externe, autre site).

Le super utilisateur peut aussi, depuis l'écran « Technique », télécharger un export des données de la base au format
JSON (`GET /api/technique/sauvegarde/`). Il ne contient pas les fichiers déposés : il complète le script, sans le remplacer.

### Mise à jour de l'application

```bash
cd /opt/erp-msp
./scripts/sauvegarde.sh
# remplacer le code par la nouvelle version, puis :
docker compose up -d --build
```

---

## 2. Application web (front-end)

L'application web est le fichier unique `frontend/index.html`, déjà branché sur l'API. Nginx la sert à l'adresse `/`.

- **Connexion** : identifiant et mot de passe du compte, avec des jetons JWT renouvelés automatiquement. La déconnexion révoque le jeton.
- **Données** : toutes lues et écrites via l'API. Chaque utilisateur ne reçoit que ce que ses droits autorisent,
  car le filtrage est fait par le serveur.
- **Fichiers et PDF** : les documents, les pièces jointes et les PDF signés avec QR code sont générés et servis par le serveur.
- **Page publique** `/verifier/CODE` : un destinataire externe scanne le QR code du PDF avec son téléphone et arrive directement
  sur le résultat, sans compte. Il peut aussi contrôler l'intégrité du fichier reçu et télécharger l'attestation.
  **`VERIFICATION_BASE_URL` doit donc valoir `https://votre-domaine/verifier/`.**
- **Fonctionnement hors ligne** : les bibliothèques de QR code sont intégrées au fichier. Il n'y a aucune dépendance externe,
  hormis les polices Google, facultatives.

Sans Nginx (petit serveur, ou tests), Django peut servir lui-même l'application : `SERVIR_FRONTEND=True` dans `.env`.

## 3. Organisation du code

| Application | Contenu |
|---|---|
| `apps/core` | Services, moteur de droits (`droits.py`), journal d'audit, numérotation des références, téléchargements protégés |
| `apps/comptes` | Utilisateurs (rôle, service, fonction), profil, signature enregistrée, code de signature, administration des comptes |
| `apps/gec` | GEC : répertoires, documents, pièces jointes, empreinte SHA-256 |
| `apps/parapheur` | Circuits, visas, signatures, rejets, code et QR de vérification, PDF signé, dossiers soumis, vérification publique |
| `apps/rh` | Fichier du personnel, congés avec circuit, mise à jour quotidienne de la situation des agents |
| `apps/logistique` | Articles, mouvements de stock (jamais de stock négatif), demandes de matériel |
| `apps/parc` | Véhicules et motos, ordres de mission, bons de carburant (débitent le stock) |
| `apps/collaboration` | Tâches, agenda, réunions Jitsi, messagerie (canaux par service, messages directs, non-lus) |
| `apps/alfresco` | Dépôt des PDF signés dans Alfresco (API REST v1) : file d'attente, relances, rattrapage |

## 4. Droits

Chaque compte a un **rôle** et un **service**. Pour chaque module, le rôle donne :

- un **niveau** : 0 aucun accès, 1 lecture, 2 écriture, 3 validation ;
- une **portée** : ses propres données, son service, ou tous les services.

La matrice complète est dans `apps/core/droits.py`, et dans l'API `GET /api/admin/utilisateurs/matrice/`.
La DRH (rôle « Directeur ») a la validation sur les RH de tout le ministère, et la Direction de la Logistique la gestion des stocks et du parc.
Deux rôles administrent l'ERP :

- le **super administrateur** (Ministère) crée les comptes et gère les droits, sans accès aux données métier des autres
  services. Le dernier super administrateur actif ne peut pas être désactivé ;
- le **super utilisateur** (équipe technique) crée les comptes, gère les droits, règle les **paramètres techniques**
  (écran « Technique ») et **lit** toutes les données métier pour le support, sans rien valider ni signer. Seul un super
  utilisateur crée, modifie ou nomme un autre super utilisateur : le super administrateur ne peut pas s'en donner les droits.

**Paramètres techniques** (`GET /api/technique/`, `PATCH /api/technique/parametres/`) : notifications dans
l'application et par e-mail, âge de la retraite, jours de congé annuel, délai d'alerte des contrats. Une valeur réglée
dans l'application remplace celle du fichier `.env` ; `null` rétablit celle du fichier. L'écran montre aussi l'état du
système (base, fichiers, comptes, file des e-mails) et permet de tester l'envoi d'e-mails, de relancer les e-mails en
échec, de lancer les alertes quotidiennes et d'exporter une sauvegarde. Chaque action est inscrite au journal d'audit.

**Circuit choisi au dépôt.** Au dépôt au parapheur (ou à l'envoi d'un document de la GEC en circuit), l'utilisateur
compose le circuit : `[{"utilisateur": 12, "action": "visa"}, {"utilisateur": 3, "action": "signature"}]`. Toute personne
active peut viser (sauf super administrateur et super utilisateur) ; seuls les directeurs et la direction générale signent ;
une personne n'apparaît qu'une fois ; huit étapes au plus ; le circuit se termine par une signature. Les dossiers de
« Mes dossiers » et les congés gardent leur circuit automatique.

**Statistiques d'utilisation** (tableau de bord) : visas, signatures, rejets, dépôts, dossiers, documents en attente,
délai moyen et connexions de chaque compte sur une période. Droit « statistiques » : direction générale, super
administrateur et super utilisateur (tous les services), directeurs (leur service).

**Droits personnalisés.** Le super administrateur et le super utilisateur peuvent modifier les droits d'un compte module par module
(menu « Utilisateurs & droits » → « Modifier les droits », ou `PUT /api/admin/utilisateurs/{id}/droits/`). Le droit
modifié remplace celui du rôle pour ce compte uniquement ; « Rétablir » revient au droit du rôle. L'accès aux comptes
et aux droits, et aux paramètres techniques, n'est jamais personnalisable : il suit le rôle. Chaque changement est
inscrit au journal d'audit.

Viser ou signer exige d'être **la personne de l'étape en cours** et de saisir **son code de signature**.
Chaque action sensible est inscrite au **journal d'audit** : connexion, échec de connexion, téléchargement,
signature, rejet, changement de droits, vérification publique.

### Ressources humaines

- **Dossier individuel** (`GET /api/rh/agents/{id}/dossier/`) : état civil, situation administrative (corps, grade,
  catégorie, échelon), contacts, contrats, carrière, formations, pièces du dossier et congés.
- **Contrats** (`/api/rh/contrats/`) : fonctionnaire titulaire, CDI, CDD, stage, vacation, volontariat ; un seul contrat
  en cours à la fois ; `renouveler/` et `resilier/` gardent l'historique. Le salaire n'est visible que de la DRH et de
  l'agent lui-même.
- **Carrière** (`/api/rh/mouvements/`) : affectation, nomination, avancement, détachement, départ… Chaque mouvement met
  à jour la fiche ; un départ (retraite, démission, fin de contrat, révocation, décès) sort l'agent des effectifs, clôt
  son contrat et désactive son compte.
- **Formations** et **pièces du dossier**, avec fichiers protégés.
- **Solde de congé annuel** : `RH_JOURS_CONGE_ANNUEL` jours par an (30 par défaut, au prorata l'année d'entrée) ;
  une demande qui dépasse le solde est refusée.
- **Attestation de travail** (`POST /api/rh/agents/{id}/attestation/`) : générée par l'ERP, signée par le DRH dans le
  parapheur, téléchargée avec la signature et le QR code de vérification.
- **Tableau de bord RH** (`GET /api/rh/agents/tableau-de-bord/`) : effectifs, contrats, pyramide des âges, contrats à
  échéance, départs à la retraite (âge `RH_AGE_RETRAITE`, 60 ans par défaut).
- **Alertes** : chaque jour, la DRH reçoit un e-mail pour les contrats qui arrivent à échéance
  (`RH_ALERTE_CONTRAT_JOURS`, 60 jours par défaut) et les départs à la retraite dans les six mois.

Seule la DRH (portée « tous les services ») modifie le dossier du personnel ; chaque agent consulte le sien.

## 5. Principaux points d'accès de l'API

Toutes les adresses commencent par `/api/`. Documentation complète et essais : `/api/docs/`.

| Méthode et adresse | Rôle |
|---|---|
| `POST auth/connexion/` · `auth/rafraichir/` · `auth/deconnexion/` | Jetons JWT (la connexion renvoie aussi le profil et ses droits) |
| `GET moi/` · `POST moi/signature/` · `POST moi/code-signature/` · `POST moi/mot-de-passe/` | Profil, signature enregistrée, code de signature |
| `GET,POST,PATCH,DELETE admin/utilisateurs/` (`?supprimes=1`) · `GET audit/` | Administration des comptes (suppression : effacé sans historique, sinon retiré et désactivé ; rétabli par `is_active: true`), journal d'audit |
| `GET statistiques/utilisateurs/?du=&au=&service=` (`&export=csv`) | Statistiques d'utilisation par compte (droit « statistiques ») |
| `GET technique/` · `PATCH technique/parametres/` · `POST technique/tester-email/` · `POST technique/relancer-emails/` · `POST technique/alertes/` · `GET technique/sauvegarde/` | Écran technique du super utilisateur |
| `POST technique/alfresco-tester/` · `POST technique/alfresco-relancer/` · `POST technique/alfresco-rattraper/` | Connexion à Alfresco, relance et rattrapage des dépôts |
| `GET,POST gec/documents/` · `GET gec/documents/{id}/telecharger/` · `POST gec/documents/{id}/pieces-jointes/` · `POST gec/documents/{id}/circuit/` (`etapes` : visas et signatures dans l'ordre) | GEC |
| `GET gec/pieces-jointes/{id}/telecharger/` | Pièce jointe |
| `GET,POST dossiers/` | Mes dossiers : soumission pour signature du Ministre, validation du SG ou signature du Dircab |
| `POST parapheur/circuits/deposer/` · `GET parapheur/circuits/a-traiter/` · `POST parapheur/circuits/{id}/valider/` · `POST .../rejeter/` · `GET .../pdf/` | Parapheur (dépôt avec circuit choisi : champ `etapes` en JSON) |
| `GET public/verification/{code}/` · `POST` (fichier) · `GET .../attestation/` | Vérification publique sans connexion : authenticité, intégrité, attestation |
| `GET,POST rh/agents/` · `GET,POST rh/conges/` (`?a_valider=1`) | RH et congés |
| `logistique/articles/` (`POST .../{id}/mouvement/`) · `logistique/demandes/` (`.../livrer/`, `.../refuser/`) · `logistique/mouvements/` | Logistique |
| `parc/vehicules/` · `parc/missions/` (`.../affecter/`, `.../cloturer/`) · `parc/bons-carburant/` | Parc |
| `taches/` · `agenda/evenements/?du=&au=` · `reunions/` · `messagerie/canaux/` · `messagerie/directs/` | Collaboration |

**QR code** : il encode `VERIFICATION_BASE_URL` suivi du code (par exemple `https://erp.example.org/verifier/MSP-K7QD-2MXA`).
La page front-end `/verifier/...` appelle `GET /api/public/verification/{code}/`.

## 6. Tests

Les tests couvrent les droits par service, le circuit complet d'un dossier jusqu'à la signature du Ministre,
le PDF signé, la vérification publique, le rejet, le circuit des congés, les stocks, le carburant, la messagerie et les réunions,
le super utilisateur et l'archivage dans Alfresco (contre un faux serveur Alfresco : dépôt, accents, relances, rattrapage).

```bash
docker compose exec web python manage.py test apps.tests
```

## 7. Limites et étapes suivantes

- **Valeur juridique des signatures** : le code de signature et l'empreinte SHA-256 assurent la traçabilité,
  mais il ne s'agit pas d'une signature électronique qualifiée. Pour une valeur juridique pleine, il faudra
  ajouter une signature PAdES avec certificat (autorité de certification nationale ou prestataire agréé).
- **Annuaire** : la connexion à un annuaire LDAP ou Active Directory du Ministère peut être ajoutée (django-auth-ldap).
- **Jitsi** : installer un serveur Jitsi Meet du Ministère, puis renseigner `JITSI_BASE_URL`.
- **Messagerie en temps réel** : la messagerie fonctionne par rafraîchissement. Le temps réel (WebSocket) pourra
  être ajouté avec Django Channels.
