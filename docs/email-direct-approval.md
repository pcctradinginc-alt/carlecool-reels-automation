# CarleCool – direkte E-Mail-Freigabe ohne GitHub-Kommentar (kostenlos)

**Status:** Quellcode und Tests liegen auf main. **Die Direktlinks werden erst aktiv, wenn der Cloudflare Worker tatsächlich bereitgestellt wurde.** Bis dahin führen die vier Optionen weiterhin sicher zum GitHub-Issue. Keine Veröffentlichung per einfachem Linkaufruf.

## Ergebnis

Die tägliche Freigabe-Mail zeigt vier Links:

1. **Nur TikTok** → bestätigte Aktion \`/publish tiktok\`
2. **Nur Instagram** → bestätigte Aktion \`/publish instagram\`
3. **TikTok & Instagram** → bestätigte Aktion \`/publish both\`
4. **Ablehnen und Gründe auswählen** → \`/reject\`

Ein Link öffnet lediglich eine Bestätigungsseite. Du markierst dort die bewusste Zustimmung und klickst **Jetzt Veröffentlichung freigeben** bzw. **Ablehnen und Feedback senden**. Es ist kein GitHub-Kommentar erforderlich.

**Wichtig zum Löschen:** Das Verwerfen schließt die ausstehende GitHub-Freigabe und verhindert die Veröffentlichung. Es löscht **nicht** die private E-Mail und ihren MP4-Anhang aus deinem Gmail-Posteingang bzw. Gesendet-Ordner. Diese Kopien kannst du in Gmail selbst löschen; Cloudflare speichert das Video nicht.

## Mehrere Gründe direkt melden

Nach dem Merge den bestehenden Worker aus dem Verzeichnis `approval-worker` mit `npx wrangler deploy` aktualisieren. Die D1-Tabelle, Secrets und der signierte Link `discard` bleiben gültig. Ohne aktualisierten Worker erscheint nur die alte Bestätigung. Bei fehlender Direktlink-Konfiguration bleibt die GitHub-Ansicht verfügbar.

Auf der Bestätigungsseite mehrere Gründe ankreuzen und einmal absenden. Das öffnet keine GitHub-Seite. Der Worker übermittelt z. B. `/reject sync coherence theme` als einen Kommentar im Review-Issue. Die Gründe sind dort und in `data/owner-verdicts.json` sichtbar. Die Seite bestätigt die Übermittlung. Erst der erfolgreiche Workflow bestätigt die Speicherung und schließt das Issue.

Pro Bildwelt zählen die letzten acht Ablehnungen. Pro Signal wirken höchstens drei davon auf die Schnittplanung. Synchronisation verschiebt nahe Schnitte zum Beat, Tempo verändert die Länge der Einstellungen. Die übrigen Gründe beeinflussen die Bewertung der drei Schnittvarianten. Nur explizite Kritik an Bildmaterial oder Themenbezug wertet bei einer begründeten Ablehnung die verwendeten Clips ab. Eine Ablehnung ohne Gründe behält die bisherige Wertung.

## Cloudflare Workers Free + D1 einmalig einrichten

1. Registriere dich kostenlos auf https://dash.cloudflare.com/ und wähle Workers & Pages. Für eine normale private Freigabe mit wenigen Aufrufen reicht typischerweise Workers Free + D1 Free. Nutzungsgrenzen gelten.
2. Auf deinem Rechner Node.js installieren. Clone dein Repo und wechsle in das Verzeichnis \`approval-worker\`.
3. Melde dich bei Cloudflare an: \`npx wrangler login\`.
4. Erstelle die kleine D1-Datenbank: \`npx wrangler d1 create carlecool-approvals\`. Kopiere die ausgegebene \`database_id\`.
5. Kopiere \`wrangler.toml.example\` nach \`wrangler.toml\` und trage die tatsächliche \`database_id\` ein. **Nicht** den Platzhalter stehen lassen.
6. Datenbanktabellen erstellen: \`npx wrangler d1 execute carlecool-approvals --remote --file=schema.sql\`.
7. Erzeuge lokal einen langen zufälligen Schlüssel, z.B.
   \`python3 -c "import secrets; print(secrets.token_urlsafe(48))"\`.
   Speichere ihn sicher. Im Cloudflare Worker: \`npx wrangler secret put APPROVAL_LINK_SECRET\`, dort **genau denselben Schlüssel** einsetzen.
8. In GitHub unter https://github.com/settings/personal-access-tokens eine **Fine-grained Personal Access Token** erstellen, der dem **Repository-Eigentümer** gehört und nur auf \`pcctradinginc-alt/carlecool-reels-automation\` zugreifen darf. Berechtigung **Issues: Read and write** (Metadata automatisch lesbar), möglichst kurze Laufzeit. Der Eigentümer ist entscheidend, da der existierende GitHub Actions Workflow ausschließlich seine Kommentare akzeptiert. Wenn das Repository unter einer Organisation statt dem persönlichen Konto liegt, muss die Authentifizierung/Gate vor Live-Betrieb angepasst werden.
9. Token **nur als Cloudflare Secret** hinterlegen: \`npx wrangler secret put GITHUB_APPROVAL_TOKEN\`. Nicht in GitHub-Dateien, Chatinhalte oder E-Mails einfügen.
10. Deploy: \`npx wrangler deploy\`. Notiere die reale HTTPS-Worker-URL, z.B. \`https://carlecool-approval.<dein-subdomain>.workers.dev\`. Das ist ein **Beispiel**, keine bereits eingerichtete URL.
11. In GitHub → Repository → Settings → Secrets and variables → Actions:
    - **Repository secret** \`APPROVAL_LINK_SECRET\` = derselbe zufällige Schlüssel aus Schritt 7.
    - **Repository variable** \`APPROVAL_BASE_URL\` = echte HTTPS-Worker-URL **ohne abschließenden Schrägstrich**.
12. Nächsten täglichen Review-Mail-Lauf starten. Die vier unterschiedlichen Links werden dann automatisch mit maximal 48 Stunden Gültigkeit erzeugt. Sie sind an das Freigabe-Issue, die GitHub-Run-ID und den SHA-256-Hash des Videos gebunden. Keine Links oder Geheimnisse in Screenshots oder öffentlich teilen.
13. **Zuerst den „Ablehnen und Gründe auswählen“-Link an einem Testentwurf prüfen.** Nur die Bestätigungsseite öffnen, nichts sollte passieren; beim expliziten zweiten Klick muss das entsprechende GitHub-Issue geschlossen werden und es darf kein TikTok-/Instagram-Post entstehen. Danach separate Veröffentlichungstests auf einem neuen Entwurf durchführen.

## Sicherheit

- GET-Anfragen verändern nichts, auch nicht beim automatischen Öffnen durch Mailscanner.
- POST erfordert den zweiten Klick und Bestätigungs-Checkbox sowie Same-Origin-Prüfung.
- HMAC-SHA256 schützt den Link vor Manipulation, Laufzeit 48 Stunden.
- Die D1-Tabelle verhindert per atomarem INSERT eine zweite Entscheidung für dieselbe Freigabe.
- Bei unklarer GitHub-API-Antwort wird **nicht** automatisch erneut gesendet; manuelle Prüfung ist notwendig.
- Die Links sind Besitznachweise: Jede Person, die die E-Mail samt Link erhält, könnte auf der Bestätigungsseite handeln. Schütze dein Postfach und leite die E-Mail nicht weiter. Es gibt *kein zusätzliches Login*.
- Bisherige Sicherheitsgates \`PUBLISH_ENABLED\`, \`ZERNIO_PUBLISH_ENABLED\`, \`COVERR_PUBLISH_PERMISSION_CONFIRMED\` und persönliche Videofreigabe bleiben in Kraft.
- Löschen/Verwerfen kann laufende oder bereits veröffentlichte Posts **nicht rückwirkend entfernen**; nur einen noch offenen, nicht veröffentlichten Entwurf.

## Hinweis zu früheren Mails

Bereits versendete E-Mails werden nicht nachträglich geändert. Nur nach Einrichtung erzeugte Review-Mails enthalten die vier direkt aufrufbaren Bestätigungslinks.

Quellen:
- https://developers.cloudflare.com/workers/
- https://developers.cloudflare.com/d1/worker-api/
- https://developers.cloudflare.com/d1/platform/limits/

## Song-Klicks (Audit, 13. 12.)

Der Worker zählt Klicks auf `https://<worker>/go/tt` (TikTok-Bio) und `/go/ig` (Instagram-Bio). Optional gibt es `/go/tt/<SoundCloud-Track-ID>`, wo ein Link pro Song möglich ist. Danach leitet er auf `SONG_LINK_URL` weiter (erlaubte Ziele: Spotify, SoundCloud, Apple Music).

Gespeichert wird nur die Summe pro Tag, Plattform und Track. IP-Adresse, Browserkennung, Cookies und Referrer werden nicht gespeichert. Link-Vorschau-Bots werden nicht mitgezählt.

Einmalig nötig:

1. Tabelle anlegen (bestehende Daten bleiben erhalten): `npx wrangler d1 execute carlecool-approvals --remote --file schema.sql`
2. Den Worker neu deployen.
3. Die Bio-Links in TikTok und Instagram auf die `/go/…`-Adressen umstellen.

Der Performance-Job holt die Zahlen mit einer signierten Abfrage, die zehn Minuten gilt, nach `data/song-clicks.json`. Er weist sie als „Song-Klicks pro 1.000 Views“ je Plattform aus. Mit einem gemeinsamen Bio-Link ist das eine Kennzahl auf Plattformebene, keine Zuordnung zu einzelnen Reels.
