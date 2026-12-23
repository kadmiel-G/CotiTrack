# Abonnements et paiements CotiTrack

CotiTrack vend des **formules d'abonnement**. Ces paiements rémunèrent le
service et sont totalement séparés des cotisations : CotiTrack ne détient
jamais l'argent des tontines.

## Formules (réglables dans l'administration)

| Formule | Prix indicatif | Membres par tontine | Tontines en cours |
|---|---|---|---|
| Gratuit | 0 FCFA | 15 | 3 |
| Standard | 1 500 FCFA / mois | 30 | 5 |
| Premium | 3 000 FCFA / mois | 100 | 20 |
| Professionnel | 7 500 FCFA / mois | 300 | illimité |

Prix, limites, textes, visibilité et période de grâce se changent dans
`/admin/` → *Abonnements et paiements*, sans toucher au code. Chaque
modification est écrite dans le **journal d'administration**. Ces tarifs
sont des propositions à valider commercialement.

Ce qui est vendu correspond à ce qui existe : les limites (membres,
tontines en cours) sont appliquées côté serveur. Les fonctions encore à
construire (rapports, exports PDF/Excel, notifications, vérificateurs,
double validation, multi-collecteurs…) sont affichées « Bientôt » et ne
sont pas présentées comme incluses. Le journal d'audit des tontines reste
gratuit pour tous : c'est la promesse de transparence.

## Architecture

```
Navigateur ── Django (site) ──────────────── PostgreSQL ─── API NestJS ── FedaPay
               • formules, Mon abonnement        (tables        • PaymentModule : checkout,
               • calcule le montant, signe        billing_*)       retour, relecture du statut
                 un jeton de paiement (10 min)                   • WebhookModule : webhook signé
               • applique un paiement confirmé                   • Pricing / Subscription /
                 à l'abonnement (une seule fois)                   Billing : lecture JSON
               • limites, grâce, expiration
               • espace admin + journal
```

- **Django possède le schéma** (migrations `billing/`). Prisma le relit
  (`npm run prisma:pull`), il ne migre jamais.
- **Seule l'API marque un paiement « réussi »**, et seulement après avoir
  relu la transaction auprès de l'API FedaPay avec la clé secrète. Le
  navigateur (paramètres de retour) et le contenu d'un webhook ne sont
  jamais crus.
- **Django applique** un paiement réussi à l'abonnement au prochain accès
  (page, création de tontine, ajout de membre…). Garde d'idempotence :
  `applied_at` posé une seule fois, sous verrou de ligne.

### Parcours d'un paiement

1. « Choisir cette formule » : Django calcule le montant (avec la remise
   au prorata pour une formule supérieure) et signe un jeton HS256 de
   10 minutes (`JWT_SECRET` partagé, `purpose: checkout`, compte, formule,
   montant, identifiant unique).
2. Le formulaire est envoyé à `POST /api/billing/checkout`. L'API vérifie
   le jeton, refuse un montant supérieur au prix de la formule, crée un
   paiement **en attente** avec une référence unique `CT-AAMMJJ-XXXXXXXXXX`
   et une clé d'idempotence (le même clic ne crée jamais deux paiements),
   puis redirige vers la page de paiement FedaPay.
3. Retour (`GET /api/billing/return`) et webhook (`POST /api/webhooks/fedapay`) :
   l'API relit la transaction chez FedaPay. `approved` (ou `transferred`)
   avec le **même montant et la même devise** → réussi ; `declined` →
   échoué ; `canceled` → annulé ; sinon reste en attente. Un paiement ne
   quitte l'état « en attente » qu'une fois.
4. Django active la formule, émet un justificatif `FAC-AAAA-NNNNNN` et
   l'inscrit dans l'historique.

### Statuts

