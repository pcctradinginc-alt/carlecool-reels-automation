"""Resolve a single public Commons file page. Never follow arbitrary links."""
import re
from urllib.parse import unquote, urlsplit

import requests

HEADERS = {"User-Agent": "CarleCoolSceneImport/1.0 (https://github.com/pcctradinginc-alt/carlecool-reels-automation)"}
UPLOAD = "upload.wikimedia.org"
COMMONS = "commons.wikimedia.org"


def title(url):
    u = urlsplit(url)
    name = unquote(u.path)
    if (u.scheme != "https" or u.netloc.lower() != COMMONS
            or not re.fullmatch(r"/wiki/(?:File|Datei):[^|#?\x00-\x1f]+\.(?:webm|mp4|mov)", name, re.I)):
        raise ValueError("Expected one Commons File page")
    return "File:" + name.split(":", 1)[1]


def original(url):
    u = urlsplit(url)
    if (u.scheme != "https" or u.netloc.lower() != UPLOAD or u.query or u.fragment
            or not re.fullmatch(r"/wikipedia/commons/[a-f0-9]/[a-f0-9]{2}/[^/\\?#]+\.(?:webm|mp4|mov)",
                                unquote(u.path), re.I)):
        raise ValueError("Expected original Commons video")
    return url


def resolve(url, limit):
    params = {"action": "query", "format": "json", "formatversion": 2, "redirects": 1,
              "titles": title(url), "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
              "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist", "iiextmetadatalanguage": "en"}
    with requests.get("https://commons.wikimedia.org/w/api.php", params=params, headers=HEADERS,
                      allow_redirects=False, timeout=(10, 30)) as response:
        if response.status_code != 200:
            raise ValueError("Commons API unavailable")
        pages = response.json().get("query", {}).get("pages", [])
    if len(pages) != 1 or not pages[0].get("imageinfo"):
        raise ValueError("Commons file missing")
    info = pages[0]["imageinfo"][0]
    if not info["mime"].startswith("video/") or not 0 < info["size"] <= limit:
        raise ValueError("Invalid Commons video or size")
    # Keep reported metadata separately from the owner's evidence. Never render HTML.
    meta = info.get("extmetadata", {})
    evidence = {k: str(meta[k]["value"])[:500] for k in ("LicenseShortName", "LicenseUrl", "Artist")
                if k in meta and "value" in meta[k]}
    return original(info["url"]), evidence
