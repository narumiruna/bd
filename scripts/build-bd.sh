#!/usr/bin/env bash
set -euo pipefail

(
    if [[ "$(uname -s)" == Darwin ]]; then
        if [[ -z ${BLOOD_CC:-} ]] && llvm=$(brew --prefix llvm 2>/dev/null) && [[ -x "$llvm/bin/clang" ]]; then
            export BLOOD_CC="$llvm/bin/clang"
        fi
        if [[ -z ${BLOOD_WASM_LD:-} ]]; then
            if lld=$(brew --prefix lld 2>/dev/null) && [[ -x "$lld/bin/wasm-ld" ]]; then
                export BLOOD_WASM_LD="$lld/bin/wasm-ld"
            elif ! command -v wasm-ld >/dev/null && libdir=$(rustc --print target-libdir 2>/dev/null); then
                linker="${libdir%/lib}/bin/gcc-ld/wasm-ld"
                if [[ -x "$linker" ]]; then
                    export BLOOD_WASM_LD="$linker"
                fi
            fi
        fi
    fi
    BLOOD_CPU=-mno-simd128 blood build blood_script.main --target wasm32-wasip1 --release -o bin/blood-script.wasm
)
(
    cd pkg/codemode/host/engine
    cargo build --locked --release --target-dir target
)
blood build bd.main --release -o bin/bd
