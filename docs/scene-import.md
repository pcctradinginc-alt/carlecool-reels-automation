# Private scene imports

## Schnellstart für den Videoimport

**Wikimedia Commons.** In [Private scene import](https://github.com/pcctradinginc-alt/carlecool-reels-automation/actions/workflows/scene-import.yml)
auf **Run workflow** gehen, Branch **main** wählen. In **request** das folgende Beispiel
mit echten Angaben einfügen. Die beiden Bestätigungen nur bei geklärten Rechten setzen.

```json
{"url":"https://commons.wikimedia.org/wiki/File:NAME.webm","rights":"licensed","licence":"CC BY 4.0","licence_url":"https://commons.wikimedia.org/wiki/File:NAME.webm","attribution":"Name, Werktitel, Quelle, Lizenz","download_authorized":true,"consent":true,"director":"sport","theme":"running"}
```

Die Dateiseite muss zu einem einzelnen Originalvideo in WebM, MP4 oder MOV führen.
Der Import fragt die Commons-API nach Dateiadresse und Metadaten und speichert
verfügbare Lizenzangaben zusätzlich im privaten Index. Die Angaben ersetzen keine
Prüfung. Bei der Veröffentlichung die erforderlichen Credits und Änderungshinweise
selbst ergänzen. Für automatische Themenwahl director und theme weglassen.

**Direktlink.** Originale von upload.wikimedia.org im Pfad /wikipedia/commons/a/ab/Name.webm
werden direkt akzeptiert. Für andere vertrauenswürdige Hosts in den
[Actions-Variablen](https://github.com/pcctradinginc-alt/carlecool-reels-automation/settings/variables/actions)
SCENE_MEDIA_HOSTS auf die exakten Hostnamen setzen, z. B. cdn.example.org,video.example.org.
Im Beispiel nur die URL und Rechteangaben ersetzen. Keine Weiterleitungen.
Bei einem öffentlichen Git-Ticket für einen Direktlink zusätzlich `"public_url":true` setzen.
Nur öffentliche Angaben in Git und Actions eintragen. Private oder signierte URLs
ausschließlich über die private Inbox unten oder als lokale Datei verarbeiten.

**Eigene Datei am Mac.** [Projekt als ZIP](https://github.com/pcctradinginc-alt/carlecool-reels-automation/archive/refs/heads/main.zip)
laden und entpacken. [Homebrew](https://brew.sh) wird vorausgesetzt. Terminal öffnen,
`bash ` mit Leerzeichen eingeben, **Szenenimport.command** aus dem entpackten Ordner
ins Terminal ziehen und Enter drücken. Alternativ im Projektordner starten.

```bash
bash Szenenimport.command
```

Beim ersten Start installiert das Skript fehlende Werkzeuge und eine separate
Python-Umgebung unter ~/Library/Application Support/CarleCool. Für Modell und
Werkzeuge mehrere GB freien Platz einplanen. Den Film im Finder auswählen,
Rechte angeben, Profil und Thema eingeben oder mit Enter automatisch wählen.
Nur bei geklärten Rechten mit JA bestätigen. Einen [fein eingeschränkten Token](https://github.com/settings/personal-access-tokens/new)
nur für **carlecool-footage** mit **Contents → Read and write** verdeckt eingeben.
Der Token wird vom Programm nicht gespeichert. Das Actions-Secret steht auf dem
Mac nicht automatisch zur Verfügung. Niemals einen Token in den Chat eingeben.
Der Film bleibt auf dem Mac. Nur ausgewählte Clips und Index werden hochgeladen.
Die lokale Datei wird über ihren SHA-256-Wert im privaten Index zugeordnet.
Bei einem YouTube-Botcheck eine zulässig vorliegende lokale Kopie auswählen.

**Kontrolle.** Auf [private Releases](https://github.com/pcctradinginc-alt/carlecool-footage/releases)
nach scenes-v1-clips-* und scenes-v1-index schauen. Pro Film werden standardmäßig
bis zu 40 passende Clips von 3–12 Sekunden gespeichert. Bei 0 neuen Clips
die Zähler für Duplikate, Qualität, Text und Themenbezug prüfen. Die Freigabe
für eine Veröffentlichung erfolgt separat.


Send the source URL, permission to retrieve it, rights basis and confirmation that identifiable
people agreed to commercial social use. Optionally add the director and theme.
For licensed footage also include the licence name and HTTPS evidence. The owner or a
trusted agent submits a request after checking these declarations. This workflow does
not monitor chats. Never assume that someone else's compilation is cleared.

**Selbst ausgewähltes Material.** Für Lieferungen des Owners gelten die Geschmackswörter (Schnee, Glasfassade, Balkon ...)
nicht. Rechte, Einwilligung, Nacktheit, Minderjährige, KI-Bilder, Waffen und Politik werden weiter geprüft.

**Aufnahme aus Instagram, TikTok oder YouTube mit sichtbarer App.** In der Lieferliste `"app_recording": true` setzen.
Knöpfe, Zahlen und Caption werden dann durch den Zuschnitt entfernt und der Username gelesen. Eine Aufnahme im Format
eines ganzen Handybildschirms (mindestens 1,95-mal so hoch wie breit) wird auch ohne die Angabe so behandelt. Liegen von
derselben Aufnahme alte Schnitte mit App-Oberfläche im Archiv, legt eine erneute Lieferung saubere daneben. Regeln, Rechte
und das Korrekturformular: [creators.md](creators.md).

## One-time setup

### Free: private GitHub repository (recommended)

Clips are stored as release assets of the PRIVATE repository
`pcctradinginc-alt/carlecool-footage` (no extra provider, no storage fee for release
assets; up to 1,000 files per release, each below 2 GiB; clips are spread over 16
releases). When a release holds 950 files, new ones go to a further release of the same name with
`-part2`, `-part3` … (created by the code). Every file stays where it is, and all parts are read. The code refuses to read or write if that repository is not private.

1. Actions variables (already set): `CARLECOOL_SCENE_STORE=github`,
   `FOOTAGE_REPO=pcctradinginc-alt/carlecool-footage`.
2. Create a fine-grained personal access token: repository access *only*
   carlecool-footage, permission *Contents: Read and write*, nothing else.
   Save it as the Actions secret `FOOTAGE_TOKEN` of carlecool-reels-automation.
3. After checking that carlecool-footage is private, set `CARLECOOL_PRIVATE_SCENES=on`.

The token is passed only to the render step of the daily workflow and to the import
step; it never follows the signed download redirect, and no URL is logged.
A private inbox file can be added with
`gh release upload scenes-v1-inbox run-001.json -R pcctradinginc-alt/carlecool-footage`
(create the release once with `gh release create scenes-v1-inbox -R … --prerelease`).

### Alternative: S3 / R2 bucket

Use an access-controlled **private** S3 or R2 bucket without public read access.
Use the existing Actions variables STOCK_S3_BUCKET, S3_ENDPOINT_URL (for R2),
S3_REGION and secrets AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY. Grant ListBucket
for scene-import/v1/index/* and GetObject/PutObject for scene-import/v1/*.
Only after checking privacy, set CARLECOOL_PRIVATE_SCENES to on in Actions variables.
For direct links, set SCENE_MEDIA_HOSTS to comma-separated trusted exact hostnames
without spaces. No redirects. Use only hosts under your control.
The workflow never creates a bucket or changes its access policy. Storage and egress may cost money.

## Send one request

Use Actions → Private scene import → Run workflow on main. The input accepts the
name of a JSON file in the private bucket under scene-import/v1/inbox/ or the JSON
itself for public inputs. Treat workflow inputs, commits and logs as public.
For chat-triggered imports add one new data/scene-inbox/UNIQUE-NAME.json per job
on main. Never commit private links, tokens, personal details or private licences.
Prefer a reference such as {"inbox":"run-001.json"} for private inputs.
Only a new ticket file triggers processing. To repeat a failed job use manual dispatch.
The public ticket form is limited to public YouTube URLs. Never use a public ticket
without approval to make its contents public.

Example for an authorized original recording, with a placeholder ID:

```json
{
  "url": "https://youtu.be/XXXXXXXXXXX",
  "download_authorized": true,
  "rights": "own-recording",
  "consent": true,
  "director": "sport",
  "theme": "running"
}
```

For licensed material use rights=licensed, licence and licence_url. Omit director
and/or theme for automatic OpenCLIP matching across available profiles.
Only a single video per ticket. No playlists, login cookies or access bypass.
If YouTube blocks the runner, supply a permitted direct MP4 or WebM instead.
The runner accepts up to 4 GB and two hours, at least 720 px on the short side,
16–120 fps (early films run at 16–20 fps). Timeout is 150 minutes. Use shorter inputs for long compilations.

## Result and limitations

FFmpeg detects hard cuts. Scenes below 3.2 s are skipped, longer ones divided
into windows up to 12 s. Motion guides horizontal framing. OCR samples around
three frames per second, tries a tighter crop, then rejects remaining detected
text. No erasure of watermarks. Text, logos, cuts and subjects can be missed.
Review each preview before publication. Output is silent H.264, 720×1280,
up to 60 fps, capped at 480 MB per cut. No intermediate upload to ChatGPT.

The Actions summary reports accepted and rejected counts. Private clips are under
scene-import/v1/clips/ and catalogues under scene-import/v1/index/. Only indexed
clips are eligible. Failed uploads can leave unindexed files. The daily selection
uses a temporary overlay for the matching director/theme with the usual filters,
history and approval path. The public catalogue excludes private records.
Reel metadata can include opaque clip IDs, topics and a private evidence reference.
Remove an index from the private prefix to withdraw a batch before the next run.
An existing preview must be rejected separately. Import never publishes a reel.

### One bundle instead of hundreds of requests (GitHub storage)

GitHub allows 5,000 requests an hour for the account, shared by all runs and imports. Read file by
file, the archive took 638 of them (446 index and 182 movement files, 27 Dec) and four minutes.
`carlecool/scene_bundle.py` keeps exact copies of these files in one zip (release `scenes-v1-bundle`):

- The listing of the store decides. Removed files are not used, new files are read, and a copy counts
  only if its SHA-256 is the one GitHub lists for the file. Without a usable bundle every file is read.
- Every import and every movement backfill renews the bundle at its end. The three newest are kept.
  Only bundles can be deleted by the code; index, movement, inbox and clip files cannot.
- Count: `python -m carlecool.scene_bundle`. Write now: `python -m carlecool.scene_bundle --apply`, or
  start "Private scenes — measure movement" with `dry_run` off.

Tests: python -m pytest -q tests/test_scene_import.py (FFmpeg, Tesseract,
Python 3.11+, requirements.txt and pytest). The fixture uses a memory store and
a deterministic classifier. Production requires OpenCLIP weights and storage.
