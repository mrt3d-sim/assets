#!/usr/bin/env bash
# Vendors Archivo SemiBold + Condensed SemiBold (SIL OFL 1.1) from Omnibus-Type/Archivo at a pinned commit.
# Single source of the font sha256s.
set -euo pipefail

REPO_SHA="211127690e8ff106c36c935f7e5e697114cff103"
BASE="https://raw.githubusercontent.com/Omnibus-Type/Archivo/${REPO_SHA}"
SEMIBOLD_SHA256="6598b6ed816158767a7633bdfb01d78daf54cab4cd4d9d3cc0cfd995f4723083"
CONDENSED_SHA256="754eb469a0f6817ce5fddfd1928dca3df76a2b68d9f0bd4499ab4a4945a08691"
OFL_SHA256="108b4e57c9c796d3d38d0428ca7ee39de47ad93187302718d9b2d8864b9b716b"

cd "$(dirname "$0")/.."
out="vendor/fonts"
mkdir -p "$out"

fetch() {
  local path="$1" want="$2" tmp
  tmp="$(mktemp)"
  curl -fsSL "${BASE}/${path}" -o "$tmp"
  local got
  got="$(shasum -a 256 "$tmp" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    rm -f "$tmp"
    echo "sha256 mismatch for ${path}: got ${got}, want ${want}" >&2
    exit 1
  fi
  mv "$tmp" "${out}/$(basename "$path")"
}

fetch fonts/ttf/Archivo-SemiBold.ttf "$SEMIBOLD_SHA256"
fetch fonts/ttf/ArchivoCondensed-SemiBold.ttf "$CONDENSED_SHA256"
fetch OFL.txt "$OFL_SHA256"
echo "OK: fonts vendored in ${out}"
