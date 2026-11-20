#!/usr/bin/env bash
# Vendors Barlow SemiBold (OFL) from google/fonts at a pinned commit. Single source of the font sha256.
set -euo pipefail

REPO_SHA="869789e84da92782c144d83d69b64cec54905b5f"
BASE="https://raw.githubusercontent.com/google/fonts/${REPO_SHA}/ofl/barlow"
TTF_SHA256="86577cb32f8abe3673db53ca0f4221e6856751a4f6730c867e00f720f8bb1fc5"
OFL_SHA256="186d750eb496a4c17a76385f82be6aea2ac1cf2de074a811d63786cf374ea73f"

cd "$(dirname "$0")/.."
out="vendor/fonts"
mkdir -p "$out"

fetch() {
  local name="$1" want="$2" tmp
  tmp="$(mktemp)"
  curl -fsSL "${BASE}/${name}" -o "$tmp"
  local got
  got="$(shasum -a 256 "$tmp" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    rm -f "$tmp"
    echo "sha256 mismatch for ${name}: got ${got}, want ${want}" >&2
    exit 1
  fi
  mv "$tmp" "${out}/${name}"
}

fetch Barlow-SemiBold.ttf "$TTF_SHA256"
fetch OFL.txt "$OFL_SHA256"
echo "OK: fonts vendored in ${out}"
