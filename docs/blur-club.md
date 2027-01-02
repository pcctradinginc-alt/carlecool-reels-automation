# BLUR CLUB — die EP als Reel-Reihe

Leitsatz: **Grace against chaos.** Tanzende Körper in einer rohen Untergrundwelt; Pastell taucht nur als Licht
auf, wie eine Erinnerung. Diamond Visuals führt Regie (Profil 3.5.0), es gibt keine zweite Produktionslinie.
Stand: 31. Dezember 2026, nach Freigabe des Audits durch den Eigentümer.

Alle Werte stehen in [`data/blur-club.json`](../data/blur-club.json) und nirgends sonst. Der Code dazu ist
`carlecool/blur_club.py`; Farbe `grading.zone_grade`, Effekte `sampling.carry`, Tagesplan `rotation.blur_club_day`.

## Kapitel und Varianten

| Kapitel | Song | Idee | Farbe |
|---|---|---|---|
| `[00]` INITIALIZATION | 2461963971 | Unschärfe → Bewegung → Klarheit | Dirty Lavender |
| `[0x]` SYSTEM OVERLOAD | 2461963977 | Spannung → Explosion → Ekstase | Acid Concrete |
| `[ff]` AFTERGLOW | 2461963974 | Nachhall → Erinnerung → Auflösung | Peach Afterglow |

Der Song bestimmt das Kapitel. Je Kapitel gibt es drei Varianten mit einem festen Songteil und genau **einer** Idee:

- **A** nur der Schnitt, kein Effekt
- **B** ein tragender Effekt
- **C** vier lange Einstellungen mit kleinem Zoom auf dem Schlag

Ohne Vorgabe kommt die Variante, die am seltensten zu sehen war; Effekt und Farbwelt wechseln dann ebenfalls ab.
Eine von Hand gewählte Variante kommt genau so, wie sie in der Datei steht.

Die Songteile stammen aus der Analyse der freigegebenen Originale (Drops, Breaks). Sie sind gemessen und nicht
nach Gehör gesetzt; das genaue Projekttempo hat der Eigentümer noch nicht bestätigt.

**Länge (Vorgabe des Eigentümers, 2. Januar): 20 bis 30 Sekunden, sauber im Loop.** Ein Reel hat deshalb immer ganze
Viertakt-Phrasen: 12 Takte (20,4 bis 20,6 s) oder 16 Takte (27,2 bis 27,4 s); andere Werte lehnt `blur_club.check` ab. Eingestellt
sind überall 12 Takte. Davor waren es 8 (13,7 s), bei [ff] B 6. 16 Takte sind je Variante eine Zahl in der Datei, brauchen aber mehr
verschiedene Clips, als ein Reel heute bekommt, und würden die Schnitte langsamer machen als im Kapitel vorgesehen. Zwei Songteile sind
dafür umgezogen: [0x] C von 98,52 auf 88,32 s (sonst liefe es in das stille Ende des Songs) und [ff] B von 104,40 auf 86,91 s (sonst über
das Songende hinaus).

## Kunst-Schnitte

Zwei bis vier Bilder aus einem Design-Video des Archivs liegen je etwa eine halbe Sekunde (0,28 bis 0,65 s, zusammen höchstens 2 s) über
dem fertigen Film (`art_cuts.py`, Werte unter `art`). Sie sind Schmuck und keine Szene:

- **Zuletzt, wie das Cover am Ende.** Schnitt, Bewegungen auf dem Takt und Loop werden ohne sie geplant, gerendert und geprüft und sind mit
  und ohne sie gleich. In den Bildanteilen zählen sie nicht mit.
- **Auf der Musik:** Anfang auf einem Schnitt mit hörbarem Akzent, Ende auf einem der nächsten oder, wo
  länger keiner zu hören ist, auf dem nächsten Taktschlag; die stärksten Akzente zuerst, mindestens 3 s Abstand. Der Rückschnitt zählt in der Pflichtprüfung `cuts` als eigener Schnitt.
- **Nie** in den ersten 2 s, auf der stärksten Szene, in einem Break, auf einem Effekt oder Lichtschein, über einer Bewegung auf dem Takt,
  unter dem Cover oder an der Loop-Naht. Nie in Variante C. Ist für weniger als zwei Platz, kommt keiner; die Mail nennt es.
