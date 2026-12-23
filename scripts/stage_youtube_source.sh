#!/usr/bin/env bash
# Owner's machine only: GitHub's runners get YouTube's bot check. Downloads ONE
# authorised (e.g. Creative Commons) YouTube video locally and puts it into the
# private footage repository's inbox; then dispatches the import with "stored".
# Needs: gh (logged in, access to the private repo), python3 -m yt_dlp.
# Usage: scripts/stage_youtube_source.sh <youtube-id> '<request json without url/stored>'
set -euo pipefail
vid="$1"; extra="$2"
[[ "$vid" =~ ^[A-Za-z0-9_-]{11}$ ]] || { echo "invalid YouTube id" >&2; exit 2; }
repo="${FOOTAGE_REPO:-$(gh variable get FOOTAGE_REPO)}"
[ "$(gh api "repos/$repo" --jq .private)" = true ] || { echo "footage repo must be private" >&2; exit 2; }
dir="$(mktemp -d)"; trap 'rm -rf "$dir"' EXIT
name="source-$vid.mp4"
python3 -m yt_dlp --ignore-config --no-playlist --no-progress --no-cache-dir \
  --max-filesize 1900M -f "bv[height<=1080][ext=mp4]/bv[height<=1080]/b[height<=1080]" \
  --remux-video mp4 -o "$dir/$name" -- "https://www.youtube.com/watch?v=$vid" >/dev/null
gh release view scenes-v1-inbox -R "$repo" >/dev/null 2>&1 || \
  gh release create scenes-v1-inbox -R "$repo" --prerelease --title scenes-v1-inbox --notes "private scene import inbox" >/dev/null
gh release upload scenes-v1-inbox "$dir/$name" -R "$repo" --clobber >/dev/null
req=$(python3 -c 'import json,sys; r=json.loads(sys.argv[1]); r.update(url="https://www.youtube.com/watch?v="+sys.argv[2], stored=sys.argv[3]); print(json.dumps(r))' "$extra" "$vid" "$name")
gh workflow run scene-import.yml --ref main -f request="$req"
echo "staged $name and dispatched the import"
