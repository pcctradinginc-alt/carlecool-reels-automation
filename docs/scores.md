# Bewertungen: welche entscheiden, welche nur berichten

Stand 27. Dezember 2026, nach dem unabhängigen Audit. Zuständig ist genau ein Modul: `carlecool/score_audit.py`.
Es läuft alle vier Stunden mit dem Performance-Workflow und schreibt `data/score-audit.json`. Von Hand:
`python -m carlecool.score_audit`.

**Kurz:** Keine Bewertung ist belegt. Von selbst entscheidet deshalb keine mehr. Zwei unbelegte Werte wirken bei
Stock trotzdem weiter und drei beim Privatarchiv, weil deine Ablehnungsgründe sie verlangen (siehe „Was bewusst
weiter entscheidet“). Das ist zurzeit bei allen sechs Regisseuren der Fall.

## Die Regel

Eine Bewertung darf eine kreative Entscheidung nur beeinflussen, wenn sie **belegt** ist, und zwar für
Stockmaterial und für das private Archiv **getrennt**:

1. Es zählen nur Werte mit der heutigen Definition. Ein Reel ist eine Beobachtung.
2. Das ältere Drittel muss in die richtige Richtung zeigen. Bestätigt wird auf den neueren zwei Dritteln
   (mindestens 40 Reels, davon je 10 gute und 10 schlechte), die beim Finden nicht dabei waren.
3. Die Untergrenze des Intervalls muss über 0,5 (Zufall) liegen, auch nach Korrektur dafür, dass viele
   Bewertungen gleichzeitig und dieselben wachsenden Daten immer wieder geprüft werden. In 750 Simulationen mit
   reinem Zufall und 31 Prüfungen nacheinander galt eine Bewertung 3-mal irgendwann als belegt (0,4 %). Eine
   deutlich richtige (69 %) wurde in 60 von 60 Fällen erkannt, meist nach 112 Reels.
4. Der Bericht darf höchstens 14 Tage alt sein. Fällt der Workflow länger aus, ist nichts mehr belegt.

Sonst wird sie weiter gemessen und gespeichert, entscheidet aber nichts. Besteht sie die Prüfung später,
wirkt sie von selbst wieder, und nur für das Material, für das sie belegt ist. Fällt sie wieder durch, hört
sie auf zu wirken. „Irreführend“ heißt: in beiden Teilen in die falsche Richtung, korrigiert für die Zahl der
Bewertungen. Dafür reicht weniger Strenge als für einen Beleg, denn eine Warnung lässt nur etwas weg.

**Prüfungen sind davon ausgenommen:** Qualitätsgrenze des Regisseurs, deine Grenze für Pixabay und Coverr und die
Mindestqualität der Bibliothek rechnen immer mit dem strengeren Wert, also mit dem Abzug für gelernte Schwächen
und mit `moment`. Nur beim Ordnen der Clips fallen beide weg.

## Ergebnis auf den heutigen Daten

„Richtig“ ist die Wahrscheinlichkeit, dass ein von dir veröffentlichtes Reel höher bewertet war als ein
verworfenes. 50 % ist Münzwurf. In Klammern das 90-%-Intervall.

### Reels

| Bewertung | Stock: Reels (gut + schlecht) | richtig | Urteil | Privat: Reels | richtig | Urteil |
|---|---|---|---|---|---|---|
| Schnittfolge (`coherence`) | 46 + 35 | 62 % (51–72) | nicht belegt | 5 + 10 | 78 % (40–100) | zu wenig Daten |
| Bildqualität (`quality`) | 46 + 35 | 52 % (41–62) | nicht belegt | 5 + 10 | 60 % (34–86) | zu wenig Daten |
| Wechsel der Einstellungsgrößen (`variety`) | 46 + 35 | 45 % (35–55) | nicht belegt | 5 + 10 | 48 % (25–70) | zu wenig Daten |
| keine doppelten Clips (`distinct`) | 46 + 35 | 59 % (49–69) | nicht belegt | 5 + 10 | 63 % (34–89) | zu wenig Daten |
| keine doppelten Motive (`fresh`) | 46 + 35 | 43 % (35–51) | nicht belegt | 5 + 10 | 38 % (17–60) | zu wenig Daten |
| menschliche Momente (`moment`) | 46 + 35 | 55 % (45–65) | nicht belegt | 5 + 10 | 88 % (72–100) | zu wenig Daten |
| Qualität des ersten Clips (`opening`) | 23 + 7 | 60 % (41–77) | zu wenig Daten | 0 + 0 | – | zu wenig Daten |
| erstes Bild, gemessen (`first_frame`) | 23 + 28 | 43 % (29–56) | zu wenig Daten | 5 + 10 | 39 % (16–65) | zu wenig Daten |
| Nähe zu Referenzbildern (`reference`) | 9 + 1 | – | zu wenig Daten | 0 + 0 | – | zu wenig Daten |
| Clip-Wertung des Regisseurs (neu, ohne `moment`) (`clip_fit`) | 0 + 0 | – | zu wenig Daten | 0 + 0 | – | zu wenig Daten |
| Szenenfunktion (neu) (`functions`) | 0 + 0 | – | zu wenig Daten | 0 + 0 | – | zu wenig Daten |
| Summe mit festen Gewichten (neu) (`storyboard`) | 0 + 0 | – | zu wenig Daten | 0 + 0 | – | zu wenig Daten |
| Visual Critic (`critic`) | 100 + 65 | 55 % (48–62) | nicht belegt | 5 + 10 | 78 % (52–96) | zu wenig Daten |

