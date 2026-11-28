#!/usr/bin/env bash
# Fetch @relate/relate-wasm (pinned) from the npm registry, verify the registry's sha512 integrity, and self-host the
# files a page loads under site/wasm/. Run from the repo root.
set -euo pipefail
VER="1.4.0"
INTEGRITY="sha512-lpnuS2iPzUaQPXNw8TRU1d53BJ122KiiOx8RTQSPAoWQvbqUqHm1xRxWpFn1tHl79azYOh+Gsje4oDHzIOV9rw=="
URL="https://registry.npmjs.org/@relate/relate-wasm/-/relate-wasm-${VER}.tgz"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$URL" -o "$tmp/pkg.tgz"
got="sha512-$(openssl dgst -sha512 -binary "$tmp/pkg.tgz" | base64 | tr -d '\n')"
[ "$got" = "$INTEGRITY" ] || { echo "integrity mismatch: $got" >&2; exit 1; }
mkdir -p "$tmp/x" && tar -xzf "$tmp/pkg.tgz" -C "$tmp/x"
out="site/wasm"
rm -rf "$out" && mkdir -p "$out"
cp "$tmp/x/package/relate.js" "$tmp/x/package/relate_bg.wasm" "$tmp/x/package/trap.js" "$out/"
cp -R "$tmp/x/package/snippets" "$out/"
cp "$tmp/x/package/LICENSE"* "$out/" 2>/dev/null || true
echo "{\"package\":\"@relate/relate-wasm\",\"version\":\"$VER\",\"integrity\":\"$INTEGRITY\"}" > "$out/VERSION.json"
( cd "$out" && find . -type f ! -name SHA256SUMS | sort | xargs shasum -a 256 > SHA256SUMS )
echo "ok: $out ($(du -sh "$out" | cut -f1))"
