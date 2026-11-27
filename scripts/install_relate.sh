#!/usr/bin/env bash
# Install the pinned Relate CLI into .tools/relate-<version>/ (project-local; never touches ~/.local/bin).
# The three checks of Relate's own pinned install steps: the SHA256SUMS signature against the release signing key,
# the signed first line naming the release, and the binary's SHA-256.
set -euo pipefail
VERSION="${RELATE_VERSION:-1.4.0}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/.tools/relate-$VERSION"
if [ -x "$DEST/relate" ] && DO_NOT_TRACK=1 "$DEST/relate" --version | grep -q "v$VERSION"; then
  echo "relate $VERSION already at $DEST/relate"; exit 0
fi
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) ASSET=relate-darwin-arm64 ;;
  Darwin-x86_64) ASSET=relate-darwin-amd64 ;;
  Linux-aarch64|Linux-arm64) ASSET=relate-linux-arm64 ;;
  Linux-x86_64) ASSET=relate-linux-amd64 ;;
  *) echo "no relate $VERSION CLI for $(uname -s)-$(uname -m); read the committed evidence instead (README, Run it)" >&2; exit 2 ;;
esac
SIGNER=relate-release
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cd "$TMP"
BASE="https://github.com/relatedb/relate/releases/download/v$VERSION"
curl -sSfLO "$BASE/$ASSET"; curl -sSfLO "$BASE/SHA256SUMS"; curl -sSfLO "$BASE/SHA256SUMS.sig"
echo "$SIGNER ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHgv/GHY5mtv/HopH/J/T7KrTT7eOVFEG2ueT4iRKwbK $SIGNER" > allowed_signers
ssh-keygen -Y verify -f allowed_signers -I "$SIGNER" -n "$SIGNER" -s SHA256SUMS.sig < SHA256SUMS
test "$(head -n 1 SHA256SUMS)" = "# $SIGNER-version: v$VERSION"
if command -v sha256sum >/dev/null; then grep "  $ASSET\$" SHA256SUMS | sha256sum -c -
else grep "  $ASSET\$" SHA256SUMS | shasum -a 256 -c -; fi
mkdir -p "$DEST"
install -m 0755 "$ASSET" "$DEST/relate"
DO_NOT_TRACK=1 "$DEST/relate" --version | head -n 1
