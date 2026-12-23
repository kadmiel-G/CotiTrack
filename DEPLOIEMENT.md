# Déployer CotiTrack sur Render

Le fichier `render.yaml` (« Blueprint ») décrit tout ce qu'il faut. Render crée
automatiquement :

| Ressource | Nom | Rôle |
|---|---|---|
| Base PostgreSQL | `cotitrack-db` | Données partagées |
| Service web Python | `cotitrack-web` | Site Django (+ administration) |
| Service web Node | `cotitrack-api` | API NestJS (`/api/...`) |

Les clés secrètes (`DJANGO_SECRET_KEY`, `JWT_SECRET`) sont **générées par Render** :
personne n'a besoin de les connaître ni de les copier.

## 1. Créer le Blueprint (une seule fois)

1. Crée un compte sur https://render.com, avec ton compte GitHub, c'est le plus simple.
2. Autorise Render à accéder au dépôt **CotiTrack**.
3. Dans le tableau de bord : **New → Blueprint**, puis choisis le dépôt `CotiTrack`
   et la branche `main`.
4. Render lit `render.yaml` et te demande les variables marquées « à remplir » :

   | Variable | Service | Quoi mettre |
   |---|---|---|
   | `DJANGO_SUPERUSER_USERNAME` | web | Ton identifiant administrateur, ex. `kadmiel` |
   | `DJANGO_SUPERUSER_EMAIL` | web | Ton e-mail |
   | `DJANGO_SUPERUSER_PASSWORD` | web | Un mot de passe solide (12 caractères minimum) |
   | `DJANGO_ALLOWED_HOSTS` | web | Laisse vide pour l'instant (sauf si tu as déjà un domaine) |
   | `DJANGO_CSRF_TRUSTED_ORIGINS` | web | Laisse vide pour l'instant |
   | `CORS_ORIGINS` | api | Laisse vide pour l'instant |

5. Clique sur **Apply**. Le premier déploiement prend quelques minutes : création
   de la base, migrations, fichiers statiques, puis compte administrateur.

## 2. Vérifier

- Site : `https://cotitrack-web.onrender.com` (le nom exact est affiché sur Render).
  Inscris-toi, crée une tontine.
- Administration : `https://cotitrack-web.onrender.com/admin/`, avec le compte
  administrateur défini à l'étape 1.
- API : `https://cotitrack-api.onrender.com/api/health` doit répondre `{"status":"ok"}`.

Une fois connecté, tu peux supprimer `DJANGO_SUPERUSER_PASSWORD` des variables :
le compte est déjà créé et ne sera jamais modifié par un déploiement.

## 3. Mises à jour

Chaque fusion dans `main` redéploie automatiquement les deux services. Les
migrations Django s'exécutent pendant la construction du site (`build.sh`).

⚠️ Si une version modifie la base, l'API peut redémarrer avant la fin des
migrations du site. Dans ce cas, relance simplement l'API depuis Render
(**Manual Deploy → Deploy latest commit**).

## 4. Ton propre nom de domaine (facultatif)

1. Sur `cotitrack-web` : **Settings → Custom Domains**, ajoute par exemple
   `app.cotitrack.com` et suis les instructions DNS.
2. Dans **Environment** :
   - `DJANGO_ALLOWED_HOSTS` = `app.cotitrack.com`
   - `DJANGO_CSRF_TRUSTED_ORIGINS` = `https://app.cotitrack.com`

## 5. Ouvrir le paiement des abonnements

Les variables d'abonnement sont dans le Blueprint. Les deux clés FedaPay
(`FEDAPAY_SECRET_KEY`, `FEDAPAY_WEBHOOK_SECRET`) se saisissent à la main
dans Render → `cotitrack-api` → *Environment*. Le détail, et ce qu'il faut
demander à FedaPay, est dans [PAIEMENTS.md](PAIEMENTS.md). Tant que ce
n'est pas fait, le site affiche « Paiement bientôt disponible ».

## 6. Avant d'ouvrir à de vrais utilisateurs

Le Blueprint utilise les offres **gratuites** pour que tu puisses tester sans
payer. Elles conviennent à une démonstration, pas à une utilisation réelle :

- Un service web gratuit **se met en veille** après 15 minutes sans visite : la
  visite suivante attend son réveil, qui prend environ une minute.
- La base PostgreSQL gratuite **expire 30 jours après sa création**. Elle devient
  alors inaccessible, et Render la **supprime avec toutes ses données** 14 jours
  plus tard si tu ne passes pas à une offre payante.
- Un seul compte Render ne peut avoir qu'**une seule base gratuite** à la fois, et
  les services gratuits partagent 750 heures d'exécution par mois.

Pour de vrais membres, passe au minimum la **base** et le **site** sur une offre
payante (dans `render.yaml`, change `plan: free`, ou fais-le dans le tableau de
bord). Active aussi les **sauvegardes** de la base. Vérifie les prix à jour sur
https://render.com/pricing.

