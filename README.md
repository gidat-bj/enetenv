# eNetenv

Veille web géolocalisée sur le **Bénin**, indépendante de GIDAT-BJ (comme wood).

eNetenv collecte des **mentions** : « telle source a dit ou montré telle chose, sur tel lieu, à telle
date ». Ce n'est pas une vérité, c'est une **vérité horodatée et sourcée**. Il les classe, les localise,
leur donne un score, **ne supprime jamais rien**, et n'envoie à GIDAT que celles qui passent les filtres.

Il ne télécharge **aucun document, image ni vidéo** : seulement des titres, des dates, des liens et des
métadonnées publiques.

## Catégories, requêtes et filtres (configurables dans le tableau de bord)

```
Catégorie  « Inondations Grand Nokoué »   thèmes donnés, couleur, fréquence, active / en pause
 └─ Requête « Google Actualités : pluie »  une SOURCE + ses paramètres + des FILTRES (tous doivent être vrais)
```

**Sources (connecteurs)** — chacune avec son formulaire, sans code :

| Source | Ce qu'elle lit |
|---|---|
| Google Actualités | flux RSS de recherche ; édition au choix (Bénin, France, Côte d'Ivoire…) |
| GDELT | presse du monde entier (filtrable par pays de la source) |
| Flux RSS / Atom | un ou plusieurs flux de n'importe quel site |
| Site WordPress | articles, pages et PDF publiés par un site WordPress (ex. sirat.bj) |
| YouTube | vidéos récentes (clé d'API à renseigner dans Réglages > Secrets) |
| API JSON (générique) | n'importe quelle API JSON : adresse avec `{q}` (mots des filtres) et `{secret:nom}`, en-têtes, chemin de la liste et de chaque champ (`data.items`, `source.name`…) |
| Index des robots | les pages explorées par tes robots Bénin / Monde (voir plus bas) |
| Ajout manuel | n'importe quel lien (TikTok, Facebook, X…) |

**Filtres** — traduits pour la source quand elle les comprend (`"…"`, `OR`, `-`, `site:`, `intitle:`, `when:` pour
Google ; `domain:`, `sourcelang:` pour GDELT), appliqués localement sinon :
tous ces mots · phrase exacte · au moins un de (OU) · aucun de ces mots · dans le titre · sites (ou tous) ·
sites exclus · période · langue · requête libre · expression régulière (à trouver / à exclure) ·
contient une donnée (numéro de téléphone, numéro vert, n° de communiqué, route, PK, distance, montant,
pourcentage, date, heure, e-mail, lien, nombre de personnes, durée) · lieu béninois obligatoire.

**Tester** : dans l'éditeur, le bouton « Tester » lance la requête sans rien enregistrer et montre, article par
article, ce qui serait gardé ou écarté (et pourquoi), les thèmes, le lieu et les données repérées.
Chaque requête affiche ensuite ses statistiques : mentions trouvées, sur 7 jours, validées, part « utile ».

Les **données extraites** (numéros, montants, routes…) sont gardées avec chaque mention, en local ; elles ne
sont pas envoyées à GIDAT.

Une catégorie peut donner ses propres **thèmes** (y compris des thèmes personnalisés : `marches`, `ecoles`…)
aux mentions dont le thème n'est pas reconnu automatiquement.

Rien n'est supprimé : une catégorie ou une requête archivée cesse de tourner, ses mentions restent.
À la première installation (ou lors du passage à la 0.3), les sources des versions précédentes sont reprises
comme catégories de départ : Officiel (SIRAT), Presse béninoise, Google Actualités, Presse mondiale, Vidéos.

## Robots d'exploration : ton propre index du web (page Robots)

Un moteur de recherche n'est qu'un index construit par des robots. eNetenv en construit un petit, sur ton PC :

- **Robot Bénin** (prioritaire) : part des sites de départ (médias, institutions…) et ne suit que les sites en
  `.bj` et ceux que tu autorises.
- **Robot Monde** (en pause par défaut) : suit aussi les liens vers d'autres sites, avec une profondeur et un
  nombre de pages par site limités. Ajoute-lui tes propres adresses de départ.
- Politesse : **robots.txt respecté** (un site qui interdit les robots — LinkedIn, Facebook… — n'est pas
  visité), 1 page par seconde et par site au plus, vitesse globale réglable (30 pages/min par défaut).
- De chaque page : titre, date, extrait du texte, liens ; les PDF sont notés (titre = texte du lien).
  Les pages d'accueil et de liste sont revisitées toutes les 6 h pour repérer les nouveautés.
- Recherche plein texte (sans souci d'accents) : directement dans la page Robots, ou en continu avec une
  requête dont la source est **« Index des robots »** (ensuite, seules les pages nouvelles ou modifiées remontent).

## Thèmes, lieux et score modifiables

- **Thèmes** (page Thèmes) : chaque thème de base peut être modifié (mots-clés ou expression régulière),
  désactivé ou rétabli ; tu peux créer tes propres thèmes. Mots-clés : séparés par des virgules, sans souci
  d'accents ; `inond*` = n'importe quelle fin. Champ « ET aussi » pour un thème composé (un pont ET effondré).
- **Lieux** (page Lieux) : ton répertoire passe avant OpenStreetMap. Ajoute un carrefour, un pont, un
  marché avec ses coordonnées et ses autres noms ; ou « Corrige » un lieu qu'OpenStreetMap a mal placé.
- **Score** (Réglages) : tous les poids (base par type de source, liste blanche, précision du lieu, appuis,
  contradictions, distance « même lieu », fenêtres de temps) se règlent ; enregistrer réévalue ce qui n'est
  pas encore envoyé.
- **Secrets** (Réglages) : clé YouTube et secrets nommés pour les API JSON, stockés à part et jamais réaffichés.

## Sauvegardes (local + plusieurs R2)

- Une **phrase secrète** (Sauvegardes) chiffre chaque sauvegarde (AES-256-GCM). Sans elle, pas de sauvegarde ;
  **perdue, aucune restauration possible** : à noter ailleurs que sur le PC.
- Une **copie locale** est toujours faite (les 3 dernières), même sans R2.
- **Destinations R2** (ou tout stockage compatible S3) : chacune a une **priorité** et une **limite** (« considérer
  plein à », ex. 9,5 Go). Les morceaux (32 Mo) remplissent la destination prioritaire qui a de la place et
  répond, puis **débordent** sur la suivante ; une destination injoignable est **sautée** (bascule).
  Option **copies** : chaque morceau sur 2 destinations ou plus.
- Le **manifeste** est écrit sur toutes les destinations : la restauration fonctionne même si l'une est perdue.
- **Rétention** : les N dernières sauvegardes sont gardées sur les R2. Sauvegarde automatique toutes les N heures.
- **Restauration** : depuis le tableau de bord ou `enetenv restaurer <id>`. L'ancienne base est gardée à côté.
  Sur un nouveau PC : réinstaller, ressaisir la phrase et les clés des destinations, lister, restaurer.
- Non sauvegardés (à ressaisir) : secrets (clés d'API, clés R2, phrase) et clé SSH d'envoi.

```
enetenv sauvegarder        # maintenant (administrateur)
enetenv sauvegardes        # liste (local + R2)
enetenv restaurer <id>
```

## Thèmes de base (`enetenv themes`)

inondation · meteo (pluie, orage, vent) · chaleur · erosion · **degat_infrastructure** (un pont, une route, un
bâtiment… ET effondré, détruit, fissuré…) · electricite (coupure, poteau, transformateur) · eau · telecom ·
incendie · accident · circulation · travaux_routiers · peage · assainissement · dechets · environnement ·
sante_publique · agriculture · urbanisme · transport. Une mention peut en avoir plusieurs.
Les avis administratifs (AMI, appels d'offres, recrutements) sont gardés mais jamais envoyés.

## Les sources se confrontent

Chaque mention reçoit un **état** : `annonce`, `en_cours`, `termine` (achevé, rétabli, rouvert), `incident`
(coupure, effondrement, inondation…) ou `dementi` (« faux », « infox », « rumeur »…).
Deux mentions de **médias différents**, à moins de 1,5 km, avec un thème commun, sont reliées :

| Relation | Quand | Effet |
|---|---|---|
| **appuie** | même état (ou compatible), à 30 jours (7 pour un incident) | + 0,2 au score (+ 0,1 à partir de deux médias) |
| **contredit** | l'une dément l'autre, ou elles affirment l'impossible au même moment (« rouvert » puis « fermé » 2 jours après) | − 0,3 (− 0,1 si la source qui contredit est moins fiable) |
| **suit** | même sujet qui évolue : annonce → en cours → terminé ; incident → rétabli | aucun : c'est la frise d'avancement |

Un même média sous deux adresses (beninwebtv.com / .bj) ne s'appuie jamais lui-même.
Une mention **déjà envoyée** qui reçoit un appui ou une contradiction repart vers GIDAT (mise à jour) ;
si elle devient **contestée** (ou si tu la rejettes), GIDAT reçoit son **retrait** et la masque.

## Installation sur Windows

1. Sur GitHub, onglet **Releases** : télécharger `eNetenv-vX.Y.Z-windows.zip` et le décompresser.
2. Ouvrir **PowerShell en administrateur** dans ce dossier, puis :
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\installer.ps1
   ```
3. Le script demande l'adresse du serveur GIDAT, crée la clé d'envoi et affiche **la ligne à ajouter
   sur le serveur** (`command="/usr/local/bin/gidat ingest-enetenv"…`) : cette clé ne peut que déposer
   des mentions, rien d'autre.

Ensuite :
- le **service** « eNetenv » démarre avec Windows (démarrage différé) et se relance s'il s'arrête ;
  il collecte toutes les 6 heures (`services.msc` pour le voir) ;
- l'**icône « e »** en bas à droite : verte = actif, orange = collecte en cours, rouge = arrêté ou erreur.
  Clic : tableau de bord ; clic droit : collecter, envoyer à GIDAT, dossier des données, journal ;
- le **tableau de bord** : http://127.0.0.1:8766 (local uniquement).

**Mise à jour** : `enetenv update` (ou clic droit sur l'icône → « Mettre à jour »). eNetenv télécharge
la dernière version publiée, vérifie son empreinte SHA-256, puis Windows demande l'autorisation
d'installer : on approuve, et l'installateur fait le reste (données, réglages et clé gardés).
Dépôt **privé** : GitHub ne laisse pas télécharger les versions sans identification. Créer un jeton
« fine-grained » en lecture seule (Settings → Developer settings → Fine-grained tokens ; dépôt
`gidat-bj/enetenv` ; permission *Contents : Read-only*), puis, en administrateur :
`enetenv config github_token <jeton>`.
Le service vérifie chaque jour s'il existe une nouvelle version et le signale (icône, tableau de bord,
`enetenv etat`) ; il ne s'installe jamais tout seul.
Désinstallation : `C:\Program Files\eNetenv\desinstaller.ps1` (ajouter `-SupprimerDonnees` pour tout effacer).

Windows Defender ou SmartScreen peuvent avertir au premier lancement : les programmes ne sont pas signés.

## Commandes

```
enetenv etat                        état du service et compteurs
enetenv collecte [--envoi]          collecte maintenant (et envoie)
enetenv liste [--statut valide] [-n 50]
enetenv voir 12                     détail d'une mention (score, raison, appuis, contradictions, suite)
enetenv themes                      liste des thèmes
enetenv ajouter <lien> --lieu "carrefour Vèdoko" --note "avancement du chantier" --date 2026-11-28
enetenv ajouter <lien tiktok> --lieu Godomey --theme meteo --note "forte pluie, rues inondées"
enetenv lieu 12 "pont de Kpédékpo"  fixe le lieu ("" = revenir à l'automatique)
enetenv statut 12 valide|rejete|auto
enetenv source                      liste des sites et de leur classement
enetenv source exemple.bj noire     liste noire (blanche, neutre)
enetenv envoyer                     envoie les mentions validées à GIDAT
enetenv config                      réglages ; ex. enetenv config intervalle_minutes 180
enetenv config push_auto true       envoi automatique après chaque collecte
enetenv journal                     dernières lignes du journal
enetenv ouvrir                      ouvre le tableau de bord
enetenv update                      installe la dernière version (demande l'autorisation Windows)
```

Les réglages qui écrivent (`config`, `cle`) demandent un terminal **administrateur** ; les autres
commandes passent par le service.

## Fichiers

`C:\ProgramData\eNetenv\` : `enetenv.db` (base SQLite), `config.json`, `logs\`, `exports\` (envois en
attente, puis `envoyes\`), `ssh\` (clé d'envoi, réservée au système).

## Envoi à GIDAT

Comme wood : un export JSONL (`{"t":"meta","producteur":"enetenv",…}` puis une ligne par mention
validée) envoyé par `ssh <hôte> ingest-enetenv < export`. Un envoi raté reste en attente et repart au
suivant. Une mention renvoyée ne crée pas de doublon côté GIDAT (UUID unique) ; si on corrige son lieu
ou son statut ici, elle repart et GIDAT la met à jour.

## Développement

```
python -m unittest discover -s tests      # tests hors ligne
ENETENV_DATA=/tmp/enetenv python -m enetenv service
```
Le build Windows (PyInstaller + WinSW) est fait par GitHub Actions à chaque push sur `main`
(artefact dans l'onglet Actions). Pour publier une version dans Releases : changer `VERSION` dans
`enetenv/__init__.py` ; la version `vX.Y.Z` est créée automatiquement au push suivant.

## Respect des sources

- OpenStreetMap / Nominatim : 1 requête par seconde au plus, logiciel identifié, résultats gardés en
  cache (renseigner `enetenv config contact <e-mail>` est recommandé par leur charte).
- Pas de texte intégral d'article : titre, lien, date, nom du site.
- Pas de données sur des personnes : on cartographie des infrastructures et des faits, pas des gens.
