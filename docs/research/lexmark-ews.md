# Lexmark — l'interface web intégrée (EWS)

Notes de terrain pour le support **Lexmark laser**, en particulier la
**CX510de**, la machine sur laquelle tout ce qui suit a été mesuré.

> Toutes les mesures ci-dessous ont été faites sur une CX510de en réseau
> (`192.168.0.48`), firmware de base `LW63.GM7.P639-0`, microcode
> `NH63.GM.N639`, série `752715946K7N8`, type de machine `7527-636`.
> Seules des requêtes **GET** ont été envoyées à l'EWS : aucune
> configuration n'a été modifiée.

---

## 1. Ce que la machine expose

| Canal | Port | Réponse | Exploité ? |
|---|---|---|---|
| PJL (raw TCP) | 9100 | `@PJL INFO ID` → `"Lexmark CX510de"` | oui, pour l'identification |
| SNMP | 161/udp | v1 **et** v2c, communauté `public` | non (Printer MIB vide) |
| EWS (HTTP) | 80 | pages HTML complètes | oui, pour les compteurs |
| EWS (HTTPS) | 443 | handshake TLS en échec | non |
| LPD / IPP | 515, 631 | présents | non |

### 1.1 Le PJL de Lexmark n'est pas normal

La plupart des imprimantes répondent à `@PJL INFO ID` avec un bloc
`MFG:…;MDL:…;CMD:…`. La CX510de répond avec le **nom du modèle seul, entre
guillemets** :

```
@PJL INFO ID
"Lexmark CX510de"
```

C'est une chaîne qui ne contient ni `MFG:` ni `MDL:` : un analyseur PJL
conventionnel la rejette, et l'imprimante devient **invisible** pour la
détection réseau. Le correctif est dans `prnreset/core/pjl.py`
(`_parse_bare_model`) : quand la réponse contient `@PJL INFO ID` et une
chaîne entre guillemets, elle est remontée sous la clé `MDL`.

C'est ce correctif qui fait apparaître la CX510de dans
`prnreset detect --network …`.

### 1.2 Le SNMP ne sert à rien ici

La machine répond en SNMP avec la communauté `public`, en **v1 comme en
v2c** :

```
sysDescr  1.3.6.1.2.1.1.1.0 = "Lexmark CX510de version NH63.GM.N639 kernel 3.0.0 All-N-1"
1.3.6.1.2.1.25.3.2.1.3.1    = "Lexmark CX510de 752715946K7N8 LW63.GM7.P639"
```

mais les tableaux de consommables sont vides :

* `1.3.6.1.2.1.43.10.2.1.4.1` (Printer MIB, RFC 3805) → **rien** ;
* `1.3.6.1.2.1.25.3.2.1` (Printer MIB, RFC 2790) → seulement des marqueurs
  d'appareil (« Nonvolatile RAM », « ARM 5261876 Rev », « USB Interface »,
  « Network Interface »), **pas de toner, pas de kit**.

Autrement dit : sur cette génération, **les compteurs vivent dans l'EWS**,
pas dans le MIB.

> Une note d'honnêteté sur la version SNMP : la mesure initiale concluait
> que « la machine ne répond qu'en v1 ». C'était **faux** — c'était le
> client SNMP du projet qui envoyait un numéro de version invalide (voir
> `docs/research/epson-counter-decoding.md`). Après correction, la CX510de
> répond en v1 **et** en v2c. Le Printer MIB, lui, reste vide dans les
> deux cas.

---

## 2. La page des fournitures

`GET /cgi-bin/dynamic/printer/SuppliesStatus.html` (5 949 octets) décrit
chaque consommable dans **trois tableaux** distincts.

### 2.1 Le tableau des jauges

Chaque ligne porte le nom de la pièce, une jauge dont le pourcentage est
dans l'attribut `title` des cellules, et parfois un état :

```html
<TR><TD WIDTH="30%" COLSPAN=2><B>Cartouche cyan</B></TD>
<TD width="25%">
  <TABLE borderColor=#000000 cellSpacing=0 width="100%" border=1><TBODY>
  <TR>
    <TD width="10%"  bgColor=#00ffff title=10%>&nbsp;</TD>
    <TD width="90%"  bgColor=#ffffff title=10%>&nbsp;</TD>
  </TR></TBODY></TABLE></TD>
  <TD width="5%"></TD><TD width="5%"></TD>
  <TD width="10%"><IMG SRC="/cgi-bin/dynamic/printer/images/stopicon.jpg"></TD>
  <TD>&nbsp;<B>Très bas, 135 pages restantes (estimation)</B></TD></TR>
```

Points importants :

* le pourcentage est dans **`title=`**, pas dans le texte : c'est la seule
  partie de la page qui soit indépendante de la langue ;
* la jauge est une **table imbriquée** dans une cellule, et son texte ne
  doit pas contaminer la cellule qui la contient ;
* l'estimation de pages restantes (« 135 pages restantes (estimation) »)
  n'apparaît que lorsqu'il y a quelque chose à signaler.

### 2.2 Le tableau « Autre »

Les pièces qui n'ont pas de jauge (kit de traitement d'image, bouteille de
récupération de toner) apparaissent dans un tableau séparé, avec un simple
« OK » dans une petite table imbriquée :

```html
<TR><TD WIDTH="30%"><P>&nbsp;Kit trait. image</P></TD>
<TD width="20%"><TABLE …><TBODY>
<TR><TD width="25%" align="center" bgColor=#009900><B>OK</B>&nbsp;</TD></TR>
</TBODY></TABLE></TD><TD COLSPAN=3>&nbsp;</TD></TR>
```

