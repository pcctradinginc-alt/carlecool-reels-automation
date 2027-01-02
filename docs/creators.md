# Creator und Social-Media-Aufnahmen

Gilt für alle Directors und Projekte. Gebaut am 31.12.2026 nach dem Auftrag des Owners. Kein eigener Import, keine
eigene Engine: `carlecool/creators.py` und `carlecool/social_ui.py` hängen an den vorhandenen Stellen.

## Der Weg eines Videos

1. **Original:** bleibt unverändert im privaten Archiv (`inbox/<SHA-256>.mov`). Bearbeitet werden nur Kopien.
2. **App-Oberfläche:** Steht in der Lieferliste `"app_recording": true`, sucht `social_ui.study` die Flächen der App
   (Statuszeile, Überschrift, Knopfspalte rechts, Name und Caption unten) und liest Username und sichtbare Zahlen. Die
   Knopfspalte wird an ihrer Form erkannt (`social_ui.buttons`), auch wenn keine Zahl darunter gelesen wurde. Name und
   „Folgen“ stehen bei Instagram immer auf derselben Höhe; dort endet der Ausschnitt auch dann, wenn die Schrift zu blass
   zum Lesen ist (`NAME_LINE`).
3. **Ausschnitt:** `social_ui.framing` wählt je Szene den saubersten 9:16-Ausschnitt: zuerst den größten, höher oder
   tiefer nur, wenn dadurch deutlich mehr Kopf oder Bewegung bleibt. Den Schnitt macht wie bisher `scene_vision.portrait`.
4. **Zweite Kontrolle:** Der fertige Clip wird noch einmal gelesen. Reste der App sperren ihn, andere Schrift gibt einen
   Hinweis. Jeder saubere Schnitt trägt die Version der Regeln (`prep.v`, `social_ui.CUT`); ältere machen bei einer
   erneuten Lieferung Platz.
5. **Creator-Daten:** ein Eintrag je Original in der privaten Datei `catalog/creators.json`. Alle Szenen erben ihn über den
   Fingerabdruck des Originals, auch nachträglich. Eine Korrektur braucht deshalb keinen neuen Import.
6. **Reel:** Caption, Prüfung, Mail und Veröffentlichung lesen denselben Eintrag.

## Was aussortiert wird

| Grund | Regel |
| --- | --- |
| Signatur, ©, @Name, TikTok- oder CapCut-Zeichen **im Film** | wird nie weggeschnitten; der Eintrag sperrt das Original, bis eine saubere Datei da ist |
| zu wenig Bewegung im Ausschnitt | unter 50 %, bei Tanz und Ballett unter 70 % |
| Ausschnitt zu klein | unter 480 Pixel Breite; unter 360, wenn der Owner genau diese Aufnahme trotzdem will (`"small_cut_ok": true` in der Lieferliste) |
| Reste der App im fertigen Clip | immer |

Hinweise statt Sperre (stehen in der Mail): Bewegung unter 80 %, Kopf angeschnitten, unter 720 Pixel Breite, Schrift im Bild.
Es wird nichts übermalt und nichts künstlich ergänzt.

## Wer in der Caption steht

- Nur wer **bestätigt** ist, eine **Rolle im Film** hat (Film, Choreografie, Tanz, Künstler) und in einem **wirklich
  gezeigten** Clip vorkommt. Gelesene Namen reichen nicht. Wer nur gepostet hat, wird nicht genannt.
- Die Zeile steht direkt vor den Hashtags: `🎬 Film: @a · Dance: @b`.
- TikTok bekommt nur dann einen eigenen Text, wenn jemand dort anders heißt. Ist der TikTok-Name unbekannt, steht der Name
  ohne @.
- Namensnennungen aus freien Lizenzen (CC BY) und Anbietern bleiben in der Zeile am Ende, wie bisher.
- `creators.check` prüft im Render und noch einmal vor der Veröffentlichung: Jede @Erwähnung muss zu einem bestätigten
  Creator passen, sonst stoppt der Lauf. Eine nach der Freigabe geänderte Caption stoppt ebenfalls (auch die für TikTok).

## Rechte

`usage_permission`: `granted` (Creator erlaubt Bearbeitung, Musik und Promotion), `licensed`, `own`, `owner_attested`,
`unclear`, `denied`. `unclear` und `denied` sperren die Szenen für jede Auswahl. Dasselbe gilt, wenn eine Erlaubnis Bearbeitung, Musik
oder Promotion nicht umfasst, wenn eine nötige Einwilligung abgelehnt ist oder eine verlangte Nennung nicht möglich ist.

`owner_attested` ist das Wort des Owners, kein Nachweis des Creators. Ohne Eintrag gilt für Lieferungen weiter genau das, was
bei der Lieferung festgehalten wurde. Die Mail nennt den Stand je Original.

Nachweise, Nachrichten, Post-Adressen und unbestätigte Namen stehen nur im privaten Repository und in der privaten Mail.
Im öffentlichen Freigabe-Issue steht nur, was auch die Caption zeigt, und ohne echte Erwähnung (dort würde `@name` fremde
GitHub-Nutzer benachrichtigen).

## Korrigieren

Formular **Creator data** (Actions → Creator data → Run workflow; der Link steht in jeder Mail). Kennung oder gelesenen
Username eintragen, dazu nur, was sich ändern soll. Mit einem gelesenen Username gilt die Korrektur für alle Originale dieses
Accounts. Die Eingaben erscheinen nicht im öffentlichen Protokoll.

Alternativ die Datei `catalog/creators.json` im privaten Repository direkt bearbeiten:

```json
{"originals": {"<SHA-256>": {"id": "CEC-HIP-024", "creator_name": "Ada", "creator_handle": "ada.moves",
  "creator_handles": {"tiktok": "ada_dance"}, "creator_platform": "instagram", "creator_role": "dancer",
  "metadata_confidence": "confirmed", "usage_permission": "granted", "permission_scope": ["edit", "music", "promotion"],
  "additional_creators": [{"name": "Kino K", "handle": "kino_k", "platform": "instagram", "role": "filmmaker"}]}}}
```

## Probelauf ohne Änderung am Archiv

*Private scene import* mit dem Feld **study** und Kennungen archivierter Originale. Das öffentliche Protokoll sagt nur, was
gefunden wurde; Namen, Zahlen und Bilder landen im privaten Repository unter `catalog/ui-check/`.

## Grenzen

- Köpfe hinter der Statuszeile oder Beine hinter der Caption lassen sich nicht zurückholen. Eine Originaldatei ist immer besser.
- Zeichen ohne lesbare Schrift (reine Logos, Unterschriften) erkennt die Texterkennung nicht. Dafür bleibt der Blick in die Mail.
- Personen-Tags und Collab-Einladungen werden nicht gesendet. Die Schnittstelle könnte beides auf Instagram (bis zu drei
  Collab-Konten), auf TikTok nicht. Einbau nur nach Freigabe des Owners.
