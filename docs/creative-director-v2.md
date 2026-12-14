# CARLECOOL – Creative Director System V2

Stand 14.12.2026 · Produktionsplan ab 15.12.2026

Fünf Creative Directors ersetzen LANA und NIGHT: **DEXTER NAVY**, **WOODKID**, **ANTHONY MANDLER**
**THE BLAZE** und **SPORT**. LANA und NIGHT bleiben als Dateien erhalten (`"active": false`, `"retired"`).
Ihre Historie, Verdicts und Bibliotheksclips werden weiter gelesen.

## 1. Produktionsplan

| Regel | Umsetzung | Datei |
|---|---|---|
| Genau 5 reguläre Reels pro Berliner Tag, um 05:17, 08:47, 12:17, 17:17 und 20:47 | Cron mit `timezone: Europe/Berlin`. Der Guard nimmt den frühesten fälligen Slot ohne bestätigte Zustellung. | `.github/workflows/daily-reel.yml`, `carlecool/rotation.py` |
| Sommer- und Winterzeit | `zoneinfo` Europe/Berlin. Getestet am 28.03.2027 und 31.10.2027. | `rotation.py`, `tests/test_director_system.py` |
| Fortlaufende Rotation | Sport um 17:17 Uhr. Die vier anderen Regisseure rücken täglich um einen Platz vor. | `rotation.py` |
| Wiederholung behält den Regisseur | Der Regisseur ergibt sich rein aus dem Slot. Das Journal lehnt eine Reservierung für einen anderen Regisseur ab. | `production_journal.reserve` |
| Keine doppelten Mails | Ablauf RESERVED → SENDING → EMAIL_SENT, Schreiben mit sha-Compare-and-swap. Ist der Status unklar, folgt ein Abgleich mit Gmail „Gesendet“ (Message-ID, Run-ID, SHA-256). | `production_journal.py` |
| Verspätete Läufe und Recovery | Zusätzliche Läufe um 06:47, 10:17, 13:47, 18:47 und 22:17. Sie füllen nur offene, fällige Slots desselben Tages, nie einen Slot des Folgetags. | Workflow, `rotation.guard_output` |
| Fehlgeschlagener Lauf | Der Schritt „Keep the slot open“ setzt den Slot auf FAILED. Der nächste Lauf übernimmt ihn mit demselben Regisseur. | Workflow, `production_journal.fail` |
| Kein Push-Trigger, keine A/B- oder Trend-Variante, kein Hook-Batch im regulären Betrieb | Der Push-Trigger ist entfernt. `CARLECOOL_TREND_VARIANT=off` und `CARLECOOL_REGULAR=1` gelten bei Schedule. `review.deliver` sendet für reguläre Slots genau ein Video. | Workflow, `main._render`, `review.deliver` |
| Repo-Variablen überschreiben die Rotation nicht | Bei Schedule wird `CARLECOOL_DIRECTORS` leer gesetzt und `CARLECOOL_STYLE` kommt vom Guard. Andere Werte führen zu einer Warnung. | Workflow, `rotation.ignored_overrides` |
| Manuelle Tests bleiben möglich | `workflow_dispatch` (dry-run/review) nutzt nie einen regulären Slot und schreibt nicht ins Journal. Der Betreff erhält „\| TEST“. | Workflow, `review.mail_subject` |

Rotation ab 15.12.2026 (`python -m carlecool.rotation plan 2026-12-15 4`)

| Tag | 05:17 | 08:47 | 12:17 | 17:17 | 20:47 |
|---|---|---|---|---|---|
| 1 | Dexter Navy | Woodkid | Anthony Mandler | Sport | The Blaze |
| 2 | Woodkid | Anthony Mandler | The Blaze | Sport | Dexter Navy |
| 3 | Anthony Mandler | The Blaze | Dexter Navy | Sport | Woodkid |
| 4 | The Blaze | Dexter Navy | Woodkid | Sport | Anthony Mandler |

