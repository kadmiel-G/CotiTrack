# API CotiTrack (NestJS)

API REST sous JWT, destinée à une future application mobile. Elle partage la base
PostgreSQL de l'application Django et lit le fichier `.env` à la racine du dépôt.

## Le schéma appartient à Django

Les tables sont créées et modifiées **uniquement par les migrations Django**.
N'exécute jamais `prisma migrate` sur cette base. Après une nouvelle migration Django :

```bash
cd ..  && python manage.py migrate
cd backend && npm run prisma:pull && npm run prisma:generate
```

## Démarrage

```bash
npm install
npm run prisma:generate
npm run start:dev          # http://localhost:3000/api
```

Variables requises (dans `../.env`) : `DB_NAME`, `DB_USER`, `DB_PASSWORD`,
`DB_HOST`, `DB_PORT`, `JWT_SECRET` (32 caractères minimum). Optionnelles :
`PORT` (3000), `CORS_ORIGINS`, `DJANGO_TIME_ZONE` (Africa/Lagos).

## Endpoints

Toutes les routes sont préfixées par `/api`. Sauf `/health` et `/auth/login`,
elles exigent l'en-tête `Authorization: Bearer <access_token>`.

| Méthode | Route | Description |
|---|---|---|
| GET | `/health` | Contrôle de santé |
| POST | `/auth/login` | `{ username, password }` → `{ access_token, expires_in: 900, user }` |
| GET | `/me` | Utilisateur connecté |
| GET | `/tontines` | Mes tontines (toutes pour `ADMIN` et `AUDITOR`) |
| GET | `/tontines/:id` | Détail, membres, tour en cours, mes droits |
| GET | `/tontines/:id/rounds` | Tous les tours |
| GET | `/rounds/:id` | Situation d'un tour : montant collecté, attendu, état de chaque membre |
| POST | `/rounds/:id/contributions` | Déclarer ou enregistrer une cotisation |
| POST | `/contributions/:id/confirm` | Confirmer (collecteur) |
| POST | `/contributions/:id/reject` | `{ reason }` : rejeter avec un motif (collecteur) |

Corps de `POST /rounds/:id/contributions` (tous les champs sont facultatifs) :

```json
{
  "participationId": 12,
  "amount": "25000",
  "method": "MOBILE_MONEY",
  "paidOn": "2026-12-19",
  "reference": "MTN-88213"
}
```

- `participationId` : le membre concerné ; soi-même par défaut. Seul un collecteur
  peut l'indiquer pour quelqu'un d'autre.
- `amount` : le reste dû par défaut. Un membre peut payer en plusieurs versements,
  sans dépasser le montant dû ; un seul versement en attente à la fois.
- `method` : `ESPECES` (défaut), `MOBILE_MONEY`, `VIREMENT` ou `AUTRE`.
- `paidOn` : aujourd'hui par défaut ; jamais dans le futur.

`GET /rounds/:id` donne pour chaque membre `state` (`NON_PAYE`, `PARTIEL`,
`EN_ATTENTE` ou `CONFIRMEE`), `paid`, `remaining` et la liste `contributions`
(`contribution` est la plus récente). `CONFIRMEE` signifie que tout est payé.

Codes d'erreur : `400` donnée invalide ou règle métier non respectée, `401` jeton
absent ou expiré, `403` droit insuffisant, `404` introuvable (ou non visible),
`409` doublon ou cotisation déjà traitée.

Les montants sont renvoyés en chaînes décimales (`"25000.00"`) pour ne perdre
aucune précision. Chaque écriture est inscrite au journal d'audit, comme sur le web.

## Tests

```bash
npm test            # unitaires
npm run test:e2e    # bout en bout, base PostgreSQL requise
npm run lint
```
