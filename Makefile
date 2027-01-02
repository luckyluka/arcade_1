# ARCADE-1 — build the Libretro core, the Android cores, and the games.
#
# Scope (AGENTS.md): the active game SDK lives in src/sdk/, the CLI in
# src/cli/, and the asset compiler in tools/.
#
#   make                     -> arcade1_libretro.so (desktop core)
#   make android             -> both Android cores
#   make cli                 -> build/arcade1, the developer CLI
#   make game  G=flyover     -> games/flyover/flyover.arc1
#   make stage               -> W0 debug stage: .lvl -> stagec -> flyover_w0.arc1
#   make play                -> build the W0 stage and play it in the SDL3 window
#   make w0                  -> alias for make stage
#   make live  G=flyover     -> play it in an SDL3 window
#   make smoke G=flyover     -> 600-frame smoke run (exit 0)
#   make verify G=flyover    -> build + warnings + smoke + determinism
#   make clean               -> remove the build outputs (`make cli` restores)



.DEFAULT_GOAL := all

CC      ?= gcc
CFLAGS  ?= -std=c11 -Wall -Wextra -O2
CFLAGS  += -fPIC -Ideps/libretro -Isrc/arcade1
ZLIB_LIBS := -lz
LDFLAGS += -shared

TARGET  := arcade1_libretro.so
SRC     := src/arcade1/machine.c src/arcade1/memory.c src/arcade1/cpu.c \
           src/arcade1/exec.c src/arcade1/timer.c src/arcade1/video.c \
           src/arcade1/audio.c src/arcade1/rom.c src/arcade1/store.c \
           src/arcade1/project.c src/libretro/libretro.c

# Everything buildable lands here (gitignored): the CLI, the generated
# sdk_data.c, and whatever a run writes. Order-only ("|") so its presence
# never affects rebuild decisions.
TESTDIR := build

# Play window (`arcade1 run --live`): SDL3 is OPTIONAL — pkg-config
# decides. With SDL3 the CLI grows the window; without it the build is
# byte-for-byte the same surface minus --live, which then exits 3 with a
# clean message. src/cli/arcade1.c compiles both shapes from one source
# (ARCADE1_HAVE_SDL3 selects the real window or the stubs).
SDL3_CFLAGS := $(shell pkg-config --cflags sdl3 2>/dev/null)
SDL3_LIBS   := $(shell pkg-config --libs sdl3 2>/dev/null)
PLAY_CFLAGS := $(if $(strip $(SDL3_LIBS)),-DARCADE1_HAVE_SDL3 $(SDL3_CFLAGS))
PLAY_LIBS   := $(strip $(SDL3_LIBS))

all: $(TARGET)

$(TARGET): $(SRC)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $(SRC) $(ZLIB_LIBS)

