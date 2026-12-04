# eNetenv

Veille web géolocalisée sur le **Bénin**, indépendante de GIDAT-BJ (comme wood).

eNetenv collecte des **mentions** : « telle source a dit ou montré telle chose, sur tel lieu, à telle
date ». Ce n'est pas une vérité, c'est une **vérité horodatée et sourcée**. Il les classe, les localise,
leur donne un score, **ne supprime jamais rien**, et n'envoie à GIDAT que celles qui passent les filtres.

Il ne télécharge **aucun document, image ni vidéo** : seulement des titres, des dates, des liens et des
métadonnées publiques.

## Sources

| Source | Ce qui est lu | Réglage |
|---|---|---|
| **SIRAT** (sirat.bj) | titres, dates, liens des communiqués et actualités (API WordPress publique) | `sources.sirat` |
| **Médias béninois (RSS)** | titre, date, lien, résumé : Bénin Web TV, 24 Heures au Bénin, La Nouvelle Tribune, Matin Libre, Banouto, La Nation, ORTB | `sources.rss.flux` |
| **Google Actualités** | flux RSS, édition Bénin, 30 jours, ~20 requêtes (pluie, coupure, pont, incendie…) | `sources.gnews.requetes` |
| **GDELT** | presse du monde entier qui parle du Bénin (3 derniers jours) | `sources.gdelt.requetes` |
| **YouTube** | vidéos récentes, région Bénin (titre, chaîne, description, vignette en lien) | clé d'API gratuite : `enetenv config sources.youtube.cle <clé>` |
| **Ajout manuel** | n'importe quel lien : TikTok, Facebook, X… + note + lieu | `enetenv ajouter` |

Les réseaux sociaux (TikTok, Facebook, Instagram, X) ne sont **pas** lus automatiquement : leurs conditions
d'utilisation l'interdisent et ils n'ont pas d'accès public. On les ajoute à la main ; YouTube est le seul
réseau vidéo collecté automatiquement (API officielle).

Un flux en panne (site hors ligne, flux supprimé) est signalé dans le journal et n'arrête pas les autres.

## Thèmes (`enetenv themes`)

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
