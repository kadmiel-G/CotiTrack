# CotiTrack — Phase 1 : rapport d'audit

Date : 20/12/2026 · Commit audité : `b53a59e` (branche `main`) · Aucune modification de code.

## 0. Constat d'architecture (à lire en premier)

L'architecture réelle **ne correspond pas** à l'architecture de référence du cahier des charges :

| Référence demandée | Réalité du dépôt |
|---|---|
| Next.js / React / TS / Tailwind / shadcn | **Absent.** L'interface est faite en **Django 5.2** (templates HTML rendus côté serveur, CSS maison de 32 Ko, **zéro JavaScript**) |
| NestJS | Présent (`backend/`) : API REST JWT, **sans client** aujourd'hui (prévue pour une future app mobile) |
| PostgreSQL | Présent, base **partagée** Django + NestJS |
| Prisma | Présent, mais en **lecture seule du schéma** : les migrations sont **gérées par Django** (`prisma db pull`) |
| JWT | Présent (API uniquement, 15 min, sans rafraîchissement ni révocation) |
| Argon2 | **Non utilisé pour le stockage.** Django hache en PBKDF2-SHA256 (défaut). L'API sait vérifier Argon2, mais au format `$argon2id$`, pas au format Django `argon2$argon2id$` |

Les règles d'accès existent **en double** (`tontines/services.py` ↔ `backend/src/tontines/access.ts`), à maintenir à la main.

Conformément à « ne remplace pas arbitrairement les technologies », je recommande de **garder Django comme application web** et d'y ajouter le hors-ligne (PWA légère), plutôt que de réécrire en Next.js. Décision à valider (voir §4).

## 1. Vérifications exécutées

| Vérification | Résultat |
|---|---|
| Tests Django (`python manage.py test`) | ✅ 60/60 |
| Tests unitaires API (`npm test`) | ✅ 56/56 |
| Tests e2e API (`npm run test:e2e`, PostgreSQL local) | ✅ 3/3 |
| Build API (`nest build`) / lint (`oxlint`) | ✅ / ✅ |
| Migrations en attente (`makemigrations --check`) | ✅ aucune |
| `check --deploy` | ⚠️ 1 avertissement (HSTS preload) |
| Production Render : web / `api/health` | ✅ 200 / ✅ `{"status":"ok"}` |

Les tests verts prouvent que **l'existant fonctionne** ; ils ne couvrent évidemment pas les fonctionnalités absentes ci-dessous.

## 2. Audit fonctionnel

Légende : ✅ EXISTANT ET FONCTIONNEL · 🟡 EXISTANT MAIS INCOMPLET · ❌ ABSENT · 🔴 PRÉSENT MAIS DÉFECTUEUX

### 2.1 Authentification et connexion

