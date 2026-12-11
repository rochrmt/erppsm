#!/bin/sh
set -e
# Applique les migrations au démarrage (sans effet si la base est à jour)
if [ "${MIGRER_AU_DEMARRAGE:-1}" = "1" ]; then
  python manage.py migrate --noinput
  python manage.py init_referentiel
fi
exec "$@"
