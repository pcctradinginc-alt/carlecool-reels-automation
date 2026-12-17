# Heartwarming und Human Kindness

Heartwarming umfasst Nähe und Trost. Für Human Kindness muss konkrete Hilfe erkennbar sein. Untertitel, Aufdrucke und andere Schrift im gesamten Schnitt durch Kürzen oder Vergrößern ausschließen. Bei fehlenden Bilddetails, unpassender Perspektive oder unvollständiger Handlung die Szene aussortieren.

## 1(1).mov · 17.12.2026

| Quellzeit ca. | Motiv | Entscheidung |
| --- | --- | --- |
| 0–4 s | Begleitung über den Zebrastreifen | Zu kurz, Beschriftung der Tasche und Straße im Motiv |
| 4–6 s | Übergabe einer Tüte | Schnitt vor der vollständigen Übergabe |
| 6–9 s | Ladenkasse | Produkte und Schrift auf dem T-Shirt dominieren |
| 9–11 s | Umarmung | Schrift direkt über den Köpfen, zu kurz |
| 11–14 s | Leitplanke | Sehr kurz und mit farbigem Übergang |
| 14–31 s | Helfer am Lkw | **Human Kindness** · 18,50–25,80 s · mehrere Hände stützen einen Mann beim Ausstieg |
| 31–53 s | Rolltreppe, zwei Perspektiven | Distanz und geringe Detailzeichnung der Überwachungskamera |
| 53–83 s | Umgekipptes Auto und Kreuzung | Totale von oben, beim Hochformat geht der Zusammenhang verloren |
| 83–102 s | Dashcam | Aufdrucke und Markierungen, Bewegung am Bildrand, unscharfe Personen |

### kindness-c0f201cb-truck

Dokumentarische Rettungsszene. Geeignet für Zusammenhalt in einer Notsituation. Für ruhige, unbeschwerte Szenen aussparen. Die Vorlage ist weich und bleibt nach dem Zuschnitt sichtbar dokumentarisch.

7,30 s · 720 × 1280 · 30 fps · H.264 · stumm. Bewegter Ausschnitt mit 540 × 960 Quellpixeln, Kontrast leicht erhöht, Sättigung reduziert. Fahrzeugschrift oberhalb und Warnwestenaufdruck unterhalb des Ausschnitts. Texterkennung über alle 219 Einzelbilder und Sichtkontrolle von Stichproben und Treffern ergaben keine erkennbare Schrift.

**Freigabe** · Der Nutzer hat für die Serie Heartwarming / Human Kindness die Rechte zur Bearbeitung, Speicherung im Repo und kommerziellen Social-Media-Nutzung sowie die nötigen Einwilligungen bestätigt.

[Clip ansehen](../assets/stock/kindness/c0f201cb-truck.mp4) · Im [Manifest](../assets/stock/manifest.json) als Kandidat für LANA im Thema `warm` geführt. Die regulären Stil- und Wiederholungsprüfungen gelten weiterhin.

Schnitt zum Wiederherstellen aus der Originaldatei (SHA-256 `c0f201cb050bc766f8f5079d1c13b0d3591d4325a275edd7e02e98fe74d31583`)

```bash
ffmpeg -ss 18.5 -i '1(1).mov' -t 7.3 \
  -vf "setpts=PTS-STARTPTS,fps=30,crop=540:960:'376-60*clip((t-1.6)/1.8,0,1)+117*clip((t-4)/2.5,0,1)':356,scale=720:1280:flags=lanczos,eq=contrast=1.03:saturation=0.86,setsar=1" \
  -threads 5 -an -map_metadata -1 -c:v libx264 -preset fast -crf 18 -movflags +faststart c0f201cb-truck.mp4
```

## 3.mov · 17.12.2026

Quelle der Kindness-Serie, SHA-256 `2a5022e437da4ee9204df425d87985093d72875ad66dcb7182ae4dcff17d4b7e`. Alle drei Szenen bleiben außerhalb des aktiven Manifests.

| Quellzeit ca. | Motiv | Schnittprüfung |
| --- | --- | --- |
| 0–11 s | Heartwarming · Umarmung auf der Tribüne | Schrift auf dem Trikot und NY-Monogramm auf der Kappe direkt an den Gesichtern. Ein engerer Ausschnitt verliert die Umarmung. |
| 11–23 s | Heartwarming · Zwei Menschen gehen Arm in Arm über den Zebrastreifen | Längere Fassung des Motivs aus `1(1).mov`. Im Ausschnitt mit 252 × 448 Quellpixeln ist der Taschenaufdruck zeitweise sichtbar. Bei 198 × 352 fehlen selbst für eine kurze Nahaufnahme genügend Details. |
| 23–37,28 s | Human Kindness · Heuballen auf der Straße | Beim Kameraschwenk verdecken Innenraum und Ladefläche die Handlung. Der Mann mit dem Ballen kommt erst kurz vor Ende klar ins Bild. Reifenbeschriftung und Shirtaufdruck erschweren den Zuschnitt zusätzlich. |
