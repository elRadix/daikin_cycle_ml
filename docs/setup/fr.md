# Installer Daikin Cycle ML

Du capteur ESPAltherma aux premiers chiffres utiles. Le reste de la
documentation est en anglais ; l'intégration, les cartes et les alertes
existent aussi en français.

🇬🇧 [English](../GETTING_STARTED.md) · 🇳🇱 [Nederlands](nl.md) · 🇫🇷 Français

## Sommaire

- [1. Ce qu'il faut](#1-ce-quil-faut)
- [2. Installation](#2-installation)
- [3. L'assistant de configuration](#3-lassistant-de-configuration)
- [4. La première heure](#4-la-première-heure)
- [5. Les cartes](#5-les-cartes)
- [6. Aide](#6-aide)

## 1. Ce qu'il faut

- **Home Assistant** 2026.9 ou plus récent, avec la **Marketplace** (HACS avant Home Assistant 2026.11) ;
- **ESPAltherma** qui lit votre pompe à chaleur : le capteur unique
  classique (v1, en général `sensor.althermasensors` avec toutes les valeurs
  en attributs) ou les entités séparées d'ESPAltherma v2
  (`sensor.espaltherma_*`) ;
- **ou** le [pont MQTT P1/P2](https://github.com/Arnold-n/P1P2MQTT) sur le
  bus P1/P2, sans ESPAltherma : voir [Pont MQTT P1/P2](#pont-mqtt-p1p2)
  (le tableau ci-dessous ne concerne qu'ESPAltherma).

Les fichiers de définition d'ESPAltherma sont des modèles : la plupart des
valeurs sont en commentaire. Activez au moins celles-ci, puis redémarrez la
carte ESP :

| Valeur | Utilisée pour |
|---|---|
| `Operation Mode`, `I/U operation mode` | Chauffage, rafraîchissement, eau chaude |
| `Defrost Operation` | Dégivrages |
| `Leaving water temp. after BUH (R2T)` | Température de départ (R1T avant l'appoint est lue d'abord si elle existe) |
| `Inlet water temp.(R4T)` | Retour, ΔT, chaleur produite |
| `Outdoor air temp.(R1T)` | Température extérieure |
| `Flow sensor (l/min)` | Chaleur produite |
| `Water pump operation`, `BUH Step1`, `BUH Step2`, `LW setpoint (main)` | Pompe, appoint électrique, consigne (pas nécessaires à la détection des cycles) |

Conseillées : `INV frequency (rps)` (vitesse du compresseur),
`Leaving water temp. before BUH (R1T)`, `3way valve(On:DHW_Off:Space)` (inutile
sans ballon) et `DHW tank temp. (R5T)`. Les noms varient selon le modèle et
le firmware ; l'intégration connaît toutes les variantes. Vérifiez ce que
publie votre capteur dans **Outils de développement → États**.

## 2. Installation

1. **Paramètres → Marketplace →** cherchez **Daikin Cycle ML** → **Télécharger**.
   Introuvable ? Ajoutez d'abord `https://github.com/elRadix/daikin_cycle_ml`
   comme dépôt personnalisé (catégorie *Intégration*).
2. **Redémarrez Home Assistant.**
3. **Paramètres → Appareils et services → Ajouter une intégration →
   Daikin Cycle ML.**

## 3. L'assistant de configuration

Touchez une capture pour l'écran complet.

| 1. Famille de modèle | 2. Capteur et modèle | 3. Vérification |
|---|---|---|
| [![Famille de modèle](../images/setup/fr/thumb-01-family.png)](../images/setup/fr/01-family.png) | [![Capteur et modèle](../images/setup/fr/thumb-02-model.png)](../images/setup/fr/02-model.png) | [![Vérification des valeurs](../images/setup/fr/thumb-03-attributes.png)](../images/setup/fr/03-attributes.png) |

1. **Famille de modèle.** Choisissez la famille de votre groupe extérieur,
   ou **saisissez une référence connue** : l'unité intérieure
   (`EHBX08EF6V`), le groupe extérieur (`ERGA06EAV3`), les deux, ou famille
   et puissance (`ERGA06`). Si l'unité intérieure est vendue avec plusieurs
   groupes extérieurs, l'écran suivant ne propose que ceux-là. Vide = profil
   de base. Le type de source est détecté pour vous.
2. **Capteur et modèle.** Le capteur ESPAltherma, votre modèle exact (la
   liste nomme les unités intérieures associées) et le mode de
   correspondance. Choisissez *Manuel* seulement si votre firmware utilise
   des noms que l'intégration ne connaît pas.
3. **Vérification des valeurs.** Ce qui a été trouvé et ce qui manque. Une
   valeur manquante revient plus tard comme réparation ; seules les valeurs
   nécessaires à la détection des cycles bloquent l'installation.

| 4. Détection des cycles | 5. Cycles courts | 6. Seuils de qualité |
|---|---|---|
| [![Détection des cycles](../images/setup/fr/thumb-04-cycle.png)](../images/setup/fr/04-cycle.png) | [![Cycles courts](../images/setup/fr/thumb-05-pendulum.png)](../images/setup/fr/05-pendulum.png) | [![Seuils de qualité](../images/setup/fr/thumb-06-quality.png)](../images/setup/fr/06-quality.png) |

4. **Détection des cycles.** À partir de quelle vitesse le compresseur
   compte comme en marche (3 tr/s par défaut), un capteur de puissance et un
   capteur de température intérieure facultatifs.
5. **Cycles courts.** Ce qu'est une marche courte (20 min) ou un arrêt
   court (5 min), et à partir de combien de cycles par jour ou de cycles
   d'eau chaude par heure une alerte part.
6. **Seuils de qualité.** Ce qu'est une bonne marche, un bon ΔT et un bon
   arrêt pour la note de qualité (0-100) de chaque cycle.

| 7. Notifications | 8. Confirmation | 9. Terminé |
|---|---|---|
| [![Notifications](../images/setup/fr/thumb-07-notifications.png)](../images/setup/fr/07-notifications.png) | [![Confirmation](../images/setup/fr/thumb-08-confirm.png)](../images/setup/fr/08-confirm.png) | [![Terminé](../images/setup/fr/thumb-09-done.png)](../images/setup/fr/09-done.png) |

7. **Notifications.** Notifications dans la barre latérale, une entité de
   notification facultative (par exemple un bot Telegram ou l'application
   mobile) et des heures calmes.
8. **Confirmation** et **9. terminé.** L'appareil affiche votre modèle ;
   choisissez une pièce si vous voulez.

Les valeurs par défaut conviennent à la plupart des installations : ajustez
après une semaine de données. Plus tard : **Paramètres → Appareils et
services → Daikin Cycle ML → Configurer**. Chaque écran et chaque option :
[Configuration](../CONFIGURATION.md) (en anglais).

### Pont MQTT P1/P2

Avec le pont MQTT P1/P2 d'Arnold Niessen (sans ESPAltherma) :

1. Sur le premier écran, choisissez la famille du groupe extérieur, ou
   saisissez la référence de la plaque (ex. `EDLA04E2V3`) puis choisissez
   **Add custom item** en dessous (la ligne `+`). Choisissez la source
   **Pont MQTT P1/P2**. Si un pont est trouvé et pas d'ESPAltherma, elle est
   déjà sélectionnée. *Modèle signalé par ESPAltherma* reste `—` : le pont
   ne signale pas le modèle.
2. L'écran suivant montre quelle entité du pont contient quelle valeur,
   rempli d'après les noms, avec la valeur actuelle. Vérifiez, modifiez si
   besoin et laissez un champ vide si votre unité n'a pas cet élément
   (refroidissement, appoint, ballon, chaudière gaz).
3. Puis le modèle exact (une référence saisie est déjà sélectionnée), sans
   capteur ESPAltherma. Modèle absent : voir
   [Your model is not listed](../MODEL_COMPATIBILITY.md#your-model-is-not-listed) (en anglais).
4. L'assistant continue ensuite comme ci-dessus.

**Modifier des réglages via le pont** ([#603](https://github.com/elRadix/daikin_cycle_ml/issues/603)) : modifier les réglages sur
site (aussi la loi d'eau 1-00..1-03) et le mode silencieux fonctionne sur
les hybrides split, peut-être sur les hybrides monobloc EJHA04*, et pas
sur la plupart ou tous les modèles tout électriques. Le décalage de
température d'eau fonctionne partout. Le pont ne signale pas une
modification ignorée : les blueprints n'écrivent les réglages sur site et
le mode silencieux que sur les unités qui les acceptent. Choisissez le bon
modèle : le pont ne signale pas le modèle.

![Étape pont MQTT P1/P2](../images/setup/fr/11-p1p2-map.png)

Activez les compteurs du pont (`switch.<préfixe>_bridge_counter_request_function`)
pour recevoir aussi les compteurs d'énergie et les réglages sur site. Tout
sur le pont : [P1/P2 MQTT bridge](../P1P2.md) (en anglais).

## 4. La première heure

**En une minute :**

- `sensor.daikin_cycle_ml_fraicheur_de_la_source` sous 30 s ;
- `binary_sensor.daikin_cycle_ml_source_muette` et
  `binary_sensor.daikin_cycle_ml_valeurs_manquantes` sur arrêt.

**En une heure :** l'état du cycle passe de `idle` à `running` avec le
compresseur, et le nombre de cycles du jour compte le premier cycle
terminé.

**Rien ne se passe ?** Le compresseur tourne-t-il vraiment (puissance
thermique au-dessus de 0) ? La vitesse dépasse-t-elle le seuil
(Configurer → Appareil) ? La source est-elle fraîche et complète
(ci-dessus) ? Plus : [Troubleshooting](../TROUBLESHOOTING.md) (en anglais).

Les identifiants d'entité suivent la langue de Home Assistant ; cherchez
par la fin de l'identifiant si un exemple ne correspond pas.

**Énergie.** Configurer → Énergie montre ce que Daikin Cycle ML a trouvé
seul : solaire, prix (aussi dynamiques, comme Nord Pool), batterie, gaz, la
pointe quart-horaire P1 et le volume du ballon d'après le code du modèle.
Modifiez seulement ce qui est faux
([Configuration §4.9](../CONFIGURATION.md#49-energy), en anglais).

**Consommation d'eau chaude.** Avec un ballon sur R5T, le capteur
`dhw_usage` mesure chaque puisage (chute de la température du ballon), les
pertes à l'arrêt et la température la plus haute que la pompe à chaleur
atteint sans résistance. R5T est à mi-hauteur : ce sont des estimations
([Entities](../ENTITIES.md#hot-water-usage), en anglais).

**Économies.** Le capteur `savings` compare chaque jour clôturé à votre
propre référence figée : ce que la pompe à chaleur d'alors aurait consommé
par le même temps pour la même chaleur et la même eau chaude. Un chiffre
n'apparaît qu'après 7 jours jugés et une différence mesurable. Pour
recommencer : l'action `daikin_cycle_ml.reset_savings_baseline`
([Reports §9](../REPORTS.md#9-savings), en anglais). L'onglet **Économies**
de la carte Rapports le montre par jour, semaine, mois ou saison, avec le
total cumulé et le meilleur et le plus faible jour.
Home Assistant conserve pendant des années les totaux `savings_total`,
`avoided_cost_total`, `heat_cost_total` et `green_energy_total` : ajoutez-les
à un graphique de statistiques ou au tableau de bord Énergie
([Entities](../ENTITIES.md#totals-for-long-term-statistics), en anglais).

**Plan du jour.** Le capteur `plan` montre la journée heure par heure : ce
qui a été mesuré (température extérieure, cycles du compresseur,
température du ballon), puis la prévision et le plan (prix de
l'électricité avec les heures bon marché et chères, production solaire,
courbe prévue du ballon). Les actions sont un réchauffage de l'eau chaude
avancé à l'heure la moins chère et des heures de préchauffe ou de roue
libre, chacune avec l'économie attendue (calculée, pas mesurée). Rien
n'est commuté ([Entities](../ENTITIES.md#plan), en anglais). Dans la
carte Planificateur, **⚙ Réglages** montre les données d'énergie : prix
d'achat, prix de réinjection, prévision solaire et ballon, chacun avec sa
source (tableau de bord Énergie, une intégration de prix comme Nord Pool,
le code du modèle ou votre propre réglage), avec des liens vers les
réglages du tableau de bord Énergie et vers Configurer → Énergie.

**Prêt et rétrospective.** Avant d'activer un blueprint, le capteur
`control` montre pour chaque blueprint ce qui est prêt (`readiness`, par
exemple 3 sur 4) et ce qu'il aurait fait sur vos 30 derniers jours
(`backtest` : kWh économisés, nombre de modifications, heures froides)
([Blueprints](../BLUEPRINTS.md#ready-and-backtest), en anglais).

**Conseil d'abord.** Chaque blueprint a un réglage *Mode*. En *Advise
only*, il ne change rien à la pompe à chaleur : il indique ce qu'il
ferait, quand, pourquoi et l'effet attendu, et la carte Efficiency
l'affiche sous Control → Advice. La synchronisation de courbe peut, en
*Propose only*, montrer d'abord les points qu'elle changerait (ancien →
nouveau). En *Ask*, le conseil arrive en notification avec **Appliquer**
et **Ignorer** ; après Appliquer, le blueprint fait exactement cette
étape. Un résumé quotidien des conseils s'active dans Configurer →
Notifications ([Blueprints](../BLUEPRINTS.md#advice-first), en anglais).

## 5. Les cartes

Trois cartes fournies par l'intégration elle-même, sans cartes frontend
**Ajouter une carte → cherchez *Daikin*** → Daily summary,
Efficiency ou Performance. Elles suivent la langue de Home Assistant
(français compris) et le mode sombre. Après une mise à jour, actualisez le
navigateur une fois (`Ctrl`+`Shift`+`R` ; dans l'application : tirer vers
le bas). [Aperçu des cartes](../../dashboard/README.md) (en anglais).

**Prévisions météo.** La prévision de chauffage (cartes Logement,
Efficiency et Rapports) est bien meilleure avec des prévisions météo ;
sans elles, les cartes les demandent. Installez l'intégration gratuite
[Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local) (sans
compte ni clé API, nuages par heure), ajoutez-la pour votre zone *Maison*
et choisissez son entité `weather.*` dans Configurer → Profil du logement →
*Prévisions météo*.

## 6. Aide

- En bas de chaque carte : **Diagnostic pour un rapport de bug →
  Télécharger** ou **Copier** ; joignez le fichier à une
  [issue](https://github.com/elRadix/daikin_cycle_ml/issues/new/choose).
- Questions : [discussions](https://github.com/elRadix/daikin_cycle_ml/discussions).
- [FAQ](../FAQ.md) (en anglais).
