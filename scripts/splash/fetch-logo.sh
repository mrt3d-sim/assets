#!/usr/bin/env bash
# Downloads the public MRT Jakarta logo once and records its provenance. Rebuilds use the committed copy.
set -euo pipefail

URL="https://www.jakartamrt.co.id/assets/logo-Dyhr3-Ve.png"
DOWNLOADED_AT="${DOWNLOADED_AT:-$(date -u +%Y-%m-%d)}"

cd "$(dirname "$0")/../.."
out="raw/brand"
mkdir -p "$out"
tmp="$(mktemp)"
curl -fsSL "$URL" -o "$tmp"
sha="$(shasum -a 256 "$tmp" | cut -d' ' -f1)"
bytes="$(wc -c < "$tmp" | tr -d ' ')"
mv "$tmp" "${out}/mrt-jakarta-logo.png"
printf '{\n  "url": "%s",\n  "downloadedAt": "%s",\n  "sha256": "%s",\n  "bytes": %s\n}\n' \
  "$URL" "$DOWNLOADED_AT" "$sha" "$bytes" > "${out}/mrt-jakarta-logo.json"
echo "OK: ${out}/mrt-jakarta-logo.png ${bytes} bytes sha256 ${sha}"