## Inscription avec Google et Apple

Chaque bouton apparaît tout seul dès que ses clés sont renseignées sur Render
(service **cotitrack-web** → *Environment*). Sans clés, rien ne change à l'écran.
Remplace `cotitrack-web.onrender.com` par ton domaine si tu en as un ; en
changeant de domaine, ajoute aussi la nouvelle adresse chez Google et Apple.

### Google (gratuit)

1. Sur https://console.cloud.google.com, crée un projet « CotiTrack ».
2. Dans **Google Auth Platform**, renseigne le nom de l'application, ton e-mail,
   et choisis le public **Externe**.
3. **Clients → Créer un client → Application Web**. Dans « URI de redirection
   autorisés », colle exactement :
   `https://cotitrack-web.onrender.com/connexion/google/retour/`
4. Copie l'ID client et le secret dans `GOOGLE_CLIENT_ID` et `GOOGLE_CLIENT_SECRET`.
5. Dans **Audience**, clique sur **Publier l'application**.

Pour afficher ton logo sur l'écran de Google, il faut faire valider la marque,
ce qui demande une page de politique de confidentialité sur ton site.

### Apple (compte Apple Developer payant obligatoire)

1. Sur https://developer.apple.com/account, **Identifiers** : crée un **App ID**
   avec « Sign in with Apple » coché.
2. Crée un **Services ID** (ex. `com.cotitrack.web`), coche « Sign in with Apple »,
   puis **Configure** : choisis l'App ID ci-dessus, et indique
   - domaine : `cotitrack-web.onrender.com`
   - Return URL : `https://cotitrack-web.onrender.com/connexion/apple/retour/`
3. **Keys** : crée une clé avec « Sign in with Apple » et télécharge le fichier
   `.p8`. Apple ne le donne qu'une fois, garde-le en lieu sûr.
4. Sur Render :

   | Variable | Quoi mettre |
   |---|---|
   | `APPLE_SERVICES_ID` | L'identifiant du Services ID |
   | `APPLE_TEAM_ID` | Ton Team ID (page *Membership*) |
   | `APPLE_KEY_ID` | L'identifiant de la clé |
   | `APPLE_PRIVATE_KEY` | Tout le contenu du fichier `.p8` |

### Ce qui se passe pour les membres

- Nouvelle personne : le compte est créé avec son nom Google ou Apple. Si Apple
  ne transmet pas de nom, CotiTrack le demande.
- Adresse déjà utilisée par un compte CotiTrack : on demande le mot de passe de ce
  compte une seule fois, pour les relier. Sans cela, quelqu'un pourrait s'inscrire
  d'avance avec l'adresse d'une autre personne et garder un accès à son compte.
- La session dure 48 heures, comme avec « Rester connecté ».
- Dans le navigateur intégré de Facebook ou d'Instagram, le bouton Google est
  masqué, car Google y refuse la connexion.

## E-mails : « Mot de passe oublié »

Le lien « Mot de passe oublié ? » envoie un e-mail avec le nom d'utilisateur et
un lien pour choisir un nouveau mot de passe. Tant que les variables ci-dessous
ne sont pas renseignées sur Render (service **cotitrack-web** → *Environment*),
la page propose le code de secours, remis à l'inscription, ou de contacter
l'administrateur.

Pour quelqu'un qui n'a ni e-mail ni code : vérifie son identité (par exemple en
l'appelant), puis dans l'administration → *Utilisateurs*, coche la personne et
choisis l'action **Créer un lien « nouveau mot de passe »**. Envoie-lui ce lien :
il est valable 3 jours et une seule fois.

| Variable | Exemple | Rôle |
|---|---|---|
| `EMAIL_HOST` | `smtp-relay.brevo.com` | Serveur SMTP du fournisseur d'e-mails |
| `EMAIL_PORT` | `587` | Port SMTP (587 avec TLS) |
| `EMAIL_HOST_USER` | identifiant SMTP | Fourni par le fournisseur |
| `EMAIL_HOST_PASSWORD` | clé SMTP | Secret : à saisir sur Render, jamais dans le code |
| `EMAIL_USE_TLS` | `true` | Chiffrement de la connexion |
| `DEFAULT_FROM_EMAIL` | `CotiTrack <contact@ton-domaine>` | Adresse d'expéditeur (validée chez le fournisseur) |

Renseigne aussi `SUPPORT_WHATSAPP` (ton numéro au format international, ex.
`2290197000000`) : la page affiche alors un lien pour t'écrire sur WhatsApp.
C'est la seule issue pour les membres inscrits sans adresse e-mail.

« Rester connecté 48 h sur cet appareil » garde la session ouverte 48 heures au
plus, puis il faut se reconnecter ; la durée se change avec `REMEMBER_ME_HOURS`.
