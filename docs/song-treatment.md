# Song-Treatment (Musikvideo-Konzept vor der Footage-Suche)

Stand 4. Dezember 2026. Opt-in: Repo-Variable `CARLECOOL_TREATMENT=on` (wird von `daily-reel.yml` durchgereicht; Standard: aus, die Produktion bleibt unverändert).

## Ziel

Jedes Reel soll ein eigenständiges Musikvideo zum Song sein. Es verbindet Lanas melancholische, nostalgische Bildsprache mit warmen, unbeschwerten Feel-good-Momenten. Vor der Footage-Suche stehen für jeden Song ein Leitmotiv, ein Einstieg und ein emotionaler Höhepunkt fest. Bildfolge, Farbe und Schnitt folgen den musikalischen Phrasen.

## Was `carlecool/treatment.py` entscheidet

| Teil | Woraus | Wirkung |
|---|---|---|
| Phrasen | Downbeat-Raster aus `analysis.py`, je 4 Takte; Auftakt → Phrase 0, Rest < 2 Takte → letzte Phrase | Grundlage für Schnitt, Farbe, Höhepunkt |
| Leitmotiv | Brief aus `data/song-motifs.json`, wenn er zu Director **und** Theme passt, sonst die Theme-Zeile | Motivwörter stehen in der Suche ganz vorn |
| Einstieg | Phrase 0 (+ `preview_cue`) | Regel: Leitmotiv klar im ersten Bild, ein Subjekt, ruhige Kamera |
| Höhepunkt | Phrase mit dem größten Energie-Anstieg im Payoff-Fenster (40–73 %), nie die erste Phrase | Payoff-Slot (`storytelling.payoff_index`) zielt auf diese Phrase |
| Farbbogen | Wärme je Phrase: 0 → 0,45 (Aufbau) → 1,0 (Höhepunkt) → 0,65 (Afterglow) | `colorbalance` + Sättigung je Shot nach dem Director-Grade |
| Phrasenschnitt | Jeder Phrasenanfang bekommt einen Schnitt, wenn beide Shots ≥ 0,9 s bleiben | Neues Bild, wo die Musik wechselt |

Alles ist deterministisch, läuft offline und kostet nichts: kein Hash, kein Netz, keine neue Abhängigkeit.

## Regeln, die unverändert bleiben

Es gelten weiter `docs/visual-direction.md` und der Audit-Abschnitt I: keine KI-Clips, bevorzugt Frauen im Bild (Männer, Paare und Kinder nur in Feel-good-Momenten, Owner 4. Dez.), keine Romantik- oder Kussszenen, keine Logos, Analog-Gear in jedem Reel, menschliche Freigabe, Fail-closed-Gate und Lizenznachweis.

Schwarz-Weiß bleibt eine Entscheidung für das ganze Reel. Auf S/W-Shots wird der Farbbogen nicht angewendet.

## Vorher-Nachher-Messung

`baseline-compare.yml` hat den Schalter `treatment`. Die alte Pipeline (Baseline-Commit) und die neue (Branch, Treatment an) rendern mit identischen Inputs. Der Bericht misst für beide Schnitte dasselbe Phrasenraster (`phrase_alignment`: Anteil der Phrasenanfänge mit Schnitt). Dazu kommen die bestehenden Kennzahlen und das Blind-A/B per Mail. Laut Remediation-Dokument gilt keine Überlegenheit vor deiner Bewertung.

## Weitere Bausteine (alle opt-in)

