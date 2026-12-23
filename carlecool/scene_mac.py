"""Interactive local import. An Actions request can never name a local file."""
import getpass
import os
from pathlib import Path
import subprocess
import sys

from . import directors, scene_import
from .scene_store_github import GitHubReleases

REPO = "pcctradinginc-alt/carlecool-footage"


def choose():
    result = subprocess.run(
        ["osascript", "-e", 'POSIX path of (choose file with prompt "Film für das private Szenenarchiv auswählen")'],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise KeyboardInterrupt
    return Path(result.stdout.rstrip("\n"))


def main():
    if not sys.stdin.isatty() or os.getenv("GITHUB_ACTIONS"):
        raise ValueError("Interaktives Terminal erforderlich")
    if len(sys.argv) > 2:
        raise ValueError("Bitte nur eine Datei auswählen")
    path = Path(sys.argv[1]).expanduser() if len(sys.argv) == 2 else choose()
    scene_import.validate_media(path)
    rights = input("Eigene Aufnahme (1) oder lizenziert (2)? ").strip()
    if rights not in ("1", "2"):
        raise ValueError("Keine Rechteangabe")
    job = {"rights": "own-recording" if rights == "1" else "licensed"}
    if rights == "2":
        job.update(licence=input("Lizenzname: ").strip(),
                   licence_url=input("Öffentlicher HTTPS-Lizenznachweis: ").strip(),
                   attribution=input("Urheber und Quellenangabe: ").strip())
    profiles = directors.load_all()
    director = input("Regieprofil (Enter für automatisch, z. B. sport): ").strip()
    if director:
        if director not in profiles:
            raise ValueError("Unbekanntes Profil. Auswahl: " + ", ".join(sorted(profiles)))
        job["director"] = director
        themes = profiles[director].get("themes") or {}
        theme = input("Thema (Enter für automatisch, " + ", ".join(sorted(themes)) + "): ").strip()
        if theme:
            if theme not in themes:
                raise ValueError("Unbekanntes Thema")
            job["theme"] = theme
    if input("Verarbeitung, privater Clip-Upload und kommerzielle Nutzung erlaubt, "
             "Einwilligungen erkennbarer Personen geklärt? Zum Bestätigen JA eingeben: ").strip() != "JA":
        raise KeyboardInterrupt
    job.update(download_authorized=True, consent=True)
    scene_import.validate_rights(job)
    token = os.environ.pop("FOOTAGE_TOKEN", "").strip() or getpass.getpass("GitHub-Token für carlecool-footage (verdeckt): ").strip()
    client = GitHubReleases(REPO, token)
    print("Privater Speicher verbunden. Analyse läuft. Beim ersten Start werden Modelldaten geladen.", flush=True)
    stats = scene_import.run(job, client, REPO, local_file=path)
    print("Neue Clips:", stats.get("accepted", 0), "· Duplikate:", stats.get("duplicate", 0))
    print("Details:", stats)
    return 0 if stats.get("accepted") or stats.get("duplicate") else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("Import abgebrochen.")
    except (RuntimeError, ValueError) as exc:
        sys.exit(f"Import fehlgeschlagen: {exc}")
    except Exception as exc:
        sys.exit("Import fehlgeschlagen: " + type(exc).__name__)
