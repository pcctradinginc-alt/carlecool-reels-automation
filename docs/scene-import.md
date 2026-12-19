# Private scene imports

Send the source URL, permission to retrieve it, rights basis and confirmation that identifiable
people agreed to commercial social use. Optionally add the director and theme.
For licensed footage also include the licence name and HTTPS evidence. The owner or a
trusted agent submits a request after checking these declarations. This workflow does
not monitor chats. Never assume that someone else's compilation is cleared.

## One-time setup

### Free: private GitHub repository (recommended)

Clips are stored as release assets of the PRIVATE repository
`pcctradinginc-alt/carlecool-footage` (no extra provider, no storage fee for release
assets; up to 1,000 files per release, each below 2 GiB; clips are spread over 16
releases). The code refuses to read or write if that repository is not private.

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
Only a new file triggers processing. To repeat a failed job use manual dispatch.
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
23.5–120 fps. Timeout is 150 minutes. Use shorter inputs for long compilations.

## Result and limitations

FFmpeg detects hard cuts. Scenes below 2.25 s are skipped, longer ones divided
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

Tests: python -m pytest -q tests/test_scene_import.py (FFmpeg, Tesseract,
Python 3.11+, requirements.txt and pytest). The fixture uses a memory store and
a deterministic classifier. Production requires OpenCLIP weights and storage.