| Baustein | Schalter | Wirkung |
|---|---|---|
| Prüfung „Leitmotiv im Eröffnungsbild“ | mit `CARLECOOL_TREATMENT=on` | CLIP-Ähnlichkeit des Eröffnungsclips zu den Leitmotiv-Wörtern, gespeichert in `reel_facts.treatment.opening_motif`. **Nur Bericht, blockiert nie** (vom Owner so gewählt). Noch unkalibriert. |
| Director `directors/lana_goodvibes.json` | Repo-Variable `CARLECOOL_DIRECTORS` oder `/revise` | Kopie von `lana.json` mit warmem, unbeschwertem Feel-good-Höhepunkt (Payoff-Prompts, Emotion, Licht). `active: false`, alle Lana-Regeln unverändert (vom Owner so gewählt). |
| Quellenprüfung nach Song-Leitmotiven | Repo-Variable `CARLECOOL_LIBRARY_SONG_MOTIFS=on` | Der Bibliotheks-Builder (`library-build.yml`, 4× täglich, alle eingebundenen Quellen) sucht zuerst die Leitmotiv-Wörter der Songs dieses Directors/Themes. Gleiche Lizenz- und Stil-Gates, gleiche Provider-Budgets. |
| Leitmotiv-Wiederkehr (visueller Reim) | mit `CARLECOOL_TREATMENT=on` | Der Clip, der das Leitmotiv am klarsten zeigt (CLIP), eröffnet den Film. Er kehrt vor dem Höhepunkt und kurz vor dem Ende als anderer Moment derselben Aufnahme wieder. Payoff-, Signatur- und Loop-Slots bleiben unangetastet. |
| Feel-good-Höhepunkt | mit `CARLECOOL_TREATMENT=on` | Warme, unbeschwerte Payoff-Prompts (Freundinnen lachen in der Sonne, Tanz im Sonnenuntergang, Fahrtwind …) ergänzen die Prompts des Directors für die Wahl des Höhepunkt-Clips. Seit 4. Dez. dürfen hier auch Familien, Männer und Kinder vorkommen, nie Romantik. |
| Quarantäne | Standard **an**, `CARLECOOL_QUARANTINE=off` schaltet ab | Clips ohne Quellseite, ohne Lizenz-URL, mit unbekannter Lizenz oder unbekannter Quelle werden vor dem Download gesperrt. Leere, abgeschnittene oder als Fehlerseite geladene Dateien werden nach dem Download und im Bibliotheks-Cache gesperrt. Die Sperren jedes Laufs stehen in `metadata.quarantine`. |

## Thema dynasty: Heimkehr an die Hamptons-Küste

Owner-Brief vom 4. Dezember: eine filmische Heimkehr. Sie verbindet Lanas melancholische Americana-Stimmung und die elegante Kennedy-Onassis-Ästhetik (nur als Stilreferenz, nie ihr Abbild) mit einem warmen Army-Reunion-Moment.

| Teil | Umsetzung |
|---|---|
| Route | `directors/lana.json` → `themes.dynasty.route`: ruhige Straßenzüge mit Schindelhäusern → Dünen und Küstenlandschaft → Hafen mit Holzstegen und Segelbooten im Abendlicht. Die Clips werden per CLIP einer Station zugeordnet (`route_stages`) und im Schnitt in dieser Reihenfolge gezeigt (`order_route`). Die Routen-Wörter stehen in der Suche vorn. |
| Wiedersehen | Die DVIDS-Heimkehrsuche (Hafen, Pier, Schiffsankunft) und das Heimkehr-Segment wie im Thema `warm`. Erkennen und Annäherung kommen vor dem musikalischen Wendepunkt, die Umarmung liegt **auf** dem Wendepunkt (Treatment-Höhepunkt), das Lächeln steht danach kurz. Wo die Cliplänge reicht, ist alles **eine zusammenhängende Aufnahme** (`reunion_scene`, Einstellungen `themes.dynasty.reunion`). |
| Quellenprüfung | Der Bibliotheks-Builder füllt `dynasty` wie jedes Theme 4× täglich aus allen eingebundenen Quellen, jetzt einschließlich DVIDS-Heimkehr. Er nutzt dieselben Lizenz- und Inhalts-Gates, dazu die neue Quarantäne. |
| Regel | Die Ausnahme „Heimkehr-Archiv“ gilt jetzt für `warm` **und** `dynasty` (Owner-Freigabe am 4. Dez., auch im Regeltext von `lana.json` und `lana_goodvibes.json`). Alle anderen Regeln bleiben unverändert. |

Route, Wiedersehen am Stück und Wendepunkt brauchen `CARLECOOL_TREATMENT=on`. Die Theme-Konfiguration selbst (Suchwörter, DVIDS-Heimkehr) gilt nach dem Merge für jedes `dynasty`-Reel.

## Offene Rückfragen an den Owner (keine Änderung ohne Zustimmung)

1. `docs/creative-control.md` beschreibt noch die Rubin-Lane-Anteile (Audit G). Soll das aktualisiert werden?
2. Sollen Hash-Entscheidungen, die bewusst A/B-Tests sind (Text-Hook, Hook-Strategie, S/W-Anteil), unangetastet bleiben?
3. Soll das Treatment nach deiner Blind-Bewertung im täglichen Reel eingeschaltet werden (`CARLECOOL_TREATMENT=on`)?
