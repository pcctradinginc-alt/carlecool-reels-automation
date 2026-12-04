# Song-Treatment (Musikvideo-Konzept vor der Footage-Suche)

Stand 4. Dezember 2026. Opt-in: `CARLECOOL_TREATMENT=on` (Standard: aus, die Produktion bleibt unverändert).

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

Es gelten weiter `docs/visual-direction.md` und der Audit-Abschnitt I: keine KI-Clips, nur Frauen im Bild, keine Paare, keine Logos, Analog-Gear in jedem Reel, menschliche Freigabe, Fail-closed-Gate und Lizenznachweis.

Schwarz-Weiß bleibt eine Entscheidung für das ganze Reel. Auf S/W-Shots wird der Farbbogen nicht angewendet.

## Vorher-Nachher-Messung

`baseline-compare.yml` hat den Schalter `treatment`. Die alte Pipeline (Baseline-Commit) und die neue (Branch, Treatment an) rendern mit identischen Inputs. Der Bericht misst für beide Schnitte dasselbe Phrasenraster (`phrase_alignment`: Anteil der Phrasenanfänge mit Schnitt). Dazu kommen die bestehenden Kennzahlen und das Blind-A/B per Mail. Laut Remediation-Dokument gilt keine Überlegenheit vor deiner Bewertung.

## Als Nächstes (nicht in diesem Schritt)

- Prüfung „Leitmotiv in den ersten 2 s“ im Critic, nur als Bericht und ohne Gate (vom Owner so gewählt)
- Director `directors/lana_goodvibes.json` als neue Datei, opt-in, `lana.json` bleibt unverändert (vom Owner so gewählt)
- Wöchentliche Quellenprüfung: Treatment-Motive aller Songs gegen alle eingebundenen Quellen, nur lizenzkonforme Treffer, Bericht als Issue, keine automatische Verwendung

## Offene Rückfragen an den Owner (keine Änderung ohne Zustimmung)

1. `directors/lana.json`: „Kinder nur im DVIDS-Familiensegment“ steht neben „keine Kinder“. Welche Regel gilt?
2. `docs/creative-control.md` beschreibt noch die Rubin-Lane-Anteile (Audit G). Soll das aktualisiert werden?
3. Sollen Hash-Entscheidungen, die bewusst A/B-Tests sind (Text-Hook, Hook-Strategie, S/W-Anteil), unangetastet bleiben?