Über 28 Tage sind 140 Videos vorgesehen, je Regisseur 28. Verspätungen und Wiederholungen können die tatsächlichen Abstände verkürzen. Bis einschließlich 14.12. gilt der alte Plan mit drei Slots.

**Sport** kombiniert hartes Gegenlicht und dunkle Schatten mit präziser Bildkomposition und Bewegungsschnitten auf Kick und Snare. Pro Video eine Sportart aus American Football, Fußball, Sprint und Basketball. Die Bildauswahl priorisiert Bewegung und Komposition. Die Referenzen liefern kein Bildmaterial.

## 2. Reihenfolge einer Produktion

1. **Regisseur** aus dem Slot (Rotation). Die Musik ändert ihn nie.
2. **Thema** aus der Datei des Regisseurs (`programme.choose_theme`). Nie das Thema des letzten
   Reels dieses Regisseurs und nie das des letzten regulären Reels. Das am wenigsten genutzte
   Thema hat Vorrang. Themen, die abgelehnt wurden mit „Thema passt nicht zum Regisseur“, warten.
3. **Song** (`programme.rank_songs`). Sortiert nach: kein direkter Wiederholungssong, möglichst
   nicht derselbe Song am selben Tag, insgesamt am wenigsten genutzt, beim Regisseur am wenigsten
   genutzt, am wenigsten genutzte Kombination Regisseur, Thema und Song, Musik-Fit gemessen an den
   real genutzten Songstellen (`preview-history.music`). Ist der Fit unbekannt, zählt er als
   neutral (0,5), nicht als 0. Songs mit „Song passt nicht zum Regisseur“ kommen zuletzt.
4. **Songstelle** über die bestehende Auswahl. Abgelehnte Songstellen werden vermieden (`verdicts.avoid_excerpt`).
5. **Bildwelt und Leitfarbe** (`direction.reel_plan`). Die am wenigsten genutzte Bildwelt bzw.
   Leitfarbe dieses Regisseurs wird gewählt.
6. Suche, Bibliothek und Archiv gehen **alle durch die verbindliche Themenregel**.
7. **Regisseur-Auswahl** der Clips (`main._direct`), danach Schnitt, Look und Übergänge nach den Regeln des Regisseurs.
8. **Messung der Regeleinhaltung** (`direction.compliance`). Harte Verstöße beenden den Lauf ohne Mail.
9. **Prüfliste vor dem Versand** (`delivery_check`), danach Issue und Mail.

Fehlt Material, wechselt der Lauf **vor dem Render** zu einem anderen Thema desselben
Regisseurs, höchstens zweimal (`main.retry_theme_after`). Der Wechsel steht im Journal
(`events.theme_switch`). Ein Regisseurwechsel ist für V2 und reguläre Slots ausgeschlossen
(`retry_director_after` gibt False zurück).

## 3. Verbindliche Themenregel

`data/topic-vocabulary.json` enthält etwa 60 Themen mit Begriffslisten und den Gruppen
`sport` und `animal`. Jedes V2-Thema nennt seine `topics`, eine Anforderung (`title` oder
`title_or_query`) und `exclusive`-Gruppen. Die Themen dieser Gruppen sind verboten, sofern
sie nicht zum Thema selbst gehören.

| Prüfung | Wo |
|---|---|
| Stock- und Bibliotheksclips | `theme_gate.reason` / `clip_reason` (TOPIC zuerst), `library.candidates` |
| Archivclips (Prelinger, NARA, Commons, Europeana, PeerTube, DVIDS) | `main._select_stock_and_library` und Archivbau `library_builder` |
| Alle Clips nach dem Download | `_check_theme_and_coherence` (vor jeder Kohärenzbewertung) |
| Final verwendete Clips | `_render`: `theme_gate.violations`, zusätzlich Prüfliste „topic“ |
| Hashtags | `theme_gate.hashtag_conflicts` entfernt z. B. #equestrian aus einem Motorsport-Reel |
| Suchbegriffe | Begriffe der Bildwelt nur, wenn sie das Thema treffen. Die eigenen Wörter des Themas, keine V1-Sportlanes |

