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

if [ -n "$gcc_exec_prefix" ]; then
    GCC_EXEC_PREFIX="$gcc_exec_prefix" riscv64-unknown-elf-gcc \
        -march=rv32im -mabi=ilp32 -Os -ffreestanding -nostdlib \
        -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic \
        -fsyntax-only -Isrc/sdk games/shmup/shmup.c
    GCC_EXEC_PREFIX="$gcc_exec_prefix" build/arcade1 build \
        games/shmup/shmup.c build/shmup-v1.arc1
else
    riscv64-unknown-elf-gcc -march=rv32im -mabi=ilp32 -Os -ffreestanding \
        -nostdlib -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic \
        -fsyntax-only -Isrc/sdk games/shmup/shmup.c
    build/arcade1 build games/shmup/shmup.c build/shmup-v1.arc1
fi

dd if=build/shmup-v1.arc1 of=build/shmup.bin bs=1 skip=16 status=none
build/packarc1 build/shmup.bin build/shmup.aset build/shmup.arc1 --zlib
build/arcade1 test build/shmup.arc1