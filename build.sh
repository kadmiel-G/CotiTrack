#!/usr/bin/env bash
# Construction du site Django sur Render (appelé par render.yaml).
set -o errexit

pip install --upgrade pip
pip install -r requirements.txt

python manage.py collectstatic --noinput
python manage.py migrate --noinput

# Crée le compte administrateur au premier déploiement si les variables sont
# renseignées ; les déploiements suivants ne le modifient pas.
if [[ -n "${DJANGO_SUPERUSER_USERNAME:-}" && -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]]; then
  python manage.py ensure_superuser
fi