Regression aus Run 49080509183 (Pferde eröffneten ein Motorsport-Reel): getestet für alle
vier Motorsport-Themen, auch mit Suchanfrage „motorsport“ und Titel „Horses in the mountains“.
Die alte Americana-Blockliste (z. B. „tokyo“, „ferrari“, „skiing“) gilt weiter. Ausgenommen
sind nur Wörter, die zum aktuellen Thema gehören. Blocklisten für synthetische Bilder,
Owner-Sperren, Minderjährige und Archivausschlüsse bleiben unverändert.

## 4. Regeln je Regisseur (gemessen und wirksam)

| Regel | Daten | Herkunft | Berechnung | Wirkung | Validierung |
|---|---|---|---|---|---|
| Ø, min. und max. Einstellungslänge | Beat-Raster, Kicks, Downbeats, Strukturereignisse | `AudioFeatures` (librosa) | `direction.shape_cuts`: über max teilen, unter min zusammenlegen, Durchschnitt Richtung Ziel, Schnitte auf Hits einrasten | Schnittplan im Renderer, Payoff-Halt höchstens max | `compliance.avg_ok/min_ok/max_ok`. min/max sind harte Regeln (Lauf ohne Mail). Test `test_shape_cuts_*` |
| Slow-Motion-Anteil | Energie je Einstellung | `look.shot_energy` | ruhigste Einstellungen, bis der Bildzeitanteil die Mitte des Bereichs erreicht (Maximum nie überschritten) | `setpts`, nur bei echter High-Frame-Rate-Quelle | `slowmo_share` aus den tatsächlich angewendeten Effekten (`details.shot_look`) |
| Schwarzweiß-Anteil | Lab-Chroma der Quelle | Shot DNA `lab_std` | Quellen, die schon S/W sind, zählen mit, Rest per Seed. NOIR WATER: 100 % | `hue=s=0` je Einstellung. Bei Farbregisseuren werden überzählige S/W-Quellen aussortiert und nie als Opener genutzt | `bw_share` gegen den Bereich der Bildwelt |
| Archivanteil | Quelle des Clips | Provider | Bildzeitanteil Archivquellen | `_direct` entfernt Archivclips über dem Maximum | `archive_share` (Untergrenze nur bei vorhandenem Archivmaterial erreichbar) |
| Personenanteil (The Blaze ≥ 80 %) | Frontale Gesichter | OpenCV Haar in 4 Frames (`signature.largest_face_ratio`) | Bildzeitanteil Clips mit Gesicht. Ohne OpenCV: None | `_direct` entfernt überzählige Clips ohne Person | `people_share` (None = nicht gemessen) |
| Emotionsanteil | Shot DNA `moment` | OpenCLIP | Moment ≥ 0,5 normiert | Payoff-Wahl | `emotion_share` (None ohne CLIP-Messung) |
| Sonderübergänge pro 20 s | Übergangsplan | `look.plan_look`, `reach.plan` | `direction.cap_specials`: nicht erlaubte Arten entfernen, Rest nach Priorität bis zur Obergrenze | Übergänge im Render | `special_ok` ist hart. Test `test_special_transitions_*` |
| Farbwelt | Palette der Bildwelt (hex) | Regisseurdatei | Leitfarbe pro Reel (Dexter: am wenigsten genutzte, sonst Basis) | `colorbalance`-Tönung (Stärke durch Feedback reduzierbar) | Mittlere Sättigung und Luma der Frames in `docs/director-comparison.json` |
| Dramaturgie (Einstieg, Höhepunkt, Ende) | Bewertungsdimensionen | `director_scoring.opening_fit/payoff_fit/ending_fit` | gewichtete Merkmale je Art | Opener-Wahl, Payoff-Kandidaten, Schluss-Einstellung vor dem Loop-Seal (`direction.choose_ending`) | `details.ending_clip`, Payoff im Reel-Fakt |
| Bewertungsgewichte (Summe 100) | 8 Dimensionen | Shot DNA, Quelle, Themenstärke, Historie | `director_scoring.score`: renormiert über gemessene Dimensionen, `coverage` = gemessener Anteil | Qualitätsuntergrenze (Woodkid), Überschussauswahl, 70 % der Storyboard-Wahl | `director_fit` pro Bibliotheksclip, `clip_score_mean` je Reel |