- **Ein Stil je Reel:** alle aus einem Design-Video, jedes Mal das am längsten nicht gezeigte, in den Farben des Kapitels. Gewählt werden
  klare, kontrastreiche Bilder ohne lesbare Schrift, möglichst kein Motiv doppelt.
- **Rechte und Creator** wie bei jedem anderen Clip: Freigabe im Archiv, Nachweis im Reel, Nennung in der Caption.

Aus: `"on": false`. Neue Design-Videos kommen dazu, indem ihre Aufnahme unter `recordings` steht (`CEC-ART-` gilt für alle dieser Reihe).

## Bildwelten

| | Ballett | Tanz | Club | Lichtkunst |
|---|---|---|---|---|
| Übergang (`phase: start`) | 60 % | 20 % | 15 % | 5 % |
| Ziel (`phase: goal`) | 45 % | 35 % | 15 % | 5 % |

Das sind Richtwerte über viele Reels. Jedes Kapitel hat eigene Anteile, im Mittel ergeben sie die Tabelle.
Gestoppt wird ein Reel nur, wenn eine fremde Szene darin ist oder weniger als die Hälfte tanzende Körper zeigt.
Abweichungen über 15 Punkte stehen als `far_off` im Bericht.

**Ausgleich über mehrere Reels** (Vorgabe vom 31. Dezember: Ballett soll insgesamt überwiegen). Jedes Reel, das zur Freigabe
kommt, hinterlässt im Verlauf, wie viel Zeit jede Bildwelt hatte (`worlds` in `data/preview-history.json`). Das nächste
schaut auf die letzten neun Vorschläge, also drei Tage, und holt nach, was fehlt (`blur_club.behind`, `made_up`):

- **Anteile:** Eine Welt im Rückstand bekommt mehr, eine im Vorsprung weniger, im Verhältnis zum Abstand. Kein Anteil
  verschiebt sich in einem Reel um mehr als etwa 20 Punkte oder unter die Hälfte dessen, was das Kapitel will.
- **Eröffnung:** Liegt Ballett oder Tanz mehr als ein Zehntel Reel zurück, eröffnet diese Welt. Der erste Clip schließt wegen des
  Loops auch das Reel und füllt ein Fünftel bis die Hälfte davon. In den neun Demo-Reels war das neunmal Street Dance, weil
  der lebhafteste Clip gewinnt. Deshalb lag Ballett bei 47 % statt 60 %; an Material fehlte es nicht.

Es bleibt ein Richtwert: Kein Reel wird deswegen gestoppt, und ein einzelnes [0x]-Reel nur mit Tanz bleibt erlaubt. Private
Tests zählen nicht mit. Von Hand gewählte Varianten, Vergleiche und Tests mit bestimmten Aufnahmen bleiben, wie sie sind.

- **Ballett:** nur Szenen mit der Freigabe `shared_ballet`; keine Paraden.
- **Tanz:** Hip-Hop, Straßentanz und dunkle Stepptanz-Szenen (mittlere Helligkeit ≤ 0,34). Aller Stepptanz zählt
  als ein Originalvideo, also höchstens eine Szene je Reel.
- **Club:** keine DJ-Pulte, Festivals oder Konzertbühnen.
- **Lichtkunst:** Reflexe, Neon, Projektionen.

**Wiederholungen** werden je Originalvideo gezählt: höchstens eine Szene je Film und Reel, danach fünf Tage Pause
für den ganzen Film. Nur wenn sonst zu wenige Filme übrig wären, kommt der am längsten nicht gezeigte zurück.

Das erste Bild gehört einem tanzenden Körper, der Höhepunkt einer scharfen Tanzszene.

## Farbe: Signature Look B, gemessen am Originalcover

Das Cover der EP ist die verbindliche Farbreferenz (Vorgabe vom 31. Dezember). Es liegt verkleinert als
[`data/blur-club-cover.jpg`](../data/blur-club-cover.jpg) im Repository; die Prüfsumme des Originals `BLUR 1.png` steht in
`data/blur-club.json` → `look.cover`. Die Palette darunter ist aus dem Bild gemessen, nicht geschätzt
(`grading.cover_colours`): Jeder Bildpunkt gehört zur nächstgelegenen der nach Augenmaß genannten Farben (CIE Lab), der
Median der Fläche ist der Farbwert. Ein Test misst das bei jedem Lauf nach (Abweichung unter ΔE 2).

