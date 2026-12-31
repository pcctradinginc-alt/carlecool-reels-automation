# Projektmodus — was gerade produziert wird

Ein Schalter für das ganze Repository: die Repository-Variable **`CARLECOOL_ACTIVE_PROJECT`**
(GitHub → Settings → Secrets and variables → Actions → Variables). Code: `carlecool/project.py`.

| Wert | Was passiert |
|---|---|
| `blur_club` | Nur Reels zu den drei Songs der BLUR CLUB EP: drei Vorschläge am Tag, einer je Song |
| `regular` | Die normale Rotation aller Regisseure |
| `paused` | Kein neues Reel und keine Veröffentlichung |

Umschalten geht jederzeit, auch vom Handy. Ein laufender Render wird nicht abgebrochen; der neue Wert gilt ab dem
nächsten Lauf. Im Terminal:

```bash
gh variable set CARLECOOL_ACTIVE_PROJECT --body regular
```

**Fehlt die Variable oder ist sie falsch geschrieben, entsteht nichts.** Der Lauf endet mit einer klaren Meldung und
fällt nie auf die normale Rotation zurück.

## Wo der Schalter wirkt

Es gibt nur einen Weg zu einem Reel, `main.process`. Dort steht der Schalter am Anfang und noch einmal, sobald Song und
Thema feststehen. Dazu kommen Tagesplan, Mail und Veröffentlichung:

| Weg | `blur_club` | `paused` |
|---|---|---|
| Zeitplan und Nachholläufe | Plätze 05:17, 12:17, 20:47, je ein Song; die Songs rücken täglich weiter | kein Platz fällig |
| Wächter für verpasste Reels | vermisst nur diese drei | vermisst nichts |
| Lauf von Hand | anderer Regisseur, anderes Thema, anderer Song oder ein Test-Eingang: Abbruch vor der Installation | Abbruch |
| Zu wenig Material | Der Platz bleibt offen und wird mit demselben Song wiederholt; nie ein anderer Regisseur oder Song | – |
| Überarbeitung (`/revise`) | nur für EP-Reels; sonst Kommentar mit Begründung, die alte Freigabe bleibt unverändert | abgelehnt |
| Prüfmail und Freigabe | nur für EP-Reels | keine |
| Veröffentlichung einer offenen Freigabe | nur für EP-Reels; sonst Absage per Mail, nichts wird hochgeladen | keine |
| Vergleichs-Renderings | nur `set: blur_club` | keine |

Offene Freigaben anderer Projekte verfallen wie immer nach 72 Stunden ohne Bewertung (`expire_reviews.py`).

**Weiter laufen in jedem Modus:** Videoimport, Bibliothekspflege, Bewegungsmessung, Statistik, SoundCloud-Prüfung und
Wächter. Persönliche Einzelfreigabe, SHA-256-Prüfung, Rechteprüfung und Post-Limit sind unverändert.

## Was beim Pausieren erhalten bleibt

- **Rotation:** Sie zählt nach Datum. Zurück auf `regular` gilt genau der Plan, der ohne Pause gegolten hätte.
- **Themenmischung, Songwahl, Regisseurwahl:** EP-Reels tragen im Verlauf `project: blur_club` und zählen dort nicht mit.
- **Clip-Gedächtnis:** sieht weiter jedes Reel, damit sich nichts wiederholt.
- **Verlauf:** Jedes Projekt behält seine letzten 600 Einträge; eine lange EP-Phase schiebt nichts hinaus.
- **Gelerntes:** Stilprofil, Vorlieben und ersetzte Clips der EP liegen in eigenen Dateien (`….blur_club.json`).
- **Laufende Tests** (Ein-Szenen-Test, Eröffnungstest, Hashtag-Test) ruhen und gehen danach weiter.

Beim Umschalten mitten am Tag bleibt ein schon verschickter Platz erledigt. Ein Platz, der noch offen war, beginnt mit dem
neuen Projekt von vorn; was vorher dort versucht wurde, bleibt im Journal vermerkt. Zurück auf `regular` werden Plätze
des Tages nachgeholt, deren Uhrzeit schon vorbei ist.

## In jeder Mail

`PROJEKTMODUS` und `PRODUKTIONSPLAN` stehen über den Angaben zum Reel, zum Beispiel:
„BLUR CLUB exklusiv – alles andere ist pausiert“ und „3 Vorschläge am Tag, einer je Song: 05:17 [ff] · 12:17 [00] ·
20:47 [0x] · dieses Reel: Slot 2027-01-11“.

## Tests

`tests/test_project.py` prüft jeden Weg aus der Tabelle, dass jeder Workflow den Schalter weitergibt, dass ein
fehlender Wert alles stoppt, und dass Rotation, Zählung, Verlauf und Gelerntes nach der Pause unverändert sind.
