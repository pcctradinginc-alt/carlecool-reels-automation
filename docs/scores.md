# Bewertungen: welche entscheiden, welche nur berichten

Stand 27. Dezember 2026. Zuständig ist genau ein Modul: `carlecool/score_audit.py`. Es läuft täglich mit dem
Performance-Workflow und schreibt `data/score-audit.json`. Von Hand: `python -m carlecool.score_audit`.

## Die Regel

Eine Bewertung darf eine kreative Entscheidung nur beeinflussen, wenn sie **belegt** ist, und zwar für
Stockmaterial und für das private Archiv **getrennt**:

1. Es zählen nur Werte mit der heutigen Definition. Ein Reel ist eine Beobachtung.
2. Das ältere Drittel muss in die richtige Richtung zeigen. Bestätigt wird auf den neueren zwei Dritteln
   (mindestens 40 Reels, davon je 10 gute und 10 schlechte), die beim Finden nicht dabei waren.
3. Die Untergrenze des Intervalls muss über 0,5 (Zufall) liegen, auch nach Korrektur dafür, dass viele
   Bewertungen gleichzeitig geprüft werden.

Sonst wird sie weiter gemessen und gespeichert, entscheidet aber nichts. Besteht sie die Prüfung später,
wirkt sie von selbst wieder, und nur für das Material, für das sie belegt ist. Fällt sie wieder durch, hört
sie auf zu wirken. „Irreführend“ heißt: dieselbe strenge Prüfung bestanden, aber in die falsche Richtung.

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
| Clip-Wertung des Regisseurs (`clip_fit`) | 27 + 32 | 54 % (41–66) | zu wenig Daten | 3 + 10 | 70 % (47–90) | zu wenig Daten |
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
Für das private Archiv gibt es erst 15 entschiedene Reels und keinen ausgetauschten Clip. Dort lässt sich noch
nichts sagen, auch nichts Gutes.

## Alle kreativen Bewertungen und ihre Wirkung

| Bewertung | Wo | Wirkung bis 27. Dezember | Wirkung jetzt |
|---|---|---|---|
| `coherence`, `quality`, `opening`, `variety`, `distinct`, `fresh`, `moment`, `reference` und ihre Summe | `critic.plan_score` | 30 % der Wahl zwischen drei Schnittfassungen, sobald ein Ablehnungsgrund aktiv war (54 der letzten 60 Reels) | nur Bericht |
| Clip-Wertung des Regisseurs, Mittel der Fassung (`clip_fit`) | `critic.plan_score` | bis 70 % derselben Wahl | nur Bericht |
| Passung zur Szenenfunktion (`functions`) | `coherence.function_score` | 30 % des Regisseur-Anteils | nur Bericht |
| Gemessenes erstes Bild (`first_frame`) | `opening.candidate_score` | 20 % derselben Wahl | nur Bericht. Als **Schutz** (die Bewegungskorrektur darf den Einstieg nicht verschlechtern) unverändert |
| Gelernte Gewichte 0,5 / 1,5 je Teil | `calibration.py` | veränderten die Summe, auf denselben Daten gelernt und geprüft | entfernt |
| Gelernte Schwächen ausgetauschter Clips | `replaced.trait_penalty` | bis 0,08 Abzug in der Clipauswahl, traf 765 von 1.641 Bibliotheksclips | nur Bericht. In deiner Qualitätsgrenze für Stock bleibt der Abzug |
| `moment` im Regisseur-Profil (Emotion, Authentizität) | `director_scoring` | ordnete Clips | bei Stock aus (irreführend), privat unverändert. Deine Stockgrenze nimmt den strengeren der beiden Werte |
| Visual Critic am fertigen Video | `critic.review` | keine | keine (Bericht) |
| Performance-Modell | `performance.py` | keine (`report_only`) | keine |
| Songwertung, Themenwertung | `programme.py`, `themes.py` | Auswahl von Song und Thema | unverändert, hier nicht prüfbar: Jedes Reel hat nur einen Song und ein Thema |
| Bestes Fenster innerhalb eines Clips | `shot_analysis.py`, `clip_windows.py` | Startpunkt im Clip | unverändert, dafür gibt es keine Urteile |
| Suchmuster-Lernen | `quality_learning.py` | keine (0 Beobachtungen) | keine |

### Was bewusst weiter entscheidet

Das sind Vorgaben von dir, keine Vorhersagen:

- **Deine Ablehnungsgründe** (`verdicts.feedback`). „Schwacher Einstieg“ zieht zum besseren ersten Bild,
  „Wiederholung“ zur abwechslungsreicheren Fassung und so weiter. Sie sind der Hauptgrund einer Wahl.
- **Mindestanteile im Regisseur-Profil** (Archiv, Personen, Emotion, Zeitlupe).
- **Das Profil des Regisseurs** bei der Clipauswahl. Es beschreibt den Regisseur. Ob es deinen Geschmack trifft, ist
  bisher nicht belegt (10 ausgetauschte Clips) und wird weiter beobachtet.
- Reihenfolge deiner Quellen, Qualitätsgrenze für Pixabay und Coverr, Lob und Tausch einzelner Clips.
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
- Dass die Reels dadurch besser werden, ist **nicht** gezeigt. Gezeigt ist nur, dass nichts Belegtes wegfällt.

## Zurücknehmen

Ein Commit, über „Revert“ im Pull Request. Es gibt keine Datenumstellung: Die neuen Felder stören die alte
Fassung nicht, und die alten Berichte sind noch da.
