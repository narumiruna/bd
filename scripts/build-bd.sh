#!/usr/bin/env bash
set -euo pipefail

(
    if [[ "$(uname -s)" == Darwin ]] && command -v brew >/dev/null; then
        export BLOOD_CC="${BLOOD_CC:-$(brew --prefix llvm)/bin/clang}"
        export BLOOD_WASM_LD="${BLOOD_WASM_LD:-$(brew --prefix lld)/bin/wasm-ld}"
    fi
    BLOOD_CPU=-mno-simd128 blood build blood_script.main --target wasm32-wasip1 --release -o bin/blood-script.wasm
)
(
    cd pkg/codemode/host/engine
    cargo build --locked --release --target-dir target
)
blood build bd.main --release -o bin/bd