| Gruppe | Farbe | gemessen | nach Augenmaß | Anteil am Grund |
|---|---|---|---|---|
| Hintergrund | Dream Lavender | `#C7BCDB` | `#B5B4D6` | 20 % |
| | Soft Lilac | `#D5B2D2` | `#C9A6CF` | 20 % |
| | Bubblegum Pink | `#F1A8CC` | `#F4A4CD` | 20 % |
| | Cloud Blue | `#C5CAD9` | `#BCCDD6` | 11 % |
| Lichtüberlagerung | Peach Pink | `#F0B8B6` | `#FFB8BA` | 22 % |
| | Light Yellow | `#F1DBA3` | `#FCE79E` | 8 % |
| Typografie | Signature Green | `#7ED957` | `#82D64E` | Schriftzug „blur" |
| | Pastel Lime | `#CFEEB5` | `#D0EDAE` | die „1" |
| Urban Raw | Charcoal, Dark Lavender, Concrete, Silver, Soft White | `#191A20` `#3F3A5C` `#5D6670` `#A6A4AA` `#DAD5D2` | unverändert | nicht vom Cover |

**Eine Palette, drei Gewichtungen.** Auf dem Cover liegen die Farben als Kette nebeneinander: Cloud Blue, Dream Lavender, Soft
Lilac, Bubblegum Pink, Peach Pink, Light Yellow. In den Lichtern fließen sie genauso ineinander, vom dunkelsten zum hellsten
Licht. Ein Kapitel legt nur fest, wie viel Raum jede Farbe bekommt (`palette.lights`) und in welcher Richtung es die Kette
durchläuft; einen Sprung lässt `blur_club.check` nicht zu.

| Kapitel | Dominant | Sekundär | Akzent |
|---|---|---|---|
| `[00]` Dirty Lavender | Lavendel, Cloud Blue, Lilac | Bubblegum Pink | Signature Green, 70 % |
| `[0x]` Acid Concrete | Beton und tiefe Schatten | Bubblegum Pink, Lavendel | Signature Green, 100 % |
| `[ff]` Peach Afterglow | Peach, Pink, Lichtgelb | Lavendel | Pastel Lime, 50 % |

- **In allen Kapiteln gleich:** Stärke 45 %, Kontrastkurve, kühle Schatten, entsättigte Mitteltöne, Korn, Halation und die
  Angleichung der Szenen untereinander. Kein Licht wird farbiger als auf dem Cover, ein neutrales Grau bleibt grau.
- **Farbiges Licht** nimmt die nächste Farbe des Covers an: Rot wird Pink, Orange wird Pfirsich. Grünes Licht bekommt das Grün
  der Typografie. Es wird nichts grün, was es nicht schon war; deshalb kommt das Grün wieder, aber nicht in jeder Szene.
- **Erkennungszeichen:** Die kleine Zeile am Anfang steht im Signature Green, voll deckend und einen halben Pixel kräftiger
  als sonst (gleiche Schrift). Vorher kam im fertigen Video nur `#73AF5A` statt `#7ED957` an, jetzt `#7CD258`.
- **Lichtleck:** ein schwacher Schein in den Lichtfarben des Covers auf jeder fünften Einstellung, nie an der Naht des Loops.
- **Bildauswahl:** Silhouetten, Dunst, Schatten und verwischte Bewegung zählen beim Kapitel als passender Ort.
- **Haut** wird an den Originalfarben erkannt und behält ihren Ton.
- **Gewichtung** 40 % Urban Raw, 40 % Cover Pastel, 20 % Electronic Accents: gezählt über die Reels, nicht im einzelnen Bild.

## Der tragende Effekt

Höchstens einer je Reel, nie neben einem anderen. Er hängt am Drop des Songteils und wird am fertigen Bild
nachgemessen. Steht im Songteil kein Drop, entfällt er, und der Bericht sagt warum.

| Effekt | Was passiert | Prüfung |
|---|---|---|
| `blur_to_sharp` | Ab bis zu zwei Takten vor dem Drop wird das Bild scharf, genau auf dem Drop ist es klar | Schärfe am Anfang und am Ende gegen den Originalclip |
| `motion_echo` | Nach einem klaren Akzent hängen die letzten Bewegungen im Bild wie ein Hall | Anteil der älteren Bilder |
| `double_exposure` | Eine zweite Welt scheint durch eine ruhige Einstellung, blendet ein und wieder aus | Beide Bilder müssen zu finden sein |

