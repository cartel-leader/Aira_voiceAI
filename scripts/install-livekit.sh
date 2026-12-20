#!/bin/sh
set -eu
# Homebrew's relocatable Apple Silicon bottle, extracted inside this project only.
test "$(uname -sm)" = 'Darwin arm64' || { echo "This installer targets Apple Silicon Macs."; exit 1; }
mkdir -p .local
digest=38a7ee14bf3c71628e4f214be87f72a41f96d3a7aec01e7857cab388c24c4399
archive=.local/livekit.tar.gz
verify() { echo "$digest  $archive" | shasum -a 256 -c -; }
if ! test -f "$archive" || ! verify; then
    # Anonymous registry header for the public Homebrew bottle.
    curl -fsSL --retry 2 -H 'Authorization: Bearer QQ==' \
        "https://ghcr.io/v2/homebrew/core/livekit/blobs/sha256:$digest" -o "$archive"
fi
verify
tar -xzf "$archive" -C .local
.local/livekit/1.14.1/bin/livekit-server --version
