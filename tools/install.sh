#!/bin/sh
set -eu

main() {
    platform="$(uname -s)-$(uname -m)"
    if [ "$platform" != Linux-x86_64 ]; then
        echo "Unsupported platform: $platform. This installer requires Linux x86-64." >&2
        exit 1
    fi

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
    archive=bd-linux-x86_64.tar.gz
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
    mv -f bd.new ../bd
    cd ..
    echo "Installed bd to $PWD/bd"
    case ":$PATH:" in
        *":$PWD:"*) ;;
        *) echo "Add this to your shell profile: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
    esac
}

main