Nicht gefälscht, weil nicht messbar: Snare-, Hi-Hat-, Klavier- und Streichererkennung (nur
Kick, Downbeat, Struktur, Energie und Hook sind vorhanden), Whip-Pan, Objekt-Verdeckung,
Motiv-Rotation als Übergang. Diese Felder fehlen in den Profilen oder sind Teil von
`motion_match`, das gemessen wird (Kameraneigung ± 35°).

## 5. Bibliothek

Es gibt eine gemeinsame Bibliothek. V2-Regisseure lesen alle Fächer, auch die alten
LANA/NIGHT-Clips. Zugelassen wird nur über die Themenregel. Pro Clip wird
`director_fit[<regisseur>]` gespeichert (Score, Coverage, Teile, Version, Themen-OK). Die
Berechnung nutzt die vorhandene Shot DNA, es gibt keine neuen Downloads. Jede Verwendung wird
in `usage` protokolliert: Run, Regisseur, Version, Thema, Slot, Sekunden, Positionen, Opener
und Payoff. `library.merge` erhält beide Felder bei parallelen Läufen. Der Bibliotheksbau
füllt jetzt die Themen der fünf Regisseure, mit Themenregel bei der Aufnahme.

## 6. Feedback je Regisseur

Neue Ablehnungsgründe (Python `verdicts.REASONS` und Worker `reasons`): `dsong`, `dtheme`,
`lowemotion`, `lowdynamics`, `artificial`, `effects`, `variety`, `nostory`, `imagery`,
`colour`, `ending`, `climax`. Jede Ablehnung speichert Regisseur, Version, Slot und Produktionsart.

`verdicts.feedback(theme, director)` wertet nur die letzten 8 Urteile **dieses** Regisseurs aus.
Themengebundene Gründe zählen nur beim selben Thema. Die Hebel:

| Grund | Hebel |
|---|---|
| Thema/Bildwelt falsch, Kohärenz | Gewicht für Kohärenz und Referenz im Storyboard |
| Einstieg | Gewicht des Openers |
| Emotion, Höhepunkt, keine Geschichte | Gewicht des Moments |
| Abwechslung, Wiederholung | Gewichte „fresh“ und „variety“ |
| zu schnell / zu langsam / zu wenig Dynamik | Schnittdichte |
| zu viele Effekte / zu künstlich | Obergrenze der Sonderübergänge −1 pro Signal |
| falsche Farbwelt / zu künstlich | Tönungsstärke −20 % pro Signal |
| Song bzw. Thema passt nicht zum Regisseur | Song bzw. Thema wird für diesen Regisseur zurückgestellt |
| schwaches Ende | wird pro Regisseur gezählt und berichtet. Die Schluss-Einstellung ist ohnehin die beste gemessene Ende-Passung, ein zusätzlicher Hebel ist **nicht** implementiert |

## 7. Critic-Audit

`python -m carlecool.critic_audit` berechnet die ROC-AUC (Mann-Whitney) des Visual Critic und
jedes Storyboard-Teils auf den gelabelten Owner-Entscheidungen, mit Bootstrap-Intervall. Der
Lauf erfolgt täglich im Performance-Workflow.

Stand 13.12.2026: Critic-Score AUC **0,501** (90 %: 0,41–0,59, n = 85 gut + 33 schlecht), also
**nicht prädiktiv**. Der Storyboard-Score liegt bei AUC 0,71, aber n = 20, das reicht nicht.
Folge: Bei der Storyboard-Wahl zählt der Critic-Score mit 30 %, die gemessenen Clip-Scores des
Regisseurs mit 70 %. Erst ein validierter Score (n ≥ 40, untere Intervallgrenze > 0,5) bekommt 60 %.

## 8. Prüfliste vor jeder Mail

`delivery_check.checklist` prüft vor Issue und Mail:

- Datei und SHA-256
- Format und Qualitätsfehler
- Rechte (`validate_footage_rights`)
- Regisseur gleich Rotation, mit aktueller Version
- Thema gehört zum Regisseur
- Alle genutzten Clips im Thema
- Hashtags
- Harte Schnittregeln
- Ein Video pro Produktion
- Slot ist für genau diesen Run reserviert

Ein Fehler bedeutet: keine Mail, der Slot bleibt offen. Schlägt das Journal fehl, wird das
Issue geschlossen. Es entstehen keine verwaisten Freigaben.

## 9. Mail

Betreff: `CARLECOOL | THE BLAZE | Motorsport Team | Songtitel` (Testläufe mit „| TEST“).

Zeilen:

- Regisseur (Version, Slot)
- Thema
- Song mit Songstelle und Start
- Länge, Clipanzahl, Einstellungen
- Idee (Identität, Einstieg, Höhepunkt, Ende)
- Bildwelt und Farbe
- gemessene Regeln (Ø Szene, Slow Motion, S/W, Archiv, Menschen)
- Prüfliste

Plattformwahl, Mehrfach-Ablehnung und Szenenmarkierung laufen wie bisher über den signierten
Cloudflare-Worker (HMAC, D1, einmalig).

## 10. Bericht je Regisseur

`python -m carlecool.director_report` erzeugt `data/director-report.json`. Der Lauf erfolgt
täglich im Performance-Workflow. Er umfasst Zustellungen (regulär und Test), veröffentlicht,
verworfen, abgelehnt mit Gründen, Themen, Songs und Versionen. Pro Plattform getrennt
(TikTok, Instagram) kommen hinzu: Posts, Median-Views, Completion, Watch-Time, Shares und
Saves pro 1.000 Views. Nicht gemessene Werte sind `null`.

## 11. Nachweis: vier isolierte Testproduktionen

`python scripts/director_comparison.py docs/director-comparison.json` erzeugt vier echte
Pipeline-Läufe (offline, ohne Netz, Mail oder Veröffentlichung): dasselbe synthetische
Motorsport-Material, derselbe Song, dieselbe Songstelle, ein Lauf pro Regisseur.

| Regisseur | Einstellungen | Ø Länge | Slow Motion | S/W | Sonderübergänge | Sättigung |
|---|---|---|---|---|---|---|
| Dexter Navy | 10 | 1,63 s | 25 % | 12 % | 1 Flash | 37,3 |
| Woodkid | 6 | 2,72 s | 49 % | 0 % | – | 42,3 |
| Anthony Mandler | 9 | 1,82 s | 31 % | 25 % | 1 Flash | 16,3 |
| The Blaze | 8 | 2,04 s | 43 % | 6 % | – | 43,9 |

Alle Schnitt-, Slow-Motion-, S/W- und Übergangsregeln sind eingehalten. Nicht erfüllbar mit
synthetischem Material: der Archivanteil (offline gibt es keine Archivquellen) und der
Personenanteil (keine Gesichter). Beide werden in der Mail ehrlich als „außerhalb“ ausgewiesen.

## 12. Korrekturen nach dem Audit vom 13.12.2026