### Clips: welche hast du ausgetauscht?

Verglichen werden nur Clips desselben Reels, also bei gleichem Regisseur, Thema und Song.

| Bewertung | ausgetauschte Clips (Stock) | behaltener Clip höher | Urteil |
|---|---|---|---|
| menschliche Momente (`moment`) | 45 in 25 Reels | 30 % (22–39) | **irreführend** |
| Bildqualität (`quality`) | 51 in 27 Reels | 46 % (39–52) | nicht belegt |
| Nähe zu Referenzbildern (`ref_score`) | 32 in 12 Reels | 57 % (46–65) | zu wenig Daten |
| Clip-Wertung des Regisseurs (`director_fit`) | 10 in 8 Reels | 52 % (37–71) | zu wenig Daten |
| gelernte Schwächen (`learned_traits`) | 51 in 27 Reels | 47 % (40–54) | nicht belegt |

**Keine einzige Bewertung ist belegt.** Am nächsten dran ist die Schnittfolge (`coherence`). Der Wert für „menschliche
Momente“ (`moment`) zeigt bei Stockclips verlässlich in die falsche Richtung: Der Clip, den du behalten hast,
hatte in nur 3 von 10 Vergleichen den höheren Wert, in der älteren wie in der neueren Hälfte.
Für das private Archiv gibt es erst 15 entschiedene Reels und drei Reels mit ausgetauschten Szenen (465, 487,
504). Deren Messwerte wurden damals nicht mitgespeichert, sie zählen deshalb nicht. Ab jetzt werden bei jedem
Austausch sechs Zahlen je Szene aufgehoben, ohne Titel und ohne Datei. Dort lässt sich noch nichts sagen, auch
nichts Gutes.

## Alle kreativen Bewertungen und ihre Wirkung

„Rückweg“ heißt: Besteht der Wert die Prüfung, wirkt er von selbst wieder.

### Von der Prüfung gesteuert

| Bewertung | Wo | Wirkung bis 27. Dezember | Wirkung jetzt | Rückweg |
|---|---|---|---|---|
| `coherence` | `critic.plan_score` | Teil der Wahl zwischen drei Schnittfassungen | **wirkt**, wenn dein Ablehnungsgrund „passt nicht zusammen“ oder „falsches Bild“ aktiv ist. Sonst nur Bericht | ja |
| `first_frame` | `opening.candidate_score` | 20 % derselben Wahl | **wirkt**, wenn „schwacher Einstieg“ aktiv ist. Sonst nur Bericht. Als Schutz (die Bewegungskorrektur darf den Einstieg nicht verschlechtern) unverändert | ja |
| `moment` (Mittel der Fassung) | `critic.plan_score` | Teil derselben Wahl | Privat: **wirkt**, wenn „zu wenig Emotion“ oder „keine Geschichte“ aktiv ist. Stock: aus, weil irreführend | ja |
| `fresh`, `variety`, `quality`, `reference` | `critic.plan_score` | Teil derselben Wahl | **wirken** nur mit dem passenden Ablehnungsgrund. Sonst nur Bericht | ja |
| `distinct`, `opening`, `functions`, `clip_fit`, Summe | `critic.plan_score` | Teil derselben Wahl, `clip_fit` bis 70 % | nur Bericht (`opening` ersetzt `first_frame`, wenn das erste Bild nicht messbar ist) | ja |
| gelernte Schwächen ausgetauschter Clips | `replaced.trait_penalty` | bis 0,08 Abzug in der Clipauswahl, traf 765 von 1.641 Bibliotheksclips | beim Ordnen aus, in allen Qualitätsprüfungen unverändert | ja |
| `moment` eines Clips im Regisseur-Profil | `director_scoring` | ordnete Clips | Stock: beim Ordnen aus. Privat unverändert, dort beschreibt es das Profil | ja |
| gelernte Gewichte 0,5 / 1,5 je Teil | `calibration.py` | veränderten die Summe, auf denselben Daten gelernt und geprüft | entfernt | – |

### Entscheiden weiter, obwohl unbelegt

Diese Werte ordnen oder wählen aus. Für keinen gibt es heute einen Beleg, und die Prüfung schaltet sie nicht. Sie
sind Regeln des Schnitts oder deine Vorgaben. Ohne sie bliebe nur eine zufällige Auswahl.