# --- Android cross-builds (RetroArch on Google TV / Android TV) -------------
# The desktop rule above targets the host (x86-64 Linux). RetroArch on Android
# needs a core for the *device* ABI, and the ABI must match the installed
# RetroArch build: arm64-v8a (most Google TV devices and 64-bit RetroArch) or
# armeabi-v7a (32-bit devices / 32-bit RetroArch). The core is plain C11 with
# no host dependencies, so both cross-compile with only the NDK's clang:
#
#   make android          # both ABIs
#   make android-arm64    # -> arcade1_libretro_android_arm64.so
#   make android-arm      # -> arcade1_libretro_android_arm.so
#
# Install on the TV: copy the matching .so into the device's Downloads folder,
# then RetroArch -> Load Core -> Install or Restore a Core -> pick the file
# (Android only lets the app dlopen cores from its own private dir — see
# docs/experiments/android-libretro-core-install.md).
# API 21 is the minimum that supports arm64 (and is what RetroArch itself
# targets). ANDROID_NDK can be overridden to point at a different NDK.
ANDROID_NDK ?= $(shell ls -d $(HOME)/Android/Sdk/ndk/* 2>/dev/null | sort -V | tail -1)
NDK_LLVM    := $(ANDROID_NDK)/toolchains/llvm/prebuilt/linux-x86_64/bin
NDK_API     := 21
A64_CC      := $(NDK_LLVM)/aarch64-linux-android$(NDK_API)-clang
A32_CC      := $(NDK_LLVM)/armv7a-linux-androideabi$(NDK_API)-clang
A64_TARGET  := arcade1_libretro_android_arm64.so
A32_TARGET  := arcade1_libretro_android_arm.so

android: android-arm64 android-arm

android-arm64: $(A64_TARGET)
android-arm: $(A32_TARGET)

$(A64_TARGET): $(SRC)
	$(A64_CC) $(CFLAGS) -DARCADE1_V05 \
		-DARCADE1_WIDTH=960 -DARCADE1_HEIGHT=540 \
		$(LDFLAGS) -o $@ $(SRC) $(ZLIB_LIBS)

$(A32_TARGET): $(SRC)
	$(A32_CC) $(CFLAGS) -DARCADE1_V05 \
		-DARCADE1_WIDTH=960 -DARCADE1_HEIGHT=540 \
		$(LDFLAGS) -o $@ $(SRC) $(ZLIB_LIBS)

$(TESTDIR):
	@mkdir -p $(TESTDIR)

# --- Developer CLI: build/arcade1 -------------------------------------------
# The headless front end: `build/arcade1 build|run|test|capture|inspect|info`.
# It links ONLY src/arcade1 (no Libretro, no RetroArch, no GPU), so it runs
# identically everywhere. The guest SDK (crt0.S, link.ld and the headers) is
# compiled into it as string literals in generated $(SDK_DATA), sourced
# from src/sdk/.
CLI_BIN    := $(TESTDIR)/arcade1
CLI_SRC    := src/cli/arcade1.c src/arcade1/machine.c \
              src/arcade1/memory.c src/arcade1/cpu.c src/arcade1/exec.c \
              src/arcade1/timer.c src/arcade1/video.c src/arcade1/audio.c \
              src/arcade1/rom.c src/arcade1/store.c src/arcade1/project.c \
              src/arcade1/store_file.c src/cli/project_cmd.c \
              arcforge/c/sha256.c

SDK_FILES  := crt0.S link.ld arcade1.h gfx.h arcade1_map.h asset.h text.h project.h
SDK_DATA   := $(TESTDIR)/sdk_data.c

$(SDK_DATA): $(addprefix src/sdk/,$(SDK_FILES)) \
        src/arcade1/gen_sdk_data.awk src/arcade1/sdk_data.h | $(TESTDIR)
	@{ echo "/* GENERATED from src/sdk by gen_sdk_data.awk - do not edit. */"; \
	   echo '#include "sdk_data.h"'; \
	   for f in $(SDK_FILES); do \
	     echo "const char sdk_$$(printf '%s' $$f | tr . _ )[] ="; \
	     awk -f src/arcade1/gen_sdk_data.awk src/sdk/$$f; \
	     echo '    ;'; \
	   done; \
	   echo '/* The embedded set, in embed order — `arcade1 info` lists it. */'; \
	   echo 'const arcade1_sdk_file_t sdk_files[] = {'; \
	   for f in $(SDK_FILES); do \
	     echo "    { \"$$f\", sdk_$$(printf '%s' $$f | tr . _ ) },"; \
	   done; \
	   echo '};'; \
	   echo 'const unsigned sdk_file_count ='; \
	   echo '    (unsigned)(sizeof sdk_files / sizeof sdk_files[0]);'; \
	 } > $@.tmp && mv $@.tmp $@

$(CLI_BIN): $(CLI_SRC) src/arcade1/sdk_data.h $(SDK_DATA) \
        src/arcade1/state_hash.h | $(TESTDIR)
	$(CC) $(CFLAGS) $(PLAY_CFLAGS) -DARCADE1_V05 \
	    -DARCADE1_WIDTH=960 -DARCADE1_HEIGHT=540 \
	    -Isrc/arcade1 -Isrc/cli -Iarcforge/c \
	    -o $@ $(CLI_SRC) $(SDK_DATA) $(PLAY_LIBS) $(ZLIB_LIBS)

cli: $(CLI_BIN)

# M3c: stage 1 bggen demo ROM (dry assets + v2 container)
bggen-demo: cli build/packarc1
	cd spritegen && .venv/bin/python -m bggen.cli all stages/stage1.yaml --dry
	cd spritegen && .venv/bin/python -m bggen.cli pack stages/stage1.yaml --out build/
	cp spritegen/build/stage1_layers.h games/bggen_demo/stage1_layers.h
	$(GUEST_CC) $(GUEST_CFLAGS) -fsyntax-only \
	    -Isrc/sdk -Ispritegen/build -Igames/bggen_demo \
	    games/bggen_demo/bggen_demo.c
	build/arcade1 build games/bggen_demo/bggen_demo.c \
	    games/bggen_demo/bggen_demo.arc1
	python3 spritegen/build_bggen_demo.py \
	    games/bggen_demo/bggen_demo.arc1 \
	    spritegen/build/aset.bin \
	    games/bggen_demo/demo.arc1

bggen-demo-golden: bggen-demo
	build/arcade1 run games/bggen_demo/demo.arc1 \
	    --syms games/bggen_demo/bggen_demo.syms \
	    --input games/bggen_demo/demo_input.txt --frames 600 \
	    --vars ship_x,ship_y,far_acc,mid_acc,front_acc \
	    > build/bggen_demo.run1
	build/arcade1 run games/bggen_demo/demo.arc1 \
	    --syms games/bggen_demo/bggen_demo.syms \
	    --input games/bggen_demo/demo_input.txt --frames 600 \
	    --vars ship_x,ship_y,far_acc,mid_acc,front_acc \
	    > build/bggen_demo.run2
	cmp build/bggen_demo.run1 build/bggen_demo.run2

# v1/v2 ARC1 packer
build/packarc1: src/arcade1/packarc1.c src/arcade1/rom.c src/arcade1/memory.h src/arcade1/rom.h | $(TESTDIR)
	$(CC) $(CFLAGS) -I src/arcade1 -o $@ src/arcade1/packarc1.c src/arcade1/rom.c $(ZLIB_LIBS)

# Legacy v0.4 machine build: 480x270, 256-entry palette, 4-bpp sprites.
# Kept separate so v0.4 games/goldens can still be built and run.
CLI_V04_BIN  := $(TESTDIR)/arcade1-v04
$(CLI_V04_BIN): $(CLI_SRC) src/arcade1/sdk_data.h $(SDK_DATA) \
        src/arcade1/state_hash.h | $(TESTDIR)
	$(CC) $(CFLAGS) $(PLAY_CFLAGS) -Isrc/arcade1 -Isrc/cli -Iarcforge/c \
	    -o $@ $(CLI_SRC) $(SDK_DATA) $(PLAY_LIBS) $(ZLIB_LIBS)

cli-v04: $(CLI_V04_BIN)

# v0.5 is now the default machine; `cli` and `cli-v05` are the same binary.
cli-v05: $(CLI_BIN)

# --- Games ------------------------------------------------------------------
# G names a directory under games/ with a matching <G>.c. `verify` is the
# per-game gate AGENTS.md prescribes — it replaces the retired `make check`.
G        ?= flyover
GUEST_CC ?= riscv64-unknown-elf-gcc
GUEST_CFLAGS := -march=rv32im -mabi=ilp32 -Os -ffreestanding -nostdlib \
                -nostartfiles -msmall-data-limit=0 -Wall -Wextra -Wpedantic -DA2_SPRITES
GAME_DIR := games/$(G)
GAME_SRC := $(GAME_DIR)/$(G).c
GAME_ARC := $(GAME_DIR)/$(G).arc1
GAME_IN  := $(GAME_DIR)/demo_input.txt
# The determinism lock: what `verify` diffs between the two runs.
# A game may extend it (VARS_<game>); flyover's lock covers the
# weapons/pickup state (11.2), the section/boss state (11.3) and the
# shell state (11.4: paused, hi_score, accuracy).
VARS     := state,score,lives,kills,wave,px,py
VARS_flyover := $(VARS),power,shield,bombs,biome,n_boss,boss_hp,ev_i,ev_dropped,banner,paused,hi_score,hits_landed,shots
ifneq ($(VARS_$(G)),)
VARS     := $(VARS_$(G))
endif

# How long the demo session is, read from the game's own generator so it
# can never drift from demo_input.txt (card 11.4: verify runs the WHOLE
# session — title attract, pause, death, summary — not just 600 frames).
GAME_FRAMES := $(shell python3 $(GAME_DIR)/gen_attract.py --print-frames 2>/dev/null)
ifeq ($(GAME_FRAMES),)
GAME_FRAMES := 600
endif

game: $(CLI_BIN)
	$(CLI_BIN) build $(GAME_SRC) $(GAME_ARC)

smoke: game
	$(CLI_BIN) test $(GAME_ARC)

live: $(CLI_BIN)
	$(CLI_BIN) run $(GAME_ARC) --live

# W0 walking skeleton: compile w0_stage.lvl -> w0_stage.h and build the
# debug stage ROM (games/flyover/flyover_w0.arc1).  `make play` builds
# the same chain and opens the live SDL3 window.
stage: $(CLI_BIN)
	python3 games/flyover/build_w0.py

w0: stage

play: stage
	$(CLI_BIN) run games/flyover/flyover_w0.arc1 --live

verify: $(CLI_BIN)
	@if [ -f $(GAME_DIR)/level_lint.py ]; then python3 $(GAME_DIR)/level_lint.py $(GAME_DIR)/level.h; fi
	@if [ -f $(GAME_DIR)/gen_attract.py ]; then python3 $(GAME_DIR)/gen_attract.py --check; fi
	$(GUEST_CC) $(GUEST_CFLAGS) -fsyntax-only -Isrc/sdk \
	    -I$(GAME_DIR) $(GAME_SRC)
	$(CLI_BIN) build $(GAME_SRC) $(GAME_ARC)
	$(CLI_BIN) test $(GAME_ARC) > $(TESTDIR)/$(G).smoke
	$(CLI_BIN) run $(GAME_ARC) --input $(GAME_IN) --frames $(GAME_FRAMES) \
	    --var-every 60 --vars $(VARS) > $(TESTDIR)/$(G).run1
	$(CLI_BIN) run $(GAME_ARC) --input $(GAME_IN) --frames $(GAME_FRAMES) \
	    --var-every 60 --vars $(VARS) > $(TESTDIR)/$(G).run2
	@cmp $(TESTDIR)/$(G).run1 $(TESTDIR)/$(G).run2 \
	    && echo "verify [$(G)]: zero warnings, smoke exit 0, determinism OK ($(GAME_FRAMES) frames)"
	@tail -1 $(TESTDIR)/$(G).smoke
	@grep -m1 'paused=1' $(TESTDIR)/$(G).run1 || true
	@grep -m1 'state=2' $(TESTDIR)/$(G).run1 || true
	@if [ -f $(GAME_DIR)/struct_smoke.py ]; then \
	    python3 $(GAME_DIR)/struct_smoke.py; \
	fi

# Shmup v1: validate/build both fixtures, check warnings and smoke runs, assert
# the scripted win/loss/restart states, and compare both golden hash files.
SHMUP_DIR := games/shmup
SHMUP_ARC := build/shmup.arc1
SHMUP_TINY_ARC := build/shmup_tiny.arc1
SHMUP_TINY_SYMS := build/shmup_tiny-v1.syms
SHMUP_VARS := state,lives,player_hull,invuln,score,kills,enemies_alive,frame_no

test: test-shmup

test-shmup: $(CLI_BIN) build/packarc1
	sh $(SHMUP_DIR)/build.sh
	$(CLI_BIN) test $(SHMUP_TINY_ARC) --input $(SHMUP_DIR)/win_input.txt \
	    --frames 520 --strict --golden $(SHMUP_DIR)/golden_win.txt
	$(CLI_BIN) test $(SHMUP_ARC) --input $(SHMUP_DIR)/loss_input.txt \
	    --frames 2560 --strict --golden $(SHMUP_DIR)/golden_loss.txt
	@$(CLI_BIN) run $(SHMUP_TINY_ARC) --input $(SHMUP_DIR)/win_input.txt \
	    --frames 430 --strict --quiet --syms $(SHMUP_TINY_SYMS) \
	    --vars $(SHMUP_VARS) > $(TESTDIR)/shmup.win.vars
	@grep -qx 'var state = 2' $(TESTDIR)/shmup.win.vars
	@$(CLI_BIN) run $(SHMUP_TINY_ARC) --input $(SHMUP_DIR)/win_input.txt \
	    --frames 520 --strict --quiet --syms $(SHMUP_TINY_SYMS) \
	    --vars $(SHMUP_VARS) > $(TESTDIR)/shmup.restart.vars
	@grep -qx 'var state = 1' $(TESTDIR)/shmup.restart.vars
	@grep -qx 'var lives = 3' $(TESTDIR)/shmup.restart.vars
	@grep -qx 'var player_hull = 3' $(TESTDIR)/shmup.restart.vars
	@grep -qx 'var score = 0' $(TESTDIR)/shmup.restart.vars
	@grep -qx 'var kills = 0' $(TESTDIR)/shmup.restart.vars
	@$(CLI_BIN) run $(SHMUP_ARC) --input $(SHMUP_DIR)/loss_input.txt \
	    --frames 2560 --strict --quiet --syms build/shmup-v1.syms \
	    --vars $(SHMUP_VARS) > $(TESTDIR)/shmup.loss.vars
	@grep -qx 'var state = 3' $(TESTDIR)/shmup.loss.vars
	@grep -qx 'var lives = 0' $(TESTDIR)/shmup.loss.vars
	@grep -qx 'var player_hull = 0' $(TESTDIR)/shmup.loss.vars
	sh tests/shmup/editor_workflow.sh
	python3 tools/test_shmup_limits.py
	@echo "shmup: win/loss/restart/editor golden tests OK"

# Project Store: host unit tests, then the guest -> save -> pack round trip.
$(TESTDIR)/test_store: tests/project/test_store.c src/arcade1/store.c \
        src/arcade1/store.h src/arcade1/project.c src/arcade1/project.h \
        | $(TESTDIR)
	$(CC) $(CFLAGS) -g -fsanitize=address,undefined -o $@ \
	    tests/project/test_store.c src/arcade1/store.c src/arcade1/project.c

$(TESTDIR)/libretro_host: tests/project/libretro_host.c | $(TESTDIR)
	$(CC) $(CFLAGS) -o $@ tests/project/libretro_host.c -ldl

test-project: $(TESTDIR)/test_store $(TESTDIR)/libretro_host $(CLI_BIN) $(TARGET)
	$(TESTDIR)/test_store
	sh tests/project/roundtrip.sh

test-editor: $(CLI_BIN)
	sh tests/editor/input_chords.sh

# Removes the build outputs. `make cli` rebuilds the developer CLI.
clean:
	rm -f $(TARGET) $(A64_TARGET) $(A32_TARGET)
	rm -rf $(TESTDIR)

.PHONY: all clean cli cli-v04 cli-v05 game smoke live stage w0 play verify test test-shmup test-project test-editor \
        android android-arm64 android-arm
