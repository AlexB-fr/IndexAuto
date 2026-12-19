# Documentation IndexAuto

Guide operationnel pour ne plus perdre 2h a chaque utilisation.
Si quelque chose ne marche pas, va directement en **§8 Dépannage rapide** puis **§9 Vérification**.

Etat valide le 2026-08-22 : **le bouton Inspect ouvre directement la page d'inspection de l'URL dans le navigateur** (plus besoin de coller l'URL a la main). Deux bugs historiques sont corriges et documentes en §7.

---

## 1. Objectif

IndexAuto est un petit outil local (serveur web + scripts Python) qui :
- recupere les URLs d'un sitemap (`fetch_and_audit.py`),
- verifie leur statut d'indexation via l'API Google Search Console (URL Inspection),
- permet de **demander l'indexation manuellement** depuis une interface web.

Interface web : `http://localhost:17999/`. Chaque URL a trois boutons :
`Inspect`, `Demander`, `Reset`.

---

## 2. Architecture (fichiers)

| Fichier | Role |
|---|---|
| `web_interface_final.py` | Serveur web local HTTP. Sert la page, l'API `/api/...`, lance les audits. |
| `gsc_indexer_api.py` | Client API Google Search Console (URL Inspection). Contient `GoogleSearchConsoleClient`. |
| `fetch_and_audit.py` | Script d'audit (recuperation sitemap + verification indexation). |
| `indexing.db` | Base SQLite. Contient la table `urls`. |
| `config.example.yaml` | Modèle de configuration (voir §4). |
| `config.yaml` | Configuration locale, copiée depuis l'exemple. Non versionnée. |
| `service-account-key.json` | Cle du compte de service Google (NE PAS partager/commiter). |
| `static/script.js` | Code de l'interface (boutons, appels API). **Contient le fix popup-blocker §7.2.** |
| `static/style.css` | Style. |
| `launch_server.py` | Tue l'ancien serveur et relance le nouveau. A lancer pour demarrer/redemarrer. |
| `debug_web_interface.log` | Logs du serveur web (utile en cas de probleme). |
| `current_port.txt` | Port ecoute (17999 par defaut). |

Le serveur ecoute sur le port `17999`.

---

## 3. Authentification (a comprendre une fois)

L'outil s'authentifie aupres de Google avec un **compte de service** (service account),
via `service-account-key.json`. Ce n'est PAS un compte Google "humain" : c'est une identite
technique ajoutee comme proprietaire de la propriete GSC `https://www.example.com/`.

**Consequences :**
- L'inspection d'URL est executee **par le compte de service**, cote serveur.
- L'API renvoie un `inspectionResultLink` qui contient un `id` de session.
- **Ce lien s'ouvre correctement dans VOTRE navigateur** (compte humain) : Google resout
  l'inspection et affiche la page directement. C'est le comportement normal et c'est ce qui
  marche aujourd'hui (plus besoin de coller l'URL a la main).

### Horloge / DST — le vrai piege (corrige)
En haut de `gsc_indexer_api.py`, il y avait un "monkey-patch" qui decalait l'horloge de **-1h**
(`google.auth._helpers.utcnow = ... - timedelta(hours=1)`), suppose corriger un decalage DST
Windows. Or le decalage reel mesure etait ~0s. Ce decalage artificiel de -1h faisait que le
token JWT etait genere 1h dans le passe -> Google le rejetait (`invalid_grant`) -> l'appel API
echouait -> le serveur renvoyait un lien **generique sans `id`** -> la page GSC generique
s'ouvrait. **Ce monkey-patch a ete SUPPRIME** (il est absent du code actuel).
Si un jour l'auth refait defaut, ne le reintroduisez PAS : mesurez le vrai decalage horloge
(`curl` vs heure locale) et reglez l'horloge de la machine. Voir §9.2.

---

## 4. Configuration (`config.yaml`)

Copier `config.example.yaml` en `config.yaml` (non versionné) puis adapter :

```yaml
service_account_path: "service-account-key.json"
database_path: "indexing.db"
site_url: "https://example.com/"            # <-- propriete GSC initiale
sitemap_url: "https://example.com/sitemap.xml"
api_rate_limit_seconds: 1
api_max_retries: 3
api_retry_delay_seconds: 5
log_level: "INFO"
```

### `site_url` (le reglage initial)
`site_url` sert uniquement a **creer le premier domaine** (id 1) au premier lancement de la
base. Ensuite, les domaines sont stockes dans la table `domains` et ajoutes via
l'interface (`/api/domains`, voir §14) : modifier `config.yaml` ne change plus un domaine
existant.

