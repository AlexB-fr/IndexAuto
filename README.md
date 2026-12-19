# IndexAuto

Petit outil local pour suivre et prioriser l'indexation Google de plusieurs domaines, sans passer
par une interface SaaS.

IndexAuto ne soumet **pas** de pages à l'API Indexing de Google (réservée aux offres
d'emploi et aux livestreams). Il :

1. récupère les URLs d'un sitemap ;
2. vérifie leur statut d'indexation via l'**API URL Inspection** de Google Search Console ;
3. affiche les URLs dans une interface web locale ;
4. permet d'ouvrir directement la page d'inspection GSC pour demander l'indexation
   manuellement ;
5. met en avant les URLs prioritaires du jour.

## Démarrage rapide

Prérequis : Python 3, **une seule** clé de compte de service Google (`service-account-key.json`),
avec accès aux propriétés Search Console des domaines à suivre.

```bat
cd C:\chemin\vers\IndexAuto
pip install -r requirements.txt
python launch_server.py
```

L'interface s'ouvre sur `http://localhost:17999/`.

Avant de lancer :

- placer la clé du compte de service dans `service-account-key.json` ;
- ajouter l'email du compte de service comme utilisateur (« Accès total » suffit) de chaque
  propriété GSC dans Search Console ;
- copier `config.example.yaml` en `config.yaml` et adapter `site_url` et `sitemap_url`
  (au premier lancement, ils créent le domaine initial).

### Ajouter un domaine

Dans l'interface : bouton **＋ Domaine**, saisir le domaine (ex. `exemple.com`) ; le nom
affiché, le sitemap et la limite quotidienne sont optionnels. IndexAuto :

1. vérifie que le compte de service voit une propriété GSC correspondante (préfère
   `sc-domain:<domaine>`, sinon une propriété URL-prefix) ;
2. détecte le sitemap (GSC → `robots.txt` → chemins usuels) ou utilise celui saisi ;
3. crée le domaine, importe ses URLs et le rend sélectionnable dans le menu déroulant.

Un domaine déjà présent n'est pas dupliqué. Les URLs, statuts manuels et priorités sont
séparés par domaine.

## Fonctionnement

### Audit

`fetch_and_audit.py` télécharge le sitemap du domaine, ajoute les nouvelles URLs dans
`indexing.db`, puis interroge l'API URL Inspection pour chaque URL. Le statut est
stocké dans la table `urls` (`INDEXED`, `NOT_INDEXED`, `ERROR`), avec un `domain_id`.

L'audit peut être lancé depuis l'onglet « Audit complet » de l'interface (pour le domaine
sélectionné) ou en ligne de commande :

```bat
python fetch_and_audit.py
python fetch_and_audit.py --domain-id 2
```

### Boutons de l'interface

- **Inspect** : ouvre la page d'inspection de l'URL dans Search Console. C'est dans
  GSC que l'on clique sur « Demander l'indexation ».
- **Demander** : marque l'URL comme demandée dans IndexAuto (date
  `manual_submitted_at`). Aucun appel API n'est fait.
- **Reset** : remet à zéro l'état manuel d'une URL et la repasse en `NOT_INDEXED` si son
  statut était `SUBMITTED` (un statut `INDEXED` n'est jamais dégradé).
- **Reset soumissions >72h** : réinitialise les demandes anciennes non indexées.

### Priorités

Chaque domaine lit son propre fichier : `priorities/<host>.json`
(ex. `priorities/exemple.com.json`). Pour le premier domaine (id 1), l'ancien
`priorities.json` à la racine reste utilisé en secours. Les fichiers permettent de définir des groupes d'URLs
prioritaires, ordonnés ou non, avec une limite quotidienne indicative (12 par défaut).
Ils sont relus automatiquement à chaque chargement de la liste, sans redémarrage.

Le contrat complet est dans [`PRIORITIES_SPEC.md`](PRIORITIES_SPEC.md).

## Fichiers principaux

| Fichier | Rôle |
|---|---|
| `web_interface_final.py` | Serveur HTTP local, API `/api/...`, interface et lancement des audits. |
| `gsc_indexer_api.py` | Client Search Console (URL Inspection) et accès SQLite. |
| `domain_utils.py` | Correspondance domaine ↔ propriété GSC, découverte du sitemap. |
| `sitemap_utils.py` | Lecture des sitemaps et sitemap indexes. |
| `fetch_and_audit.py` | Récupération du sitemap et audit des URLs par domaine. |
| `static/script.js` | Logique de l'interface (domaines, filtres, boutons, priorités). |
| `static/style.css` | Style de l'interface. |
| `indexing.db` | Base SQLite locale (domaines, URLs, statuts, priorités). Non versionnée. |
| `config.example.yaml` | Modèle de configuration locale (domaine initial, paramètres). |
| `config.yaml` | Configuration locale (copiée depuis l'exemple). Non versionnée. |
| `service-account-key.json` | Clé du compte de service. **Ne jamais versionner.** |
| `DOCUMENTATION.md` | Documentation détaillée et dépannage. |
| `PRIORITIES_SPEC.md` | Format du fichier de priorités. |
| `LICENSE` | Licence Apache 2.0. |
| `NOTICE` | Mention de copyright et d'attribution. |
| `THIRD_PARTY_NOTICES.md` | Licences des dépendances tierces. |

## Données et sécurité

Ne sont pas versionnés : `service-account-key.json`, `indexing.db`, `config.yaml`,
`priorities.json`, `priorities/`, les logs et les fichiers d'exécution
(`current_port.txt`). Voir `.gitignore`.

L'outil est prévu pour un usage local (`localhost`). La clé du compte de service reste
côté serveur et n'est jamais exposée à l'interface.

## État actuel

- Version **multi-domaines** : un menu déroulant sélectionne le domaine, **＋ Domaine**
  ajoute un site (propriété GSC déjà partagée avec le compte de service, sitemap détecté
  ou saisi).
- Chaque domaine possède ses URLs, son historique manuel et ses priorités ; les domaines
  ajoutés sont stockés dans `indexing.db`.
- L'API Indexing n'est pas utilisée ; seul l'URL Inspection et le lien GSC manuel
  sont exploités.

## Licence et attribution

IndexAuto est distribué sous **Apache License 2.0** — voir [`LICENSE`](LICENSE) et
[`NOTICE`](NOTICE).

La réutilisation, la modification et la distribution sont autorisées, y compris pour un
usage commercial, à condition de conserver les mentions de copyright et le fichier
`NOTICE`, et de citer **IndexAuto by AlexB-fr** comme source d'origine :

https://github.com/AlexB-fr/IndexAuto

La licence Apache 2.0 inclut une concession de brevet. Les composants tiers sont listés
dans [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Dépannage

Voir `DOCUMENTATION.md`, notamment les sections sur l'authentification du compte de
service, les popups du navigateur et le redémarrage du serveur.