Blur-to-Sharp ist das Markenzeichen, aber nicht in jedem Reel: Es wechselt sich in allen Kapiteln mit einem zweiten
Effekt ab, und nur Variante B trägt überhaupt einen.

**Warum das Echo erst hinter dem Akzent beginnt:** Lag es über der ganzen Einstellung, war nur 1 von 19 Bewegungen
noch auf ihrem Schlag messbar. Beginnt es drei Bilder nach dem Akzent und schwillt über acht Bilder an, sind es 15
von 19 (ohne Echo 14). Bewegungen, die ein Effekt verdeckt, zählen nicht als synchron und stehen unter `dropped`.

## Loop, Ton und Bewegung

- **Loop zuerst:** Vor der Clip-Auswahl steht fest, wie lang erste und letzte Einstellung zusammen sein dürfen. Beide kommen aus
  **einem** Clip, ohne Schnitt darin, sodass die Bewegung über den Neustart weiterläuft. Kein Überblenden, kein Rückwärtslauf.
- **Songtempo** wird über alle Akzente des Songs auf die Hundertstel genau gemessen (`song_markers.steady_grid`). Ein ganzer
  Takt mehr oder weniger bleibt so auch am Ende des Reels genau auf dem Raster.
- **Ton:** nur der Song, ein einziger fester Pegel für den ganzen Teil (`media.loop_gain`), kein Limiter und keine
  Dynamikregelung. Obergrenze −1 dBTP; hebt der Encoder eine Spitze darüber, wird einmal leiser neu exportiert.
- **Bewegung:** Schläge, Landungen, Stopps, Starts und Richtungswechsel kommen auf hörbare Akzente. Geht das nicht, zeigt die
  Einstellung ein ruhiges Stück des Clips. Jede gerenderte Einstellung wird nachgemessen. Wie streng das ist, steht je
  Kapitel unter `movement`: [0x] am strengsten, [00] und [ff] lassen der Choreografie mehr Raum.

## Pflichtprüfung vor der Mail

Jedes fertige Reel muss alle Punkte erfüllen. Was sich nicht messen lässt, gilt als nicht erfüllt.

| Punkt | Bedingung | Reparatur |
|---|---|---|
| `text` | keine Schrift und keine App-Symbole, vier Lesungen je Sekunde über jede ganze Einstellung (`social_ui.finished`) | einmal ohne die betroffenen Clips |
| `sound` | kein Clipping, höchstens −1 dBTP, keine Lücke, Ton und Bild gleich lang | der Renderer korrigiert selbst |
| `cuts` | mindestens 90 % der sichtbaren Schnitte höchstens 80 ms neben einem Akzent | einmal eine andere Anordnung |
| `loop` | zweimal hintereinander abgespielt: Takt, Pegel, Knacken, Schnitt, Licht | einmal eine andere Anordnung |
| `creators` | in der Caption genau die bestätigten Creator der gezeigten Clips, keine Szene mit offenen Rechten | – |
| `project` | Song und Thema gehören zum aktiven Projekt | – |

Springt das Bild am Loop, eröffnet die Reparatur mit einem anderen Clip, wo es einen gibt: Derselbe Clip käme zum selben
Ergebnis (31. Dezember: eine Aufnahme, in der jedes achte Bild doppelt ist).

Es gibt höchstens **einen** Reparaturversuch. Scheitert auch er, wird das Reel verworfen; der Grund steht im Protokoll. Die
künstlerische Bewertung ist davon getrennt und bleibt beim Eigentümer, ebenso die Freigabe.

**Was als Schrift zählt:** Zeilen, die über mindestens die halbe Einstellung auf derselben Höhe stehen, auch wechselnde
Untertitel; dazu Wörter, Uhrzeit, Zahlen und die Symbolspalte einer App sowie @Namen. Schrift, die sich mit der Szene bewegt
(ein bedrucktes Shirt), zählt nicht. Steht die Kamera still und hängt ein Schild im Bild, wird im Zweifel verworfen. Die eigene
Zeile am Anfang ist bis zu ihrem geplanten Ende ausgenommen. Gelesener Text wird nicht gespeichert.