| Befund | Was jetzt im Code wirkt |
|---|---|
| F01 Tagessperre | Ein Slot mit unklarer Zustellung (Mail vielleicht verschickt, nicht in „Gesendet“ gefunden) wird übersprungen und nie neu produziert. Die übrigen Slots des Tages laufen weiter. Der Guard meldet den Slot als `::error::` zur manuellen Klärung (`rotation.next_open_slot`). |
| F02/F03 Critic | Ein nicht validierter Storyboard-Score entscheidet nicht mehr (Gewicht 0). Nur wenn dein eigenes Feedback einen Hebel aktiviert hat, wirkt er mit 0,3. Der visuelle Critic-Score (AUC 0,505) wird nur angezeigt. Das Audit zählt jedes Reel einmal (keine Gewichtskopien). |
| F05/F06 Themenregel | Ein Clip, der nur über die Suchanfrage passt, braucht einen aussagekräftigen Titel. Ein Titel mit widersprechender Szene (Büro, Meeting, Werbung …) fliegt raus. Das Bild muss die strenge CLIP-Szenenprüfung bestehen (ohne CLIP: raus). Vintage-Themen (Mandler) schließen moderne Aufnahmen aus („modern“, „drone“, „4k“, Jahreszahlen ab 1990). Promi-Material („famous“, „premiere“, „red carpet“) gehört zu keinem Thema außer Hollywood/Fotografie. |
| F04/F11 Untergrenzen | Archiv-, Personen- und Emotionsanteil unter dem Profil-Minimum: Diese Clips werden zuerst behalten und bekommen +0,2 bei der Storyboard-Wahl. Fehlende Spezialübergänge (Dexter mindestens 2 pro 20 s) werden auf Snare, dann Kick ergänzt. „Zu viele Effekte“ senkt nur noch das Maximum, nie das Minimum. |
| Snare/Hi-Hat | `analysis.percussion_hits`: Band-Onsets (Kick < 120 Hz, Snare-Körper 150–400 Hz + Knall 2–6 kHz, Hi-Hat ≥ 6 kHz). Dexters Kick-Raster schneidet auch auf der Snare. |
| Whip-Pan | Nur für Dexter, nur wenn die vorige Einstellung seitlich schwenkt (gemessene Kamerabewegung). Dauer 0,12 s, horizontale Bewegungsunschärfe plus Gleitbewegung (`reach.whip_filter`). |
| F07/F16 Emotion | Die Emotionen jedes Regisseurs werden per CLIP-Kontrast auf dem Shot-DNA-Embedding geschätzt (`director_scoring.EMOTION_PROBES`). Das gilt auch für Bibliotheks-Clips ohne Moment-Wert. Es ist eine Schätzung, kein Beweis. |
| F15 Referenzen | Bildbeschreibungen je Bildwelt (`REFERENCE_PROMPTS`) gehen mit ±0,1 in die Clip-Rangfolge ein. Standbilder des Owners: `PYTHONPATH=. python scripts/build_style_refs.py <regisseur> <ordner>` → `data/style-refs/<regisseur>.json`. Danach nutzt der Regisseur diese Bilder als Referenzwelt. Die Bilder selbst landen nicht im Repository. |
| Song-Klicks HTTP 500 | Der Worker legt die D1-Tabelle `song_clicks` selbst an. Ein Datenbankfehler liefert JSON mit 503 statt einem Absturz. Der Performance-Lauf meldet fehlende Klicks als `::warning::`. |

## 13. P0/P1-Maßnahmen (13.12.2026, nach den Audit-Korrekturen)

