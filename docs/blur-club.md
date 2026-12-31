# BLUR CLUB — die EP als Reel-Reihe

Leitsatz: **Grace against chaos.** Tanzende Körper in einer rohen Untergrundwelt; Pastell taucht nur als Licht
auf, wie eine Erinnerung. Diamond Visuals führt Regie (Profil 3.5.0), es gibt keine zweite Produktionslinie.
Stand: 31. Dezember 2026, nach Freigabe des Audits durch den Eigentümer.

Alle Werte stehen in [`data/blur-club.json`](../data/blur-club.json) und nirgends sonst. Der Code dazu ist
`carlecool/blur_club.py`; Farbe `grading.zone_grade`, Effekte `sampling.carry`, Programm `rotation.blur_club_day`.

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

## Farbe in Zonen

40 % Urban Raw, 40 % Cover Pastel, 20 % Neon-Pastell, gezählt über die Reels. Statt einer Tönung über das ganze
Bild behandelt `zone_grade` jede Zone für sich:

- **Haut** behält ihre Farbe, **Schwarz** bleibt schwarz, mittlere Töne werden roh und entsättigt.
- **Lichter** tragen die Farbe des Kapitels, voll nur im Höhepunkt und in jeder dritten Szene.
- **Farbiges Licht** (Clublampen, Neon) wechselt zur nächsten Neonfarbe des Kapitels.
- **Tageslicht:** halbe Tönung; farbige Dinge wie ein gelbes Trikot behalten ihren Ton.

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

## Sicherheit

- Szenen mit mehr als zwei Blitzen pro Sekunde werden geglättet oder weggelassen.
- Das **fertige Reel** wird noch einmal gemessen: mehr als drei Blitze pro Sekunde (WCAG 2.3.1) → keine Mail.
- Kein Blitzschnitt, keine Schwarz-Weiß-Reels, keine Schlusstafel. Am Anfang stehen klein Künstler und Kapitel.
- Rechte-, Einwilligungs-, Qualitäts- und Freigabeprüfungen sind unverändert.

## Von Hand starten

Workflow „make and review Reel“: `mode: dry-run`, `style: diamond_visuals`, `theme: blur_club`,
`song: <Track-ID>`, `variant: A | B | C`. Es kommt eine private Test-Mail ohne Freigabeknopf und ohne Eintrag in den
laufenden Tests. Aus einem anderen Branch als `main` ist nur dieser Weg erlaubt.

## Drei Vorschläge am Tag (vorbereitet, ausgeschaltet)

`data/rotation.json` → `blur_club.from` ist `null`. Mit einem Datum gehört ab diesem Tag alles der EP: drei Reels um
05:17, 12:17 und 20:47, eines je Kapitel; die Kapitel rücken jeden Tag eine Uhrzeit weiter. Rotation, Sportplatz,
Ein-Szenen-Test und Eröffnungstest ruhen so lange und gehen danach unverändert weiter.

**Eingeschaltet wird das erst, wenn der Eigentümer die neun Test-Reels bewertet und die Pause freigegeben hat.**
Zurück geht es mit `null`.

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
