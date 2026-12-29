#!/usr/bin/env bash
set -euo pipefail

case "$(uname -sm)" in
    "Linux x86_64") target=linux-x86_64 ;;
    "Darwin arm64") target=macos-arm64; lipo bin/bd -verify_arch arm64 ;;
    *) echo "Unsupported release platform" >&2; exit 1 ;;
esac

archive="bd-$target.tar.gz"
cp pkg/codemode/host/engine/NOTICE bin/CODEMODE-NOTICE
cd bin
COPYFILE_DISABLE=1 tar -czf "$archive" bd CODEMODE-NOTICE
shasum -a 256 "$archive" > "$archive.sha256"
wc -c bd blood-script.wasm "$archive"