| Nr. | Maßnahme | Was jetzt im Code wirkt |
|---|---|---|
| 1 | Slots isolieren | Der Guard macht zuerst die noch nie versuchten fälligen Slots, dann die fehlgeschlagenen (die mit den wenigsten Versuchen zuerst). Ein Slot mit 3 Fehlversuchen läuft nur noch, wenn sonst nichts offen ist (`rotation.next_open_slot`, `production_journal.attempts`). |
| 2 | Unklare Mail | Ein Fehler beim Prüfen eines Slots (unklare Zustellung, Journal oder Gmail nicht lesbar) betrifft nur diesen Slot. Er wird gemeldet und nie neu verschickt. |
| 3 | Messabdeckung | Menschen- und Emotionsanteil haben jetzt eine Abdeckung (gemessene Laufzeit) und eine Spanne für den ungemessenen Rest. Entschieden wird nur, wenn die Spanne eindeutig ist oder mindestens 70 % gemessen sind. In der Mail steht z. B. „100 % (gemessen 25 % der Laufzeit, gesamt 25–100 %)“. |
| 4 | Emotionsschwelle | Kalibriert an 118 echten Bibliotheks-Clips, deren eigener Titel einen emotionalen Moment benennt (20) oder keinen (98): AUC 0,77 (90 %-KI 0,66–0,85). Schwelle mit höchstens 20 % Fehlalarmen (`data/emotion-calibration.json`, `python -m carlecool.emotion_calibration`). Mit CLIP werden auch die Regisseur-Emotionssonden kalibriert. |
| 5 | Identität verbindlich | `v2.identity_checks` je Regisseur. Dexter: schnelle Schnitte und mindestens 2 Spezialübergänge pro 20 s. Woodkid: lange Einstellungen, Slow-Motion-Anteil, S/W in NOIR WATER. Mandler: Archivanteil und Rhythmus. The Blaze: Menschen, Emotion und Rhythmus. Ein gemessener Verstoß stoppt die Zustellung. Für Mandler wird der Archivanteil schon in der Clipwahl erzwungen, und Archivclips sind vor dem Look-alike-Schnitt geschützt. |
| 6 | Song-Klicks | Worker-Fix (Tabelle wird automatisch angelegt), im Browser neu deployt. |
| 7 | Tests vs. regulär | `run_class`: `schedule` = regulär, `workflow_dispatch` = manueller Test, `issue_comment` = Überarbeitung, `push` = Einmal-Test. Neue Previews speichern ihren Auslöser, die 217 historischen stehen in `data/run-triggers.json` (einmal aus der GitHub-API gelesen). Die reguläre Rotation (Thema, Bildwelt, Farbe, Song) zählt nur reguläre Produktionen. Trainingsdaten enthalten keine Einmal-Tests. |
| 8 | Narrative Funktion | Jede Einstellung hat eine Funktion (Hook, Establishing, Entwicklung, Akzent, Kontrast, Atmosphäre, Höhepunkt, Auflösung, Loop). Der Clip darin wird für genau diese Funktion bewertet und geht mit 30 % in die Storyboard-Wahl ein (`director_scoring.function_fit`). |
| 9 | Authentizität | Gemessen am Bild: CLIP-Kontrast „ungestellt/dokumentarisch“ gegen „gestellt/Werbung“ (45 %) und Moment-Wert (30 %). Die Quelle zählt nur noch als Vorannahme (25 %, vorher 70 %). |
| 10 | Themenprüfung der Frames | Bei V2 wird zusätzlich der erste und der letzte genutzte Frame jedes Clips einzeln gegen das Thema geprüft. Dazu kommen feste Gegen-Szenen (Büro, Werbung, Bildschirm, Animation). |
| 11 | Bewegung auf der Musik | Die stärkste Bewegung im Clip wird für alle V2-Regisseure auf ihr eigenes Raster gelegt: Dexter Kick und Snare, Woodkid Phrase, Mandler und The Blaze Downbeat. |
| 12 | Musikalische Passung | Eine perfekte Passung wiegt drei frühere Einsätze eines Songs auf. Ein klarer Fehlgriff (< 0,3) kommt nach allen passenden Songs. |
| 13 | Feedback wirksam | Alle Feedback-Parameter haben einen Abnehmer (Test). Neu verdrahtet: „keine Geschichte“ hält den Höhepunkt länger, „schwaches Ende“ verlangt ein emotionaleres Ende, „zu schnell/zu langsam“ verschiebt das Tempo innerhalb der Regisseur-Spanne (vorher hob `shape_cuts` das wieder auf). |
| 14 | Reporting | Historische Reels werden nach ihrem echten Auslöser gezählt (vorher alle 99 Lana-Reels als „manuelle Tests“). Überarbeitungen sind keine neuen Zustellungen. |
| 15 | Critic-Validierung | Critic-Audit und Storyboard-Kalibrierung zählen jedes Reel einmal; Gewichte wirken nur noch als gewichteter Median. Ergebnis: AUC 0,508 bei 65 + 33 Reels, Gewicht 0. |
| 16 | Echter Videopool | `scripts/director_comparison.py --pool footage-cache` und Workflow „compare the four directors on real footage“ (nur manuell, keine Secrets, keine Mail). Er nutzt dieselben echten Bibliotheks-Clips für alle vier, mit der Themen-Kombination mit dem größten gemeinsamen Pool. |