| Fonctionnalité | État | Fichiers / remarque |
|---|---|---|
| Inscription | ✅ | `accounts/forms.py`, `accounts/views.py` (e-mail unique, validateurs Django) |
| Connexion web | ✅ | `accounts/urls.py` (`LoginView`) |
| Connexion API | ✅ | `backend/src/auth/*` (JWT 15 min, compte désactivé = accès coupé) |
| Déconnexion | 🟡 | Web OK (POST). API : aucune révocation de jeton |
| Récupération du mot de passe | ❌ | Aucune vue, aucun envoi d'e-mail configuré |
| Modification du mot de passe | ❌ | Aucune vue (seulement l'admin Django) |
| Hachage Argon2 | 🔴 | PBKDF2 en base ; non conforme à l'exigence |
| Sessions sécurisées | 🟡 | Cookies `Secure` en prod, mais durée par défaut de 2 semaines, pas d'expiration d'inactivité |
| Gestion des appareils connectés | ❌ | |
| Limitation des tentatives de connexion | ❌ | Ni Django ni API (force brute possible) |
| Invitation par clé (code) | ✅ | `Tontine.invite_code`, `services.join_by_code` (8 caractères, alphabet non ambigu) |
| Invitation par lien | 🟡 | `?code=` prérempli sur `/tontines/rejoindre/`, mais pas de lien partageable mis en avant |
| Invitation par QR code | ❌ | |
| Expiration / rotation du code | ❌ | Code permanent, non régénérable |
| Permissions côté backend | ✅ | Toutes les actions passent par `services.py` / `access.ts` ; 404 au lieu de 403 pour ne pas révéler les tontines |

### 2.2 Mode hors connexion et synchronisation (PRIORITAIRE)

| Fonctionnalité | État |
|---|---|
| Consultation hors ligne, IndexedDB, service worker, manifeste PWA | ❌ |
| Saisie locale, file d'attente, indicateur hors ligne, opérations en attente | ❌ |
| Synchro auto / manuelle / relance des échecs | ❌ |
| Identifiant client unique, API idempotente | ❌ (aucun champ `client_uuid`) |
| Anti-doublon | 🟡 contrainte « une cotisation non rejetée par membre et par tour » : utile, mais pas une idempotence |
| Conflits, date réelle vs date de synchro, statuts `LOCAL_PENDING…CONFLICT` | ❌ (`paid_on` = date déclarée ; pas de `synced_at`) |

**Tout le chapitre est à construire.** Point d'appui existant : le service métier unique (`services.record_contribution`) et la contrainte d'unicité.

### 2.3 Gestion des tontines

| Fonctionnalité | État | Remarque |
|---|---|---|
| Création / modification | ✅ | Montant, devise, fréquence figés après lancement |
| Montant facultatif au brouillon, obligatoire à l'activation | ✅ | `activation_problems()` |
| Membres (ajout par nom, retrait, rôle, ordre, tirage au sort) | ✅ | Uniquement en brouillon |
| Périodicité / échéances | ✅ | Quotidienne, hebdo, mensuelle, tous les N jours ; tours générés au lancement |
| Historique | ✅ | Journal d'audit par tontine |
| Statuts BROUILLON / ACTIVE / SUSPENDUE / TERMINÉE / ARCHIVÉE | 🟡 | Les 5 existent ; **ARCHIVÉE n'est jamais atteignable** (aucune transition) |
| Suspension / reprise | ✅ | |
| Clôture | 🟡 | Automatique quand le dernier tour est clôturé ; pas de clôture anticipée documentée |
| Archivage | ❌ | |

### 2.4 Tontine collective (membres sans compte)

❌ **Absent.** `Participation.user` est obligatoire (FK non nulle) : impossible d'inscrire une personne sans compte sans lui créer un faux compte. Il faudra une fiche « participant non connecté » (nom, téléphone facultatif) et rendre `user` facultatif avec une contrainte « user OU fiche ».

### 2.5 Rôles et permissions

| Exigence | État | Remarque |
|---|---|---|
| MEMBER / COLLECTOR / ADMIN / AUDITOR | 🟡 | Rôles **plateforme** sur `User` ; seuls ADMIN et AUDITOR servent. MEMBER/COLLECTOR plateforme sont inutilisés (`accounts/permissions.py` n'est appelé que par ses tests). Les vrais rôles sont **par tontine** : `Participation.role` = MEMBRE / COLLECTEUR + organisateur |
| Auditeur indépendant par tontine | ❌ | AUDITOR est global (voit **toutes** les tontines) |
| Prévention des conflits d'intérêts | 🟡 | Un collecteur ne confirme pas sa propre cotisation… **sauf l'organisateur**, qui peut tout s'auto-valider |
| ADMIN plateforme voit et gère toutes les tontines | ⚠️ | Pouvoir large, à journaliser et justifier (données personnelles) |

### 2.6 Double validation

🔴 **Workflow inversé par rapport au cahier des charges.**
- Aujourd'hui : le **membre déclare** → le **collecteur confirme/rejette**. Quand le **collecteur saisit** pour un membre, la cotisation est **confirmée directement**, sans aucune action du membre.
- Demandé : le collecteur saisit → le **membre confirme ou conteste** → preuve conservée → dossier de contestation.
- Confirmation extérieure documentée (membre sans téléphone) : ❌.

Il faudra **ajouter** l'étape « confirmation par le membre » sans casser l'existant (les cotisations déjà confirmées restent valides).

### 2.7 Traçabilité et historique

| Exigence | État | Remarque |
|---|---|---|
| Identifiant, auteur, membre, montant, date, statut | ✅ | `Contribution` (`recorded_by`, `reviewed_by`, dates) |
| Date de synchronisation | ❌ | |
| Confirmation membre / contestation / résolution | ❌ | |
| Historique des modifications d'une cotisation | ❌ | Seul un message texte dans `AuditLog` |
| Journal d'audit en lecture seule | 🟡 | Protégé **dans l'admin Django** uniquement ; aucune protection en base (trigger), et l'API y écrit aussi |
| Journal structuré | 🟡 | Pas d'objet ciblé (id), pas d'avant/après, pas d'empreinte (hash chaîné) |
| « Jamais modifié silencieusement » | 🔴 | **L'admin Django permet de modifier et supprimer des cotisations, tours, participations et tontines sans aucune trace** (`tontines/admin.py`) |

### 2.8 Contestations

❌ **Absent** (pas de modèle, pas d'écran). Le seul mécanisme est le rejet par le collecteur avec un motif.

### 2.9 Reçus et rapports

| Exigence | État |
|---|---|
| Justificatif d'abonnement (page imprimable) | ✅ `billing/templates/billing/invoice.html` |
| Reçu numérique de cotisation | ❌ |
| Export PDF | ❌ |
| Historique individuel | 🟡 total payé sur le tableau de bord, pas d'historique détaillé |
| Rapport global / cotisations / bilan final | ❌ |
| Liste des retards | 🟡 « mes retards » + statut « en retard » par tour ; pas de rapport collecteur |
| Opérations en attente | 🟡 « à confirmer » pour les collecteurs |
| Registre imprimable (tontine collective) | ❌ |

### 2.10 Accessibilité et UX

| Exigence | État |
|---|---|
| Interface légère, faible consommation | ✅ Très bon point : HTML serveur, 32 Ko de CSS, aucun JS, logo lourd non chargé |
| Mobile d'abord, navigation simple | ✅ (à confirmer sur appareil réel) |
| Grands boutons / textes accessibles | 🟡 à mesurer (audit Lighthouse/axe non encore fait) |
| Multilingue | ❌ textes en dur, aucun `{% trans %}` (mais `USE_I18N=True`) |
| Instructions audio, SMS/USSD | ❌ (conforme : à préparer seulement) |

### 2.11 Abonnements et paiements

| Exigence | État | Remarque |
|---|---|---|
| Séparation abonnements / cotisations | ✅ | Modules et tables distincts ; CotiTrack ne touche jamais l'argent des tontines |
| Formules, droits par formule, limites | ✅ | 4 formules, limites membres et tontines appliquées côté serveur |
| Durée, expiration, grâce, renouvellement, changement de formule | ✅ | `billing/services.py` |
| Historique des paiements, justificatifs | ✅ | |
| Validation uniquement par le prestataire | ✅ | Webhook signé + relecture de la transaction chez FedaPay ; montant vérifié ; idempotence |
| Notifications (e-mail/SMS de rappel) | ❌ | |
| Mobile Money | 🟡 | FedaPay intégré mais **désactivé** tant que les clés ne sont pas posées ; **nom de l'en-tête de signature « à confirmer »** avec FedaPay |
| Abonnement annuel / essai | 🟡 | Champs préparés, non actifs (affiché honnêtement) |

## 3. Audit de sécurité

| # | Gravité | Constat | Emplacement |
|---|---|---|---|
| S1 | **Critique** | Admin Django : modification/suppression silencieuse des cotisations, tours, participations, tontines | `tontines/admin.py` |
| S2 | **Haute** | Aucune limitation de tentatives de connexion (web et API) | `accounts/urls.py`, `backend/src/auth/auth.controller.ts` |
| S3 | **Haute** | Mots de passe en PBKDF2 au lieu d'Argon2 ; passage à Argon2 côté Django casserait la connexion API (format différent) si l'API n'est pas adaptée en même temps | `config/settings.py`, `backend/src/auth/auth.service.ts` |
| S4 | **Haute** | Journal d'audit modifiable directement en base (aucun trigger), non chaîné | `tontines/models.py` |
| S5 | Moyenne | Organisateur peut auto-confirmer sa cotisation (conflit d'intérêts) | `services.record_contribution`, `review_contribution` |
| S6 | Moyenne | Session web de 2 semaines, pas d'expiration d'inactivité ; JWT non révocable | `config/settings.py`, `auth.module.ts` |
| S7 | Moyenne | Pas de récupération de mot de passe → comptes perdus / réinitialisations manuelles risquées | — |
| S8 | Moyenne | En-tête de signature webhook FedaPay non confirmé : risque de refuser tous les vrais webhooks | `.env.example`, `webhook.controller.ts` |
| S9 | Faible | HSTS à 1 h par défaut, pas de preload | `config/settings.py` |
| S10 | Faible | Pas de limitation de débit ni d'en-têtes de sécurité (helmet) sur l'API | `backend/src/main.ts` |
| S11 | Faible | Code d'invitation permanent, non régénérable | `tontines/models.py` |
| ✅ | — | Bons points : secrets lus de l'environnement, `.env` ignoré par git, CSRF actif, redirections `next` vérifiées, 404 sur tontines non visibles, `select_for_update` / mises à jour conditionnelles contre les doubles validations, jetons de paiement à usage spécial refusés par l'API, pas de mot de passe dans les logs | — |

## 4. Décisions à prendre avant la Phase 2

1. **Frontend** : garder Django + PWA légère (recommandé : préserve l'existant, très économe en données) **ou** migrer vers Next.js comme dans la référence (réécriture complète de l'interface, risque de régression élevé).
2. **API de synchronisation hors ligne** : dans Django (même session, déploiement unique) **ou** dans NestJS (JWT, réutilisable par la future app mobile).
3. **Double validation** : faut-il que toute cotisation saisie par le collecteur passe en « attente de confirmation du membre » (changement de comportement visible pour les utilisateurs actuels) ?
4. **Exception organisateur** : la supprimer (un tiers doit confirmer) ou la garder ?

## 5. Aperçu du plan (détaillé en Phase 2)

- **Critique** : verrouiller l'admin (S1) ; journal d'audit structuré + protégé en base (S4) ; Argon2 web + API ensemble (S3) ; limitation des connexions (S2) ; modèle de synchronisation idempotente (`client_uuid`, `synced_at`, statuts techniques) ; participants sans compte.
- **Haute** : PWA hors ligne (manifeste, service worker, IndexedDB chiffrée, file, indicateurs) ; confirmation/contestation par le membre ; dossiers de contestation ; réinitialisation et changement de mot de passe ; archivage.
- **Moyenne** : reçus, rapports, export PDF, registre imprimable ; QR code d'invitation ; appareils connectés ; auditeur par tontine ; préparation i18n.
- **Évolution future** : notifications, SMS/USSD, audio, essai/annuel, autres prestataires Mobile Money.

Migrations prévues : uniquement **additives** (nouveaux champs nullables, nouvelles tables), aucune suppression de données.