**Geprüft an echten Aufnahmen (31. Dezember).**

| Material | Ergebnis |
|---|---|
| 10 Bildschirmaufnahmen aus Instagram, 1180 × 2556, mit wechselnden Captions, bewegten Tänzern und verschiedenen Oberflächen | alle 10 Rohaufnahmen gestoppt |
| automatischer Zuschnitt derselben Aufnahmen | 7 sauber, 1 gestoppt (Hinweiszeile der App im Bild), 1 abgelehnt (Bewegung abgeschnitten), 1 nicht als App erkannt und deshalb nicht verwendet |
| 21 weitere Aufnahmen (CEC-SKB-017, CEC-HIP-056 bis 075), erster Import | 20 Schnitte aus 15 Aufnahmen; in dreien blieb ein Rest der App (059, 067, 075), 4 nicht als App erkannt, 2 abgelehnt (Bewegung abgeschnitten) |
| dieselben sieben Problemfälle mit der Erkennung nach Form | 058, 059, 062, 063 und 075 sauber; 067 wird wegen heller Flächen am Rand weiter gestoppt, 056 ist zu klein und bleibt draußen |
| Schild „Mit Edits erstellt“ (`social_ui.badges`) | in beiden Aufnahmen gefunden, die es haben; 0 Fehlalarme in 105 anderen Videos |
| 34 saubere Videos ohne App (Lieferung vom 31. Dezember) | alle 48 gelesenen Schnitte bestehen |
| 86 echte Schnitte, dazu dieselben mit gezeichneter Knopfspalte | 0 Fehlalarme, 82 von 86 Spalten gefunden (drei der vier verfehlten vor hellem Grund) |

Acht dieser Aufnahmen (CEC-BAL-071 bis 078) lagen seit Dezember mit Schnitten **samt App-Oberfläche** im Archiv. Die EP nimmt
von ihnen nur noch saubere Schnitte (`blur_club.WITH_APP`). Grenze: Ein eingebranntes Bildlogo ohne lesbare Schrift wird
nicht erkannt.

**Zwei Loop-Messungen.** Die ältere (`musical loop`) vergleicht nur den letzten klaren Schlag mit dem ersten und erwartet ganze
Schläge dazwischen. Bei synkopierten Rhythmen meldet sie auch für rechnerisch exakte Loops 100 bis 210 ms. Sie steht
unverändert im Bericht; für die Pflichtprüfung zählt das zweimal abgespielte Reel (`validation.played_twice`).

## Sicherheit

- Szenen mit mehr als zwei Blitzen pro Sekunde werden geglättet oder weggelassen.
- Das **fertige Reel** wird noch einmal gemessen: mehr als drei Blitze pro Sekunde (WCAG 2.3.1) → keine Mail.
- Kein Blitzschnitt, keine Schwarz-Weiß-Reels, keine Schlusstafel. Am Anfang stehen klein Künstler und Kapitel.
- Rechte-, Einwilligungs-, Qualitäts- und Freigabeprüfungen sind unverändert.

## Von Hand starten

Workflow „make and review Reel“: `mode: dry-run`, `style: diamond_visuals`, `theme: blur_club`,
`song: <Track-ID>`, `variant: A | B | C`. Es kommt eine private Test-Mail ohne Freigabeknopf und ohne Eintrag in den
laufenden Tests. Aus einem anderen Branch als `main` ist nur dieser Weg erlaubt.

**Test nur mit bestimmten Aufnahmen:** Feld `footage`, zum Beispiel `CEC-HIP-056:075`. Das Reel besteht dann ausschließlich aus
Szenen dieser Aufnahmen; die Bildwelten richten sich nach dem, was sie zeigen. In der Caption stehen
`#ballet` und `#streetdance` nur, wenn beides zu sehen ist (`hashtags_shown`). Alle Rechte- und Pflichtprüfungen gelten weiter.
Geplante Reels kennen das Feld nicht.

**Ein gelungenes Testvideo zur Freigabe schicken:** Feld `approve_run` mit der Run-ID des Tests. Es entsteht kein neues Reel,
sondern genau diese Datei kommt mit Freigabeknopf. Sie wird dreifach erkannt: am Verlauf auf `main`, an der Test-Mail im
Postfach des Owners und an ihrem SHA-256. Danach geht sie durch dieselbe Prüfliste wie jedes Reel (`carlecool/promote.py`).
Kam der Test aus einem anderen Branch, den Workflow zuerst dort starten: Er legt nur eine private Kopie ab. Die Freigabe kommt
erst von `main`, sobald der Code des Tests dort ist, und je Datei nur einmal.

