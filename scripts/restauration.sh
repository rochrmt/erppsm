#!/bin/sh
# Restauration : ./scripts/restauration.sh sauvegardes/base_AAAA-MM-JJ_HHMM.dump [sauvegardes/fichiers_....tar.gz]
set -e
[ -f "$1" ] || { echo "Usage : $0 fichier.dump [fichiers.tar.gz]"; exit 1; }
. ./.env
echo "ATTENTION : la base $POSTGRES_DB va être remplacée. Ctrl+C pour annuler (10 s)."; sleep 10
docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists < "$1"
if [ -n "$2" ]; then
  docker compose run --rm -T --no-deps -v "$(realpath "$(dirname "$2")"):/s" --entrypoint sh web -c "tar xzf /s/$(basename "$2") -C /app"
fi
echo "Restauration terminée."