Active, En attente de paiement, Expirée, Renouvellement annulé (« arrêter
à l'échéance »), Paiement échoué, Suspendue. Après l'échéance, une
**période de grâce** (7 jours par défaut, réglable) garde la formule
active ; ensuite le compte repasse en Gratuit. **Aucune donnée n'est
supprimée** : on ne peut simplement plus dépasser les limites.

Pas de prélèvement automatique (le Mobile Money ne le permet pas) : le
client renouvelle lui-même. Une formule supérieure s'applique tout de
suite ; une formule inférieure est programmée pour l'échéance.

### Sécurité

- Droits calculés côté serveur uniquement (`billing.services.effective_plan`).
- Webhook : signature `t=<horodatage>,s=<hmac>` vérifiée sur le corps brut
  (HMAC-SHA256, comparaison en temps constant, 5 minutes de tolérance),
  comme le SDK officiel FedaPay. Sans `FEDAPAY_WEBHOOK_SECRET`, le webhook
  répond 503.
- Un jeton de paiement ne donne jamais accès à l'API (et inversement).
- Paiements, justificatifs et historiques en lecture seule dans l'admin :
  personne ne peut marquer un paiement payé à la main.
- Suspension par un administrateur avec motif obligatoire, inscrite dans
  l'historique et le journal d'administration.
- Clés uniquement en variables d'environnement, jamais en base ni dans Git.

## Pages et routes

| Où | Quoi |
|---|---|
| `/abonnement/formules/` | Comparaison des formules (publique) |
| `/abonnement/` | Mon abonnement : statut, échéance, utilisation, paiements, historique |
| `/abonnement/choisir/<formule>/` | Récapitulatif et paiement, ou changement programmé |
| `/abonnement/justificatifs/<n°>/` | Justificatif imprimable / PDF (propriétaire ou équipe) |
| `/abonnement/administration/` | Espace équipe : revenus, conversion, échecs, suspension |
| `GET /api/billing/plans` | Formules publiques (JSON) |
| `GET /api/billing/subscription` | Abonnement du compte connecté (JWT) |
| `GET /api/billing/payments`, `/invoices` | Historique du compte connecté (JWT) |
| `POST /api/billing/checkout` | Démarrage du paiement (jeton Django) |
| `GET /api/billing/return` | Retour depuis FedaPay |
| `POST /api/webhooks/fedapay` | Webhook FedaPay signé |

## Variables d'environnement

| Variable | Service | Rôle |
|---|---|---|
| `JWT_SECRET` | site + API | Même valeur des deux côtés (sur Render : reprise automatiquement de l'API) |
| `PAYMENTS_API_URL` | site | Adresse de l'API, ex. `https://cotitrack-api.onrender.com` |
| `API_PUBLIC_URL` | API | Adresse publique de l'API (retour après paiement) |
| `SITE_URL` | API | Adresse publique du site |
| `FEDAPAY_ENVIRONMENT` | API | `sandbox` (tests) ou `live` |
| `FEDAPAY_SECRET_KEY` | API | Clé secrète FedaPay (`sk_sandbox_…` / `sk_live_…`) |
| `FEDAPAY_WEBHOOK_SECRET` | API | Secret du webhook (`wh_…`) |
| `FEDAPAY_SIGNATURE_HEADER` | API | Nom de l'en-tête de signature, `x-fedapay-signature` par défaut |

Le paiement s'ouvre seulement quand : la clé et les adresses sont
présentes sur l'API, **et** le prestataire FedaPay est coché « activé »
dans l'admin, **et** son environnement (sandbox/live) correspond à
`FEDAPAY_ENVIRONMENT`. Sinon, les pages affichent « Paiement bientôt
disponible » et rien n'est facturé.

## Ce qui manque pour encaisser (à fournir par toi)

1. **Compte marchand FedaPay** (https://fedapay.com) et validation de
   ton dossier (KYC) pour le mode live.
2. **Clé secrète sandbox**, puis **clé secrète live** : à saisir dans
   Render → `cotitrack-api` → *Environment*.
3. **Webhook** à créer dans le tableau de bord FedaPay vers
   `https://cotitrack-api.onrender.com/api/webhooks/fedapay`, puis copier
   son secret dans `FEDAPAY_WEBHOOK_SECRET`.
4. **À confirmer avec FedaPay** : le nom exact de l'en-tête de signature
   des webhooks (le SDK officiel ne le précise pas ; il se règle par
   `FEDAPAY_SIGNATURE_HEADER`), et la prise en charge de **Celtiis Cash**
   (MTN Mobile Money, Moov Money et les cartes Visa/Mastercard sont
   proposés par FedaPay au Bénin). La liste affichée aux clients se règle
   dans l'admin (*Prestataires de paiement → moyens affichés*).
5. **Validation commerciale** des prix.

### Mise en service

1. Saisir les clés sandbox sur Render, laisser `FEDAPAY_ENVIRONMENT=sandbox`.
2. Admin → *Prestataires de paiement* → FedaPay → cocher « activé »
   (environnement : Test).
3. Faire un paiement de test avec les numéros de test FedaPay, vérifier :
   formule active, justificatif émis, ligne dans l'espace équipe.
4. Pour passer en réel : clés live, `FEDAPAY_ENVIRONMENT=live`, et
   environnement « Production » dans l'admin.

## Préparé, pas activé

Les champs « réduction annuelle » et « jours d'essai » existent sur les
formules mais ne sont utilisés nulle part. Codes promo, tarifs par pays et
autres devises demanderont une évolution (la devise est déjà stockée sur
chaque formule et chaque paiement). Rien de cela n'est proposé aux clients.

## Tests

- Django (`python manage.py test billing`) : limites, devis et prorata,
  activation unique avec justificatif, grâce et expiration sans perte de
  données, arrêt à l'échéance, suspension journalisée, jeton signé, droits
  d'accès aux pages et aux justificatifs, journal des modifications admin.
- API (`npm test` dans `backend/`) : signature des webhooks (valide,
  modifiée, rejouée, absente), client FedaPay (sandbox/live, erreurs),
  jeton de paiement, création idempotente, montant incohérent refusé,
  webhook non signé refusé.