### 2.3 Le tableau de détail

Un dernier tableau donne, pour chaque pièce, quatre champs :

| Libellé (FR) | Libellé (EN) | Exemple |
|---|---|---|
| `Durée vie restante` | `Remaining life` | `~10%` |
| `Capacité cartouche` | `Cartridge capacity` | `Jusqu'à 2000 pages à environ 5 % de couverture` |
| `No de série` | `Serial number` | `CAP152331EB1` |
| `Type` | `Type` | `Original` |

### 2.4 État mesuré

| Pièce | Vie restante | État |
|---|---|---|
| Cartouche cyan | 10 % | Très bas, 135 pages restantes (estimation) |
| Cartouche magenta | 30 % | — |
| Cartouche jaune | 90 % | — |
| Cartouche noire | 40 % | — |
| Kit maintenance | 100 % | — |
| Kit trait. image | — | OK |
| Bouteille récup. toner | — | OK |

---

## 3. Pourquoi un parseur, et pas une expression régulière

Trois raisons, dans l'ordre d'importance :

1. **La page suit la langue de l'imprimante.** Une machine française dit
   « Cartouche noire », une machine anglaise dit « Black cartridge ». Le
   parseur reconnaît les deux et renvoie une **clé canonique**
   (`toner_black`), que le manifeste référence.
2. **Le balisage est ancien** : balises en majuscules, attributs sans
   guillemets, tables imbriquées servant de jauges. Un analyseur tolérant
   (`html.parser`, tables en lignes et cellules) lit la structure ; une
   expression régulière sur le texte plat perd l'association entre le nom
   d'une pièce et sa valeur.
3. **Les valeurs ne sont pas toutes des nombres.** « OK », « Très bas… »,
   « Jusqu'à 2000 pages à environ 5 % de couverture » et `CAP152331EB1`
   cohabitent. Le manifeste choisit, pour chaque compteur, le champ à
   remonter (`field: life_percent`, `field: status`, `field: serial`…).

Le module `prnreset/core/lexmark.py` fait le travail ; le manifeste
`resources/manifests/lexmark/cx510de.yaml` ne décrit que *ce qu'il faut
lire*, jamais *comment* le lire.

---

## 4. La réinitialisation : pas d'endpoint, une procédure

La CX510de **n'expose aucune page de maintenance** dans son EWS. Le menu
« Paramètres » ne contient que :

```
Paramètres par défaut → Paramètres généraux / Copie / Télécopie / Papier / … 
Configuration des alertes email
Mettre à jour le microcode
Gestion des interventions      ← « Aucune intervention actuellement »
App. Fichiers de configuration
```

* `Gestion des interventions`
  (`/cgi-bin/dynamic/printer/config/gen/interventions.html`) ne contient
  qu'un bouton **Redémarrer** ;
* `ConfigDyn.xml` → **404** (le fichier de configuration XML n'existe pas
  sur cette génération) ;
* les 92 URL de l'index « Liens et index » ont été parcourues : aucune ne
  parle de compteur, de fusion (« fuser »), de tambour ni de remise à zéro
  ;
* les seules occurrences de « reset » sont le bouton « Réinit. formulaire »
  et des pages de configuration sans rapport.

Le guide d'administration de l'EWS de Lexmark mentionne bien
*Settings → Device → Maintenance → Reset Maintenance Counter*, mais cette
page **n'existe pas** sur l'EWS de la CX510 : c'est la génération
d'EWS de 2011, pas celle de 2020.

La remise à zéro se fait donc **sur la machine**, dans le menu de
diagnostic :

1. ouvrir le capot avant,
2. maintenir **2 + 6** à la mise sous tension,
3. **Diagnostic → Configuration de l'imprimante → « Reset Fuser Cnt »**,
4. éteindre proprement l'appareil.

C'est la procédure décrite dans le manifeste, et c'est la seule chose que
le projet peut dire avec certitude : **elle n'est pas automatisée**. Le
compteur du kit de maintenance est relisible ensuite dans
`SuppliesStatus.html` (il repasse à 100 %), ce qui donne la relecture
nécessaire au modèle de sécurité — mais l'écriture, elle, reste à la
main.

---

## 5. Ce qui reste à faire

* **Écrire** n'est pas possible par le réseau sur cette génération : il
  n'y a pas d'endpoint. Le pilote `LexmarkDriver` a donc
  `supports_write = False` et ne propose aucun bouton de réinitialisation.
* Les **modèles plus récents** (EWS 2020 et suivantes) ont bien une page
  *Device → Maintenance* : c'est une cible naturelle pour la suite, et le
  parseur de page du module `lexmark.py` est réutilisable tel quel.
* D'autres **constructeurs** utilisent la même famille d'EWS (Brother,
  Dell, Xerox) : le même code de transport pourrait les couvrir, mais
  chaque page a son propre balisage et ses propres libellés.

---

## 6. Références

* [Embedded Web Server — Administrator's Guide](https://support.lexmark.com/content/dam/support/collateral/embedded-web-server/Lexmark_EmbeddedWebServer_AdminGuide_en.pdf)
  — décrit la page *Reset Maintenance Counter* des générations récentes.
* [Guide interactif CX510](https://support.lexmark.com/en_us/manuals-guides/online/CX510.html)
  — procédures de maintenance de la série.
* RFC 2790 / RFC 3805 — Printer MIB : consultés, vides sur cette machine.
