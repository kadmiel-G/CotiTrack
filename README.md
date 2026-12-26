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
2. **Inviter** : chaque tontine a un code d'invitation (ex. `K7M2QX9P`). L'organisateur
   envoie le lien par WhatsApp : il montre le groupe et le montant avant l'inscription.
   Il peut aussi ajouter un membre inscrit, ou une personne sans smartphone par son
   seul nom (un collecteur saisit alors ses paiements).
3. **Ordre de passage** : réglable avec les flèches ou tiré au sort.
4. **Lancer** (au moins 2 membres) : l'ordre, le montant et la fréquence sont figés,
   et un tour est généré par membre, avec son échéance et son bénéficiaire.
5. **Cotiser** : un membre **déclare** son paiement (en attente) ; un collecteur le
   **confirme** ou le **rejette avec un motif**. Une cotisation saisie par un collecteur
   pour un autre membre est confirmée directement. Personne ne confirme son propre
   paiement, sauf l'organisateur quand il est le seul collecteur. Un tour peut se payer en plusieurs
   versements, sans dépasser le montant dû.
   **Corriger** tant que le tour est ouvert : le membre annule sa déclaration en
   attente ; l'organisateur annule un versement confirmé, avec un motif.
6. **Clôturer le tour** quand la cagnotte est remise : le montant remis et les impayés
   sont inscrits au journal. Les tours se clôturent dans l'ordre, et le bénéficiaire
   confirme avoir reçu la cagnotte. Le dernier tour clôturé termine la tontine.
   Un impayé reste dû après la clôture : le membre le voit sur son accueil et peut
   encore le régler, au profit de la personne qui a reçu la cagnotte.
   **Accueillir quelqu'un** après le lancement : le lien d'invitation reste valable
   jusqu'à la limite de membres de la formule. La personne cotise à partir du prochain
   tour à échoir et reçoit la cagnotte d'un tour ajouté à la fin. Ceux qui ont déjà eu
   leur cagnotte sans elle ne cotisent pas pour la sienne : chacun reçoit ce qu'il donne.
   **Remplacer un membre** après le lancement : la nouvelle personne prend sa place et
   cotise à partir du premier tour non payé. Impossible pour quelqu'un qui a déjà eu
   la cagnotte, ou dont le tour en cours est payé en partie.
7. **Archiver** une tontine terminée, ou un brouillon créé par erreur.

Chaque action est inscrite au **journal d'audit**, en lecture seule pour tout le
monde, administrateurs compris. Dans l'administration Django, les tontines, tours et
cotisations se consultent sans se modifier : les corrections passent par le site.

### Accès au compte

- **Code de secours** : affiché une seule fois (à l'inscription sans e-mail, ou depuis
  le tableau de bord), il permet de choisir un nouveau mot de passe sans e-mail.
- **Essais limités** : 8 par personne et par réseau, 30 par compte et 100 par réseau,
  toutes les 15 minutes, en commun entre le site et l'API.

### Rôles

| Rôle | Où | Droits |
|---|---|---|
| Organisateur | tontine | Tout : paramètres, membres, ordre, lancement, suspension, archivage, cotisations et corrections |
| Collecteur | tontine | Saisir, confirmer et rejeter les cotisations ; clôturer les tours |
| Membre | tontine | Voir la tontine, déclarer (et annuler) sa cotisation, confirmer la réception de sa cagnotte |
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
python manage.py test             # tests Django (règles métier, droits, parcours web)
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
