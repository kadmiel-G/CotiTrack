# CotiTrack

**Ta tontine, ton argent, une transparence totale.**

CotiTrack suit les tontines : membres, ordre de passage, tours, cotisations
confirmées par un collecteur et journal d'audit. CotiTrack **ne détient ni ne
déplace jamais d'argent** : c'est un outil de suivi et de confiance.

## Architecture

| Partie | Rôle | Dossier |
|---|---|---|
| **Django 5.2** | Application web (mobile d'abord), administration, **propriétaire du schéma de base de données** (migrations) | racine |
| **API NestJS** | API REST sous JWT pour une future application mobile | `backend/` |
| **PostgreSQL** | Base partagée par les deux | — |

Les deux applications lisent le même fichier `.env` à la racine. Le schéma est
géré **uniquement par les migrations Django** ; Prisma (côté NestJS) ne fait que
lire et écrire (voir `backend/README.md`).

La logique métier côté Django est centralisée dans `tontines/services.py`. Les
règles d'accès sont dupliquées à l'identique dans `backend/src/tontines/access.ts` :
toute modification d'un côté doit être reportée de l'autre.

## Fonctionnement

1. **Créer une tontine** : montant, devise (XOF par défaut), fréquence
   (quotidienne, hebdomadaire, mensuelle ou tous les N jours), date du premier tour.
   L'organisateur en est automatiquement membre et collecteur.
2. **Inviter** : chaque tontine a un code d'invitation (ex. `K7M2QX9P`). Les membres
   le saisissent depuis leur compte, ou l'organisateur les ajoute par nom d'utilisateur.
3. **Ordre de passage** : réglable avec les flèches ou tiré au sort.
4. **Lancer** (au moins 2 membres) : l'ordre, le montant et la fréquence sont figés,
   et un tour est généré par membre, avec son échéance et son bénéficiaire.
5. **Cotiser** : un membre **déclare** son paiement (en attente) ; un collecteur le
   **confirme** ou le **rejette avec un motif**. Une cotisation saisie par un collecteur
   pour un autre membre est confirmée directement. Un collecteur ne confirme jamais
   sa propre cotisation (sauf l'organisateur).
6. **Clôturer le tour** quand la cagnotte est remise : le montant remis et les impayés
   sont inscrits au journal. Le dernier tour clôturé termine la tontine.

Chaque action est inscrite au **journal d'audit**, en lecture seule pour tout le
monde, administrateurs compris.

### Rôles

| Rôle | Où | Droits |
|---|---|---|
| Organisateur | tontine | Tout : paramètres, membres, ordre, lancement, suspension, cotisations |
| Collecteur | tontine | Saisir, confirmer et rejeter les cotisations ; clôturer les tours |
| Membre | tontine | Voir la tontine, déclarer sa propre cotisation |
| `ADMIN` | plateforme | Gère toutes les tontines |
| `AUDITOR` | plateforme | Voit toutes les tontines, en lecture seule |

## Abonnements

Quatre formules (Gratuit, Standard, Premium, Professionnel) limitent la
taille des tontines et leur nombre. Paiement par FedaPay (Mobile Money,
cartes), fermé tant que les clés ne sont pas configurées. Tout est décrit
dans [PAIEMENTS.md](PAIEMENTS.md).

## Installation locale

Prérequis : Python 3.12+, Node.js 22+, PostgreSQL 14+.

```bash
# 1. Base de données
createuser -P cotitrack            # choisis un mot de passe
createdb -O cotitrack cotitrack

# 2. Configuration
cp .env.example .env              # puis renseigne DB_PASSWORD et JWT_SECRET

# 3. Django
python -m venv venv
source venv/bin/activate          # Windows : venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver        # http://127.0.0.1:8000

# 4. API NestJS (autre terminal)
cd backend
npm install
npm run prisma:generate
npm run start:dev                 # http://localhost:3000/api
```

## Tests

```bash
python manage.py test             # 34 tests Django (règles métier, droits, parcours web)
cd backend && npm test            # tests unitaires de l'API
cd backend && npm run test:e2e    # tests de bout en bout (base PostgreSQL requise)
```

## Mise en production

**Déploiement en quelques clics sur Render** : suis [DEPLOIEMENT.md](DEPLOIEMENT.md) (fichier `render.yaml` inclus).
Pour un autre hébergeur, voici les étapes générales :

1. **Variables d'environnement** (chez l'hébergeur, jamais dans le dépôt) :
   - `DJANGO_DEBUG=false`
   - `DJANGO_SECRET_KEY` : génère-la avec
     `python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"`
   - `DJANGO_ALLOWED_HOSTS=cotitrack.example.com`
   - `DJANGO_CSRF_TRUSTED_ORIGINS=https://cotitrack.example.com`
   - `DATABASE_URL` (ou les variables `DB_*`) : base PostgreSQL de production
   - `JWT_SECRET` : 32 caractères aléatoires au minimum, par exemple `openssl rand -base64 48`
   - `CORS_ORIGINS` : origines autorisées à appeler l'API
2. **Django** (ex. Render, Railway, VPS) :
   ```bash
   pip install -r requirements.txt
   python manage.py migrate
   python manage.py collectstatic --noinput
   gunicorn config.wsgi --bind 0.0.0.0:$PORT
   ```
   `python manage.py check --deploy` doit passer sans avertissement bloquant.
   Les fichiers statiques sont servis par WhiteNoise : aucun serveur supplémentaire n'est nécessaire.
3. **API** :
   ```bash
   cd backend && npm ci && npm run prisma:generate && npm run build
   node dist/src/main.js
   ```
   Lance toujours `python manage.py migrate` **avant** de démarrer une nouvelle version de l'API.

## Limites connues et pistes

- Pas encore d'envoi de rappels (e-mail, SMS, WhatsApp) avant les échéances.
- Pas de réinitialisation du mot de passe par e-mail (il faut configurer un serveur d'envoi).
- L'API couvre la consultation et les cotisations ; la création et le lancement des
  tontines se font sur le web.
- Pas de limitation du nombre de tentatives de connexion sur l'API.