## Drei Vorschläge am Tag

Steht die Repository-Variable `CARLECOOL_ACTIVE_PROJECT` auf `blur_club`, gehört jeder Tag der EP: drei Reels um 05:17,
12:17 und 20:47 (`data/rotation.json` → `blur_club.slots`), eines je Kapitel; die Kapitel rücken jeden Tag eine Uhrzeit
weiter. Alles andere ruht und geht mit `regular` unverändert weiter: [Projektmodus](project-mode.md).

## Cover am Ende: im Wechsel (Test)

Auftrag vom 1. Januar: Jeder Song endet abwechselnd einmal **mit Cover** und einmal **ohne**; ausgewertet wird, wenn die
Promotion der EP vorbei ist (`carlecool/ending_test.py`).

- **Mit Cover:** die letzten 2,6 s zeigen das Cover des Songs mit Künstler und Titel, wie in den Reels vor der EP. Auf dem
  letzten Bild ist es wieder weg, der Loop bleibt also, wie er ist. **Ohne Cover** läuft der Film in seinen Anfang.
- **Wechsel je Song:** dran ist die Fassung, die dieser Song seltener hatte, sonst die andere als beim letzten Mal. Die
  Reels vor dem Test hatten kein Cover und zählen so. Ein verworfenes Reel verbraucht seinen Platz nicht, private Testläufe
  zählen nicht, eine Überarbeitung behält ihr Ende.
- **Sonst kein Unterschied:** Der Schnitt wird am Film allein geprüft, das Cover kommt erst danach darüber. Im Vergleich
  derselben Reels (drei Kapitel, lokal) war der Schnitt mit und ohne Cover gleich. Bewegungen unter dem Cover sieht niemand,
  sie werden nicht gemessen.
- **Pflichtprüfung:** Schrift auf dem Cover und seine Titelzeilen gelten nicht als Text im Film, alles daneben schon.
- **Auswertung** (`data/performance-model.json` → `ending_test`, täglich im Bericht): mittlere Sehdauer auf TikTok an Tag 2,
  innerhalb jedes Songs verglichen und dann gemittelt; daneben Anteil bis zum Ende und Reaktionen je 100 Aufrufe. Posts unter
  50 Aufrufen zählen nicht. Ein Ergebnis wird erst ab 12 gemessenen Posts je Fassung genannt.
- **Grenze:** In den 124 TikTok-Posts bis zum 1. Januar lag die mittlere Sehdauer bei 1,9 s, nur rund 1 % sahen das Ende.
  Ein Cover in den letzten Sekunden kann die Sehdauer deshalb kaum bewegen; „kein klarer Unterschied“ ist wahrscheinlich.
- **Abschalten:** `end_cover` in `data/blur-club.json` auf `never` (immer ohne) oder `always` (immer mit) setzen.

## Schnitt und Bewegung getrennt messen

`sync-v4-pairs.yml` mit `set: blur_club` erzeugt alle neun Reels zweimal, mit Sync V4 aus und an, aus denselben Clips,
demselben Song und Songteil. Der Bericht zählt Schnitte und Bewegungen getrennt. Videos gehen nur ins private Archiv.

Mit `again: <Nummer>` entstehen die Reels eines früheren Vergleichs noch einmal aus genau denselben Clips. „Aus“ ist dann die
frühere Fassung, „an“ die heutige; der Bericht sagt je Reel, ob der Schnitt gleich blieb. So lässt sich ein neuer Look fair
vergleichen.

Mit `mail: <Nummer> <Reel> …` (zum Beispiel `12 02-00-B 05-0x-B 07-ff-A`) wird nichts erzeugt: Der Workflow schickt dem
Eigentümer die genannten neuen Fassungen eines fertigen Vergleichs, je Reel eine private Mail mit Übersicht (Cover, vorher,
nachher). Ein Freigabeknopf ist nicht dabei.

### Vor den Pflichtprüfungen (31. Dezember, neun Paare, Lauf 52949116220)

