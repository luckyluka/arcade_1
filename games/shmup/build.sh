#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$root"

toolchain="$HOME/.local/opt/arcade1-riscv"
gcc_exec_prefix=
if ! command -v riscv64-unknown-elf-gcc >/dev/null 2>&1 &&
   [ -x "$toolchain/usr/bin/riscv64-unknown-elf-gcc" ]; then
    PATH="$toolchain/usr/bin:$toolchain/usr/riscv64-unknown-elf/bin:$PATH"
    gcc_exec_prefix="$toolchain/usr/lib/gcc/"
    export PATH
fi

mkdir -p build
make cli build/packarc1
python3 tools/validate_shmup_example.py --write-aset build/shmup.aset

warn_check() {
    src=$1
    if [ -n "$gcc_exec_prefix" ]; then
        GCC_EXEC_PREFIX="$gcc_exec_prefix" riscv64-unknown-elf-gcc \
            -march=rv32im -mabi=ilp32 -Os -ffreestanding -nostdlib \
            -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic \
            -fsyntax-only -Isrc/sdk -Igames/shmup "$src"
    else
        riscv64-unknown-elf-gcc -march=rv32im -mabi=ilp32 -Os -ffreestanding \
            -nostdlib -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic \
            -fsyntax-only -Isrc/sdk -Igames/shmup "$src"
    fi
}

build_rom() {
    src=$1
    stem=$2
    if [ -n "$gcc_exec_prefix" ]; then
        GCC_EXEC_PREFIX="$gcc_exec_prefix" build/arcade1 build \
            "$src" "build/${stem}-v1.arc1"
    else
        build/arcade1 build "$src" "build/${stem}-v1.arc1"
    fi
    dd if="build/${stem}-v1.arc1" of="build/${stem}.bin" bs=1 skip=16 status=none
    build/packarc1 "build/${stem}.bin" build/shmup.aset "build/${stem}.arc1" --zlib
}

warn_check games/shmup/shmup.c
warn_check games/shmup/shmup_tiny.c
warn_check games/shmup/shmup_stress.c
build_rom games/shmup/shmup.c shmup
build_rom games/shmup/shmup_tiny.c shmup_tiny
build_rom games/shmup/shmup_stress.c shmup_stress
build/arcade1 test build/shmup.arc1 >/dev/null
build/arcade1 test build/shmup_tiny.arc1 >/dev/null
build/arcade1 test build/shmup_stress.arc1 --frames 2 >/dev/null