| Bewertung | Wo | Wirkung |
|---|---|---|
| Clip-Wertung des Regisseurs (`director_fit`) | `director_scoring`, `library`, `main._direct` | ordnet alle Clips. Sie beschreibt das Profil. Geprüft (10 ausgetauschte Clips: 52 %), aber ohne Schalter |
| Bildqualität und Nähe zu Referenzbildern eines Clips | `library.candidates`, `curation`, `stylegate` | ordnen Bibliothek und Stock. Geprüft (46 % und 57 %), aber ohne Schalter |
| private Szenen: Bildqualität plus Zufall | `scene_store.hydrate` | ordnet die Vorauswahl deiner Szenen |
| Lob und Ablehnung je Clip und Motiv | `decisions.adjustment` | −0,30 bis +0,10, trifft 974 von 1.641 Bibliotheksclips. Folgt direkt aus deinen Entscheidungen |
| Ähnlichkeit zu ausgetauschten Clips | `replaced.look_alike_penalty` | 0,08 Abzug bei neuen Clips, die fast gleich aussehen |
| Reihenfolge im Schnitt | `coherence.sequence` | ordnet die Einstellungen nach Nähe von Farbe, Bewegung und Bildinhalt |
| Ausreißer und Fast-Doppelte | `coherence.outliers`, `near_duplicates` | nehmen Clips aus der Auswahl |
| Eröffnung, Höhepunkt, Ende | `look.strongest_opening`, `reach.special_opening`, `director_scoring.opening_fit`, `payoff_fit`, `ending_fit` | wählen den Clip für diese Stelle |
| Songwertung, Themenwertung | `programme.py`, `themes.py` | Auswahl von Song und Thema. Hier nicht prüfbar: Jedes Reel hat nur einen Song und ein Thema |
| bestes Fenster innerhalb eines Clips | `shot_analysis.py`, `clip_windows.py` | Startpunkt im Clip. Dafür gibt es keine Urteile |

### Ohne Wirkung

Visual Critic am fertigen Video (`critic.review`), Performance-Modell (`report_only`), Suchmuster-Lernen
(`quality_learning.py`, 0 Beobachtungen).

### Was bewusst weiter entscheidet

Das sind Vorgaben von dir, keine Vorhersagen:

- **Deine Ablehnungsgründe** (`verdicts.feedback`, die letzten acht je Regisseur). „Schwacher Einstieg“ zieht zum
  besseren ersten Bild, „Wiederholung“ zur abwechslungsreicheren Fassung und so weiter. Dein Grund ist sicher,
  der Messwert dafür ist es nicht: Dass er dein Problem behebt, ist nicht belegt. Einem Wert, der für dieses
  Material irreführend ist, wird nicht gefolgt. Im Log steht dann `not followed, misleading here`.
- **Mindestanteile im Regisseur-Profil** (Archiv, Personen, Emotion, Zeitlupe). Die Emotion wird dabei auch bei Stock
  mit `moment` erkannt.
- Reihenfolge deiner Quellen, Qualitätsgrenze für Pixabay und Coverr.
- Alle Rechte-, Themen-, Qualitäts- und Freigabeprüfungen. Sie sind nicht Teil dieser Änderung.

Gibt es keinen dieser Gründe, wird die erste Fassung genommen. Der Grund jeder Wahl steht im Log
(`Storyboards: … (owner: first_frame, moment)`) und als `picked` in den Reel-Daten.

## Zusammengelegt

| Vorher | Jetzt |
|---|---|
| `critic_audit.py` und `calibration.py` mit drei Rechenwegen für dieselbe Frage | `score_audit.py` |
| zwei verschiedene `function_fit` (Schnittfolge und Regisseur) | eine, in `coherence.py` |
| `plan.opening` und `plan.total` mit je zwei bis drei Bedeutungen | `opening`, `first_frame`, `total` mit festen Gewichten |

Die alten Berichte `data/critic-audit.json` und `data/critic-calibration.json` bleiben liegen, werden aber nicht
mehr gelesen.

## Grenzen dieser Auswertung

- Bewertet wurden Reels, die nach diesen Werten ausgesucht waren. Das macht Zusammenhänge kleiner, als sie sind.
- 151 der 217 Entscheidungen stammen von Regisseuren, die es nicht mehr gibt.
- Ein Verwerfen hat viele Gründe, auch Song oder Thema. Nur bei den Clipvergleichen ist beides gleich.
- „Nicht belegt“ heißt nicht „falsch“. Es heißt, dass die Daten es nicht hergeben.
- Werden gelernte Schwächen einmal belegt, wirken die Grenzen aus **allen** Austauschen. Geprüft werden immer die
  Grenzen aus den Austauschen davor.
- Dass die Reels dadurch besser werden, ist **nicht** gezeigt. Gezeigt ist nur, dass nichts Belegtes wegfällt.

## Zurücknehmen

Ein Commit, über „Revert“ im Pull Request. Es gibt keine Datenumstellung: Die neuen Felder stören die alte
Fassung nicht, und die alten Berichte sind noch da.
