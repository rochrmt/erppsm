#!/bin/sh
# Sauvegarde de la base PostgreSQL et des fichiers déposés.
# À planifier sur le serveur, par exemple chaque nuit à 2 h :
#   0 2 * * * cd /opt/erp-msp && ./scripts/sauvegarde.sh >> /var/log/erp-msp-sauvegarde.log 2>&1
set -e
DEST=${DEST:-./sauvegardes}
GARDER_JOURS=${GARDER_JOURS:-30}
DATE=$(date +%Y-%m-%d_%H%M)
mkdir -p "$DEST"
. ./.env
docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > "$DEST/base_$DATE.dump"
docker compose run --rm -T --no-deps -v "$(pwd)/$DEST:/sauvegardes" --entrypoint sh web \
  -c "tar czf /sauvegardes/fichiers_$DATE.tar.gz -C /app media"
find "$DEST" -type f -mtime +"$GARDER_JOURS" -delete
echo "Sauvegarde terminée : $DEST/base_$DATE.dump et fichiers_$DATE.tar.gz"
