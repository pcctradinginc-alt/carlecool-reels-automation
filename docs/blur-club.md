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
- **C** zwei bis drei lange Einstellungen mit kleinem Zoom auf dem Schlag

Ohne Vorgabe kommt die Variante, die am seltensten zu sehen war; Effekt und Farbwelt wechseln dann ebenfalls ab.
Eine von Hand gewählte Variante kommt genau so, wie sie in der Datei steht.

Die Songteile stammen aus der Analyse der freigegebenen Originale (Drops, Breaks). Sie sind gemessen und nicht
nach Gehör gesetzt; das genaue Projekttempo hat der Eigentümer noch nicht bestätigt.

## Bildwelten

| | Ballett | Tanz | Club | Lichtkunst |
|---|---|---|---|---|
| Übergang (`phase: start`) | 60 % | 20 % | 15 % | 5 % |
| Ziel (`phase: goal`) | 45 % | 35 % | 15 % | 5 % |

Das sind Richtwerte über viele Reels. Jedes Kapitel hat eigene Anteile, im Mittel ergeben sie die Tabelle.
Gestoppt wird ein Reel nur, wenn eine fremde Szene darin ist oder weniger als die Hälfte tanzende Körper zeigt.
Abweichungen über 15 Punkte stehen als `far_off` im Bericht.

- **Ballett:** nur Szenen mit der Freigabe `shared_ballet`; keine Paraden.
- **Tanz:** Hip-Hop, Straßentanz und dunkle Stepptanz-Szenen (mittlere Helligkeit ≤ 0,34). Aller Stepptanz zählt
  als ein Originalvideo, also höchstens eine Szene je Reel.
- **Club:** keine DJ-Pulte, Festivals oder Konzertbühnen.
- **Lichtkunst:** Reflexe, Neon, Projektionen.

**Wiederholungen** werden je Originalvideo gezählt: höchstens eine Szene je Film und Reel, danach fünf Tage Pause
für den ganzen Film. Nur wenn sonst zu wenige Filme übrig wären, kommt der am längsten nicht gezeigte zurück.

Das erste Bild gehört einem tanzenden Körper, der Höhepunkt einer scharfen Tanzszene.

## Farbe: Signature Look B

Ein Master-Look für alle Kapitel, Stärke 45 %. Er steht mit seiner Palette in `data/blur-club.json` → `look`; Kapitel und
Farbwelten dürfen nur Farben aus dieser Palette nennen, sonst bricht `blur_club.check` ab.

| Gruppe | Farben |
|---|---|
| Urban Base | Charcoal `#191A20`, Dark Lavender `#3F3A5C`, Concrete Grey `#5D6670`, Silver Grey `#A6A4AA`, Soft White `#DAD5D2` |
| Cover Pastel | Lavender `#C0B5D9`, Dusty Pink `#F1ADAA`, Pastel Green `#C4DCAE`, Pastel Blue `#8FDCFF`, Soft Yellow `#ECD89F` |
| Electronic Accents | Electric Lavender `#B48CFF`, Acid Green `#C8F25C`, Electric Pink `#FF5FB0`, Mint `#7FF0C8` |

- **In allen Kapiteln gleich:** Kontrastkurve (Charcoal bis Soft White), kühle Schatten in Dark Lavender, entsättigte
  Mitteltöne in Concrete Grey, feines Korn, sehr leichte Halation nur an den hellsten Lichtern.
- **Je Kapitel verschieden:** nur Lichtfarbe und elektronischer Akzent.
- **Angleichung:** Vorher rücken Belichtung, Farbstich und Sättigung jeder Szene ein Stück zur gemeinsamen Mitte. Haut und
  farbiges Licht werden an den Originalfarben erkannt; Haut behält ihren Ton.
- **Gewichtung** 40 % Urban Raw, 40 % Cover Pastel, 20 % Electronic Accents: gezählt über die Reels, nicht im einzelnen Bild.

Messung an 13 Szenen: Die Farbstärke streute im Original um ±9,2, jetzt um ±2,6 bis 3,5; der Farbton der Schatten statt um
±7,0 nur noch um ±2,0. Die Texte für [0x] und [ff] fehlten in der Vorgabe; dort gilt weiter das freigegebene Konzept
(Acid Concrete, Peach Afterglow).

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

## Drei Vorschläge am Tag

Steht die Repository-Variable `CARLECOOL_ACTIVE_PROJECT` auf `blur_club`, gehört jeder Tag der EP: drei Reels um 05:17,
12:17 und 20:47 (`data/rotation.json` → `blur_club.slots`), eines je Kapitel; die Kapitel rücken jeden Tag eine Uhrzeit
weiter. Alles andere ruht und geht mit `regular` unverändert weiter: [Projektmodus](project-mode.md).

## Schnitt und Bewegung getrennt messen

`sync-v4-pairs.yml` mit `set: blur_club` erzeugt alle neun Reels zweimal, mit Sync V4 aus und an, aus denselben Clips,
demselben Song und Songteil. Der Bericht zählt Schnitte und Bewegungen getrennt. Videos gehen nur ins private Archiv.

### Ergebnis vom 31. Dezember (neun Paare, Lauf 52949116220)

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

## Bewusst noch nicht gebaut (P2)

Fischauge, Prisma, Lo-Fi-Look und ein Farbbericht über alle Reels: erst nach der persönlichen Bewertung.