---

## 5. Fonctionnement du bouton Inspect (etat actuel)

Quand vous cliquez **Inspect** :
1. Le navigateur ouvre **immediatement** un nouvel onglet (geste utilisateur conserve, voir §7.2),
   puis appelle `/api/inspect?url=...` en arriere-plan.
2. Le serveur interroge l'API GSC (compte de service) et recupere le statut
   (`INDEXED` / `NOT_INDEXED` + `coverage_state`), affiche dans l'interface, et renvoie le
   `inspectionResultLink` de l'API (contient `&id=...`).
3. L'onglet ouvert est redirige vers ce lien -> **la page d'inspection de l'URL s'affiche
   directement**, avec le bouton « Demander l'indexation ». L'URL est aussi copiee dans le
   presse-papiers (bonus, inutile de la coller).

Format du lien renvoye (exemple reel) :
`https://search.google.com/search-console/inspect?resource_id=https://www.example.com/&id=XXXX&utm_medium=link&utm_source=api`

> En resume : un clic Inspect = la page d'inspection s'ouvre toute seule.

---

## 6. Lancer / redemarrer le serveur

Le serveur Python reste en memoire. Apres **toute modification** de `gsc_indexer_api.py`,
`web_interface_final.py` ou `static/script.js`, **redemarrez** (Python ne recharge pas les
modules ; meme le JS statique est re-lu a chaque requete, mais un redemarrage ne fait pas de mal
et tue proprement l'ancien processus).

```bat
rem Depuis le dossier du projet :
python launch_server.py
```
Cela tue l'ancien processus sur 17999, en demarre un nouveau et ouvre le navigateur.
Si le navigateur ne s'ouvre pas : allez sur `http://localhost:17999/` et faites **Ctrl+Maj+R**.

---

## 7. Les deux bugs qui ont couté 2h (a ne plus reproduire)

### 7.1 Côté serveur — monkey-patch horloge (DEJA CORRIGE, ne pas reintroduire)
Le decalage `-timedelta(hours=1)` sur `google.auth._helpers.utcnow` cassait l'auth
(`invalid_grant`), et l'API echouait -> lien generique renvoye. **Supprime du code.**
Si l'auth refait defaut : mesurez le decalage horloge reel et reglez la machine, ne patch pas.

### 7.2 Côté navigateur — bloqueur de popups (DEJA CORRIGE dans `static/script.js`)
`window.open(...)` appele **apres** un `await` (a l'interieur d'un `.then`/async) n'est plus
considéré comme un geste utilisateur -> le navigateur **bloque la fenetre** (popup).
Le fix : on ouvre `window.open('','_blank')` **de facon synchrone** dans le handler du clic
(geste conserve), on capture la reference, puis on fait `w.location.href = lien` une fois
l'API repondue. Si jamais un blocage persiste, **autorisez les popups pour `localhost`**
(parametres du navigateur) — c'est la seule raison restante pour laquelle rien ne s'ouvrirait.

---

## 8. Dépannage rapide (symptome -> cause -> action)

| Symptome | Cause probable | Action |
|---|---|---|
| Inspect ouvre la **page GSC generique** (pas l'inspection) | Lien renvoye sans `&id=` = l'API a echoue (auth) | Voir §9.2 (verifier auth), redemarrer §6. |
| Rien ne s'ouvre du tout au clic Inspect | Popup bloquee | Autoriser popups pour localhost ; Ctrl+Maj+R. |
| Inspect ouvre un onglet vide puis rien | JS ancien en cache | Ctrl+Maj+R (les statiques sont en `no-store`). |
| « Serveur injoignable » | Serveur pas lance/crashe | `python launch_server.py` (§6), lire `debug_web_interface.log`. |
| Statut ne s'actualise plus | Auth echouee (horloge) | §9.2 ; ne reintroduisez PAS le monkey-patch. |
| Boutons ne reviennent pas apres Reset | Pas de refresh | F5 / Ctrl+Maj+R. |
| Erreur 404 sur page GSC ouverte | Jamais `id=<url>` a la main | Le `id` doit venir de l'API (il vient, voir §5). |

---

## 9. Vérification en ligne de commande (sans perdre de temps)

### 9.1 Tester le endpoint live (le lien renvoye doit contenir `&id=`)
```bat
python -c "import urllib.request,urllib.parse,json; u='http://localhost:17999/api/inspect?'+urllib.parse.urlencode({'url':'https://www.example.com/ma-page/'}); print(json.load(urllib.request.urlopen(u,timeout=30)))"
```
Attendu : `inspection_link` contient `&id=` et `status` vaut INDEXED/NOT_INDEXED (pas ERROR).

### 9.2 Verifier l'authentification du compte de service
```bat
python -c "from gsc_indexer_api import GoogleSearchConsoleClient as C; c=C('service-account-key.json'); print('link test:', c.inspect_url('https://www.example.com/ma-page/')['inspection_link'])"
```
Si ca renvoie un lien avec `&id=` -> auth OK. Si `invalid_grant` / erreur -> reglez l'horloge
de la machine (ne patch pas le code). Mesurer le decalage : comparez `date` Windows et
`curl -sI https://www.googleapis.com`.

### 9.3 Mesurer le decalage horloge (si auth en defaut)
```bat
python -c "import time; print('epoch local vs google:', time.time())"
```
Le decalage vs Google doit etre de l'ordre de quelques secondes, pas 1h.

---

## 10. Base de données (`indexing.db`) — rétablir une URL

Table `urls` :
- `url` : l'URL.
- `last_status` : `INDEXED` / `NOT_INDEXED` / `EN ATTENTE`.
- `last_checked_date`, `last_submitted_date` : dates automatiques.
- `manual_inspected_at` : date du clic Inspect (bouton passe a « Demander »).
- `manual_submitted_at` : date du clic Demander (bouton passe a « Reset »).

« Rétablir » une URL (pouvoir la re-inspecter / re-indexer) = remettre ces deux champs a NULL :
```bat
python -c "import sqlite3; c=sqlite3.connect('indexing.db'); cur=c.cursor(); cur.execute(\"UPDATE urls SET manual_inspected_at=NULL, manual_submitted_at=NULL WHERE url='https://www.example.com/ma-page/'\", ); c.commit(); print(cur.rowcount,'row(s)'); c.close()"
```
(L'interface propose aussi le bouton `Reset` par URL et « Reset soumissions >72h ».)

---

## 11. Checklist « avant de dire ça marche pas »

1. Serveur lance ? `python launch_server.py` puis onglet `http://localhost:17999/` + Ctrl+Maj+R.
2. Popups autorisees pour localhost ?
3. `/api/inspect` renvoie un lien avec `&id=` ? (§9.1)
4. Si pas de `&id=` -> auth (§9.2), horloge machine (§9.3), pas de monkey-patch.
5. `site_url` dans `config.yaml` correspond à une propriété GSC accessible par le compte de service ?

---

## 12. Résumé des points qui cassent

1. **Inspect ouvre directement l'inspection** (avec `&id=`) — c'est le fonctionnement normal.
2. **Popup-blocker** : le fix est dans `script.js` (window.open synchrone). Autoriser popups si blocage.
3. **Auth** : le monkey-patch -1h est supprime. Ne le remettez pas ; reglez l'horloge si defaut.
4. **Redemarrer le serveur** apres edit Python (§6).
5. **`site_url`** doit matcher la propriete GSC du compte de service (§4).
6. **Cache navigateur** : Ctrl+Maj+R en cas de doute (statiques en `no-store`).

---

## 13. Priorités d'indexation (`priorities.json`)

Contrat complet (champs, variantes, erreurs, checklist producteur) :
**[`PRIORITIES_SPEC.md`](PRIORITIES_SPEC.md)**.

IndexAuto lit automatiquement le fichier de priorités du domaine à chaque appel
`/api/urls` (aucun redémarrage nécessaire quand ce fichier change) :
`priorities\<host>.json` (ex. `priorities/exemple.com.json`). Pour le premier domaine
(id 1), l'ancien `priorities.json` à la racine reste utilisé en secours s'il n'existe pas
de fichier par domaine. Format recommandé :

```json
{
  "source": "exemple-reco-2026-12-19",
  "generated_at": "2026-12-19T18:00:00",
  "daily_limit": 12,
  "groups": [
    {
      "label": "Pages produit",
      "ordered": false,
      "urls": [
        "https://www.example.com/ma-page/",
        { "url": "https://www.example.com/autre-page/", "reason": "page clé" }
      ]
    },
    {
      "label": "Cluster pierres",
      "ordered": true,
      "urls": [
        "https://www.example.com/page-1/",
        "https://www.example.com/page-2/"
      ]
    }
  ]
}
```

- Ordre des groupes = ordre du tableau `groups` (ou `order`/`rank` explicite s'il est fourni).
- `ordered: false` (défaut) : URLs du groupe de même rang, départage alphabétique.
- `ordered: true` : l'ordre du tableau `urls` donne le rang (1, 2, 3…).
- `daily_limit` optionnel : objectif indicatif par jour (défaut **12**), jamais bloquant.
- Variantes acceptées : liste plate d'URLs, `{ordered, urls}` seul, `groups` sous forme
  d'objet `{nom: [...]}`, et ancien format `items` (rétrocompatible ; `priority`
  croissant sert d'ordre si les valeurs diffèrent).
- **Fichier présent** : son contenu remplace la table `url_priorities` (les URLs absentes
  ne sont plus prioritaires).
- **Fichier supprimé** : les priorités sont effacées.
- **JSON invalide** : les priorités précédentes sont conservées, l'erreur est dans
  `debug_web_interface.log`.
- Une priorité est **active tant que l'URL n'est pas `INDEXED`**. Elle s'affiche avec
  `★ P1` (groupe 1) ou `★ P1.2` (groupe 1, position 2), un liseré ambre, un tooltip
  (groupe / position / raison / source / date), le compteur `Prioritaires : N`, le
  compteur `Aujourd'hui : X / daily_limit` et le filtre `★ Prioritaires uniquement`.
  Les prioritaires actives sont triées en tête par groupe puis par rang.
- Table : `url_priorities (url PK, domain_id, priority, reason, source, created_at, updated_at,
  group_id, group_label, group_rank, url_rank, ordered)`.
- `/api/urls?domain_id=N` renvoie en plus : `priority`, `priority_reason`, `priority_source`,
  `priority_updated_at`, `priority_group_id`, `priority_group_label`,
  `priority_group_rank`, `priority_url_rank`, `priority_ordered`, ainsi que
  `daily_limit`, `submitted_today`, `priorities_source`, `priorities_generated_at`,
  `priority_groups`, `priority_count`.
- Après une modification du code serveur/JS, redémarrer le serveur (§6).

---

## 14. Multi-domaine

### Principe
Une **seule clé de compte de service** (`service-account-key.json`), plusieurs propriétés
GSC. Chaque domaine est une ligne de la table `domains` (`host`, `label`, `gsc_property`,
`sitemap_url`, `daily_limit`, `last_audit_at`). Les tables `urls` et `url_priorities`
portent un `domain_id` ; un domaine ne voit que ses URLs et ses priorités.

### Ajouter un domaine (interface)
1. Dans Search Console, ajouter l'email du compte de service
   (`<compte-de-service>@<projet>.iam.gserviceaccount.com`) comme utilisateur de
   la propriété cible — **Accès total** suffit.
2. Cliquer sur **＋ Domaine**, saisir le domaine (ex. `exemple.com`). Champs optionnels :
   nom affiché, sitemap, limite quotidienne (12 par défaut).
3. `POST /api/domains` :
   - liste les propriétés via `sites().list()` et choisit `sc-domain:<domaine>` en priorité,
     sinon une propriété URL-prefix correspondante ;
   - découvre le sitemap : sitemaps déclarés dans GSC → `robots.txt` → chemins usuels
     (`/sitemap.xml`, `/sitemap_index.xml`, `/wp-sitemap.xml`), ou utilise l'URL saisie ;
   - importe les URLs (filtrées sur le domaine) avec le statut `PENDING`.
   - doublon de host/propriété → HTTP 409 ; propriété non accessible → HTTP 400 avec l'email
     du compte de service à ajouter.

### API
| Méthode | Route | Rôle |
|---|---|---|
| GET | `/api/domains` | Liste des domaines (avec `url_count`, `indexed_count`), domaine par défaut, email du compte de service. |
| POST | `/api/domains` | Ajoute un domaine : `{domain, label?, sitemap_url?, daily_limit?, gsc_property?}`. |
| GET | `/api/urls?domain_id=N` | URLs + priorités + métadonnées du domaine N. |
| GET | `/api/inspect?url=...&domain_id=N` | Inspection d'une URL sur la propriété du domaine. |
| POST | `/run` | Lance l'audit du domaine : `{domain_id}`. |
| POST | `/api/reset-stale` | Réinitialise les demandes >72h du domaine : `{domain_id}`. |

Sans `domain_id`, les anciennes routes retombent sur le domaine par défaut (premier
domaine actif par id).

### Audit en ligne de commande
```bat
python fetch_and_audit.py --domain-id 2
python fetch_and_audit.py --domain-id 2 --limit 10
```
Le script lit la propriété et le sitemap du domaine dans la base (plus dans `config.yaml`).

### Priorités par domaine
Déposer `priorities\<host>.json` (même format qu'au §13). Le fichier est synchronisé dans
`url_priorities` au prochain `/api/urls` ; supprimé, il efface les priorités du domaine.
`priorities/` est ignoré par Git.