| | V4 aus | V4 an |
|---|---|---|
| **Schnitte** auf einem hörbaren Akzent (±80 ms) | 65 % | 90 % |
| Schnitte im fertigen Bild gefunden | 82 % | 94 % |
| Mittlerer Fehler der Schnitte | 24 ms | 14 ms |
| **Bewegungen** geplant / im Reel gemessen | 6 / 3 | 10 / 9 |
| davon auf dem Akzent (±80 ms) | 67 % | 100 % (Median 21 ms) |
| Reels ohne geplante Bewegung | 5 | 3 |
| Alle sichtbaren Bewegungen auf einem Akzent (Zufall: 46 %) | 54 % | 46 % |
| Drop: Abstand des Bildes | nicht messbar | −20 bis +12 ms |
| Reels, die alle Ziele erreichen | 0 | 3 |

**Lesart.** Die Schnitte sind klar genauer, und die geplanten Bewegungen sitzen. Eine unabhängige Messung über zwei von
drei anderen Verfahren bestätigt die Schnitte (32 und 34 von 41, Zufall 20); das dritte sieht keinen Vorteil (22 von 41).

**Nicht erreicht.**
- Nur zehn Bewegungen in neun Reels sind geplant. Alle übrigen sichtbaren Bewegungen liegen nicht besser als Zufall.
- [ff] A, B und C haben keine geplante Bewegung: Im hellen, ruhigen Material fehlen deutliche Impulse.
- Sechs der neun Reels schließen musikalisch nicht nahtlos (Abstand 57 bis 380 ms zum Takt).
- Reels der Form C bestehen oft aus nur zwei oder drei Einstellungen.
- [ff] C: Die Prüfung meldet übersteuerten Ton, mit und ohne V4.

### Mit Pflichtprüfungen (31. Dezember, neun Paare)

| | vorher (52949116220) | erster Lauf (52975363564) | zweiter Lauf (52981684339) | Palette vom Cover (52990289013) |
|---|---|---|---|---|
| Reels, die alle Pflichtpunkte erfüllen | nicht geprüft | 5 von 9 | 9 von 9 | **9 von 9** |
| Schnitte ±80 ms | 90 % | 93 % | 100 % | **100 %** |
| Mittlerer Fehler der Schnitte | 14 ms | 11,6 ms | 8,2 ms | **8,2 ms** |
| Sichtbare Bewegungen auf einem Akzent (Zufall 46 bis 47 %) | 46 % | 82 % (18 von 22) | 95 % (21 von 22) | **92 %** (23 von 25) |
| Übersteuerter Ton | 1 von 9 | 0 | 0 | **0** (höchste Spitze −1,2 dBTP) |
| Zweimal abgespielt ohne Bruch | nicht geprüft | 9 von 9 | 9 von 9 | **9 von 9** (Taktfehler 5 bis 31 ms) |
| Reels mit Schrift oder App im Bild | nicht geprüft | 1 (verworfen) | 0, eines davon nach seiner einen Reparatur | **0**, ohne Reparatur |

Damit jeder Schnitt sitzt, entfällt ein Schnitt, unter dem kein Akzent zu hören ist; Clips mit Schrift fallen schon vor dem
Schnitt heraus. Die Maßstäbe sind dieselben geblieben.

Der letzte Lauf hat die neun Reels aus denselben Clips noch einmal erzeugt, nur mit der Palette vom Cover. Identisch geschnitten
sind davon vier (02, 03, 05, 08); bei den anderen fünf hat V4 das gefärbte Bild neu vermessen und einzelne Ausschnitte
verschoben. Anteil des Bildes in einer Farbe des Covers, alte gegen neue Palette: [00] B 10 → 12 %, [0x] B 20 → 16 % (vorher fast
nur umgefärbtes Gelbgrün, jetzt Lavendel, Cloud Blue und Rosa), [ff] B 9 → 15 %. Der Look bleibt mit 45 % Stärke bewusst dezent.

**Weiter schwach.** Die 92 % stehen auf nur 25 messbaren Bewegungen in neun Reels, [ff] A hat nur eine. Die ältere Loop-Messung
meldet bei sechs Reels weiter 83 bis 204 ms (siehe „Zwei Loop-Messungen“).

## Bewusst noch nicht gebaut (P2)

Fischauge, Prisma, Lo-Fi-Look und ein Farbbericht über alle Reels: erst nach der persönlichen Bewertung.
