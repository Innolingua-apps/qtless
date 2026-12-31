#!/usr/bin/env bash
# Build qtless/web/vendor/codemirror/cm.js, one minified ES module.
# Developer-time only: needs node and network for `npm ci`; the page loads the result offline.
# Versions are pinned in scripts/codemirror/package.json and package-lock.json.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$here/codemirror/package.json" "$here/codemirror/entry.js" "$work/"
[ -f "$here/codemirror/package-lock.json" ] && cp "$here/codemirror/package-lock.json" "$work/"
cd "$work"
if [ -f package-lock.json ]; then npm ci --ignore-scripts --no-audit --no-fund; else npm install --no-audit --no-fund; fi
cp package-lock.json "$here/codemirror/package-lock.json"
out="$repo/qtless/web/vendor/codemirror"
mkdir -p "$out"
./node_modules/.bin/esbuild entry.js --bundle --format=esm --minify --legal-comments=none \
  --outfile="$out/cm.js"
cp node_modules/codemirror/LICENSE "$out/LICENSE"
# The bundle drops licence comments: update qtless/web/vendor/THIRD_PARTY_NOTICES.md to match the lock file.
echo "update qtless/web/vendor/THIRD_PARTY_NOTICES.md if package-lock.json changed"
ls -l "$out/cm.js"
