set -euo pipefail

root=/usr/local/lib/bd-codemode
source_dir=$(realpath "$(dirname "$0")")
toolchain=$(realpath "$1")
uv=$(realpath "$2")
test -x "$toolchain/blood"
test -d "$toolchain/std-store"
test -x "$uv"
if [[ -e $root || -L $root ]]; then
    echo "Move the previous $root installation aside before installing." >&2
    exit 1
fi
umask 022
mkdir -p /usr/local/lib
stage=$(mktemp -d /usr/local/lib/.bd-codemode.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
cd /
"$uv" --no-config venv --relocatable --python /usr/bin/python3 "$stage/venv"
"$uv" --no-config pip install --only-binary :all: --python "$stage/venv/bin/python" wasmtime==51.0.0
install -m 0644 "$source_dir"/{runner.py,compiler.py,guest.blood.txt,auto.blood.txt,yolo.blood.txt} "$stage/"
ln -s "$toolchain" "$stage/toolchain"
chmod 0755 "$stage"
mv -T "$stage" "$root"
trap - EXIT
