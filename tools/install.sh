#!/bin/sh
set -eu

main() {
    platform="$(uname -s)-$(uname -m)"
    case "$platform" in
        Linux-x86_64) target=linux-x86_64 ;;
        Darwin-arm64) target=macos-arm64 ;;
        *) echo "Unsupported platform: $platform" >&2; exit 1 ;;
    esac

    bindir="${HOME:?HOME is required}/.local/bin"
    mkdir -p "$bindir"
    cd "$bindir"
    if [ -d bd ]; then
        echo "$PWD/bd is a directory" >&2
        exit 1
    fi

    tmp=$(mktemp -d "$PWD/.bd-install.XXXXXXXX")
    trap 'rm -rf "$tmp"' EXIT
    cd "$tmp"
    base=https://github.com/narumiruna/bd/releases/latest/download
    archive="bd-$target.tar.gz"
    for file in "$archive" "$archive.sha256"; do
        curl -fsSL --proto '=https' -o "$file" "$base/$file"
    done

    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum "$archive")
    else
        actual=$(shasum -a 256 "$archive")
    fi
    read -r expected _ < "$archive.sha256"
    if [ "${actual%% *}" != "$expected" ]; then
        echo "SHA-256 verification failed for $archive" >&2
        exit 1
    fi
    tar -xOzf "$archive" bd > bd.new
    test -s bd.new
    chmod 755 bd.new
    if ! ./bd.new --help >/dev/null; then
        echo "Cannot run the downloaded bd. Kept the previous installation." >&2
        exit 1
    fi
    mv -f bd.new ../bd
    cd ..
    echo "Installed bd to $PWD/bd"
    case ":$PATH:" in
        *":$PWD:"*) ;;
        *) echo "Add this to your shell profile: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
    esac
}

main
