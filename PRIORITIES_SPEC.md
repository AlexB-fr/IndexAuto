# Contrat `priorities.json` — IndexAuto

Ce document est la référence pour tout projet qui produit des listes d'URLs à
prioriser dans IndexAuto. Il décrit le format accepté, les règles de lecture et ce qui se
passe en cas d'erreur.

- **Fichier à écrire** : `priorities\<host>.json` (ex. `priorities\exemple.com.json`).
  Pour le premier domaine (id 1), le fichier `priorities.json` à la racine reste lu en
  secours s'il n'y a pas de fichier par domaine.
- **Encodage** : UTF-8 (BOM toléré)
- **Relecture** : automatique à chaque appel `GET /api/urls` (toutes les ~30 s via
  l'interface, et à chaque chargement/rafraîchissement). Aucun redémarrage nécessaire.
- **Consommateur** : `web_interface_final.py` (`_parse_priorities_data` /
  `_sync_priorities_for_domain`). La synchro se fait sur le hash SHA-256 du fichier, et les
  priorités sont stockées par `domain_id`.

## 1. Format recommandé (groupes)

```json
{
  "source": "exemple-reco-2026-12-19",
  "generated_at": "2026-12-19T18:00:00",
  "daily_limit": 12,
  "groups": [
    {
      "id": "pages-produit",
      "label": "Pages produit",
      "ordered": false,
      "reason": "recommandation indexation du jour",
      "urls": [
        "https://www.example.com/page-a/",
        {
          "url": "https://www.example.com/page-b/",
          "reason": "page clé non indexée"
        }
      ]
    },
    {
      "id": "cluster-pierres",
      "label": "Cluster pierres",
      "ordered": true,
      "urls": [
        "https://www.example.com/page-c/",
        "https://www.example.com/page-d/"
      ]
    }
  ]
}
```

### Champs

| Niveau | Champ | Obligatoire | Rôle |
|---|---|---|---|
| racine | `source` | recommandé | Nom de la source / reco (affiché dans l'info-bulle). |
| racine | `generated_at` | recommandé | Date ISO de génération (affichée, stockée dans `updated_at`). |
| racine | `daily_limit` | non | Objectif indicatif d'URLs par jour (entier > 0, défaut **12**). |
| racine | `groups` | oui (format recommandé) | Liste ordonnée de groupes, ou objet `{ "Nom du groupe": [...] }`. |
| groupe | `id` | non | Identifiant technique (généré `g1`, `g2`… si absent). |
| groupe | `label` | non | Nom lisible affiché dans l'info-bulle. |
| groupe | `ordered` | non | `true` = l'ordre du tableau `urls` est respecté ; `false`/absent = URLs de même rang (départage alphabétique). |
| groupe | `order` / `rank` | non | Entier pour forcer l'ordre du groupe. Si au moins un groupe en a un, les groupes avec `order` passent avant ceux sans, par valeur croissante. Sinon l'ordre du tableau `groups` fait foi. |
| groupe | `reason` | non | Raison appliquée par défaut aux URLs du groupe. |
| groupe | `source` | non | Surcharge locale de `source`. |
| groupe | `urls` | oui | Tableau d'URLs : chaîne, ou objet `{ "url", "reason"?, "source"? }`. |
| URL | `url` | oui | URL **exacte** telle que stockée dans IndexAuto (https, slash final compris). |

### Règles d'ordre

1. Les groupes sont traités dans l'ordre déclaré (ou selon `order`/`rank` s'il est fourni).
2. Dans un groupe `ordered: true`, la position dans le tableau `urls` donne le rang
   (1, 2, 3…).
3. Dans un groupe `ordered: false`, toutes les URLs ont le même rang ; l'interface les
   départage par ordre alphabétique.
4. Un groupe prioritaire reste prioritaire **tant que l'URL n'est pas `INDEXED`**.
5. Une URL en doublon (dans un groupe ou entre groupes) n'est gardée qu'une fois :
   la **première occurrence** gagne.
6. Les lignes vides ou objets sans `url` sont ignorés.

## 2. Variantes acceptées (souplesse d'entrée)

Toutes ces formes sont valides ; la forme « groupes » reste la plus expressive.

### a) Un seul groupe sans ordre — liste plate

```json
["https://www.example.com/page-a/", "https://www.example.com/page-b/"]
```

### b) Un seul groupe, ordonné ou non

```json
{
  "source": "exemple-reco-2026-12-19",
  "ordered": true,
  "urls": ["https://www.example.com/page-1/", "https://www.example.com/page-2/"]
}
```

### c) Groupes sous forme d'objet (ordre des clés = ordre des groupes)

```json
{
  "source": "exemple-reco-2026-12-19",
  "groups": {
    "Pages produit": ["https://www.example.com/page-a/"],
    "Cluster pierres": {
      "ordered": true,
      "urls": ["https://www.example.com/page-c/", "https://www.example.com/page-d/"]
    }
  }
}
```

### d) Ancien format `items` (rétrocompatible)

```json
{
  "source": "exemple-reco-2026-12-19",
  "generated_at": "2026-12-19T18:00:00",
  "items": [
    { "url": "https://www.example.com/page-a/", "reason": "page clé", "priority": 1 },
    { "url": "https://www.example.com/page-b/", "priority": 2 }
  ]
}
```

- Interprété comme un seul groupe.
- Si les valeurs `priority` diffèrent, elles servent d'ordre croissant (1 avant 2).
- Si toutes les `priority` sont égales (défaut 1), le groupe est sans ordre.

## 3. Comportement en cas d'erreur ou de changement

| Situation | Comportement IndexAuto |
|---|---|
| Fichier mis à jour (contenu différent) | Resynchronisation immédiate, remplacement complet des priorités. |
| Fichier absent | **Toutes les priorités sont effacées** (et `daily_limit` revient à 12). |
| JSON invalide / format non reconnu | Les **priorités précédentes sont conservées** ; l'erreur est loguée une fois dans `debug_web_interface.log`. |
| `items: []`, `groups: []` ou liste vide | Priorités effacées (fichier valide mais vide). |
| URL absente de la base IndexAuto | Elle est stockée en priorité mais n'apparaît pas dans l'interface tant qu'elle n'existe pas dans `indexing.db`. |

**Conseil d'écriture** : écrire d'abord dans un fichier temporaire puis remplacer
le fichier de priorités atomiquement (rename), pour ne jamais exposer un JSON partiel.
Si aucune reco n'est disponible, supprimer le fichier ou écrire une liste vide pour
lever les priorités.

## 4. Effet dans l'interface IndexAuto

- Les URLs prioritaires actives remontent en tête, triées par groupe puis par rang.
- Badge `★ P1` (groupe 1, sans ordre) ou `★ P1.2` (groupe 1, position 2).
- Info-bulle : nom du groupe, position éventuelle, raison, source, date.
- Filtre `★ Prioritaires uniquement` et compteur `Prioritaires : N`.
- Compteur `Aujourd'hui : X / daily_limit` basé sur les clics « Demander »
  (`manual_submitted_at` du jour). C'est un indicateur, **jamais un blocage** : 13/12
  reste possible.

## 5. Checklist producteur

1. Écrire `priorities\<host>.json` en UTF-8, de préférence atomiquement.
2. Utiliser les URLs exactes du site (`https://www.example.com/.../`, slash final).
3. Renseigner `source` et `generated_at`.
4. Utiliser `groups` + `ordered: true/false` selon que le groupe est ordonné ou non.
5. Fixer `daily_limit` si la reco du jour diffère de 12 (ex. 10 ou 12).
6. Vérifier le JSON (JSON valide, `urls` = tableau) avant remplacement.
