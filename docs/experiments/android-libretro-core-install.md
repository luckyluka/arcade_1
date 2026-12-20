# Android/RetroArch: installing the core on a TV, and why flyover would not load

**Date:** 2026-12-19 · **Symptom:** `flyover.arc1` → `[Content] Failed to
load content.` on a Google TV (TCL G03_4K_GB, Android 11, RetroArch 1.22.2,
git 69a4f0e), while `platformer.arc1` ran fine on the same core.

## 1. The core on the TV was stale, not the file

The log's first line about the core settles it:

```
[Core] Geometry: 320x240, Aspect: 1.333, FPS: 60.00, ...
```

The current machine is **480x270** (`ARCADE1_WIDTH`/`ARCADE1_HEIGHT` in
`src/arcade1/machine.h`), so the installed core predated commit `3551898`
(2026-10-17, memory map v0.2) — the same commit that raised
`ARCADE1_ROM_SIZE` from **`0x1000` (4 KiB) to `0x40000` (256 KiB)**.

`retro_load_game` does `if (rom_size > ARCADE1_ROM_SIZE) return false;`:

| image | payload | fits in the stale core's 4 KiB? |
|---|---|---|
| `platformer.arc1` | 2404 B | yes → ran |
| `flyover.arc1` | **40428 B** | no → `[Content] Failed to load content.` ×3 |

The file was never at fault: `flyover.arc1` on the TV was byte-identical to
the local build (md5 `aa71e75a1fb26560eaecedf2d9687f4d`, 40444 B, valid ARC1
header). **Check `Geometry:` in the log before suspecting a transfer.**

Fix: `make android-arm` → `arcade1_libretro_android_arm.so` (34416 B, ELF
32-bit ARM EABI5), install it (§2). Afterwards the log reads
`Geometry: 480x270` and the game loads.

## 2. Android only lets the app `dlopen` cores from its own private dir

The linker says so, verbatim:

```
E linker : library ".../arcade1_libretro_android_arm.so"
  needed or dlopened by ".../lib/arm/libretroarch-activity.so"
  is not accessible for the namespace:
  [name="classloader-namespace", ...,
   permitted_paths="/data:/mnt/expand:/data/user/0/com.retroarch"]
```

So a core is loadable from `/data/user/0/com.retroarch/` **only**, and that
directory is app-private: `adbd cannot run as root in production builds`, no
`su`, the app is not debuggable (`run-as` refused). Every path adb *can*
write fails:

| pushed to | result |
|---|---|
| `/sdcard/...`, `/storage/emulated/0/...` | `not accessible for the namespace` |
| `/data/local/tmp/` | `avc: denied { execute } for path=... tclass=file` (SELinux, `shell_data_file`) |

**The only writer is RetroArch itself:** Load Core → *Install or Restore a
Core* → pick the `.so` from Downloads. That is the 4-key manual step, and it
overwrites the stale core of the same name. The file must be somewhere the
file picker can see it (`/sdcard/Download/` and
`/storage/emulated/0/RetroArch/downloads/` both work).

## 3. adb cannot drive RetroArch's menu (so it cannot be automated)

Injected keys reach the system — `input keyevent 3` moves the launcher — but
never RetroArch's menu. Every route was tried and verified by **pixel-band
diffs** of screencaps, not by trusting a render:

- `input keyevent` (keyboard, `dpad`, `gamepad` sources): no selection moved.
- `sendevent /dev/input/event3`: `Permission denied` despite group `input`
  (SELinux).
- an autoconfig profile for the injected `Virtual (0/0)` device did bind —
  `[Autoconf] Virtual configured in port 2` — but the menu reads port 0;
  `input_player1_joypad_index` 1/2/3 did not change that.
- launching with `--es ROM ... --es LIBRETRO ...`: the `LIBRETRO` extra *is*
  honored (logcat: `[ENV] Libretro path: ...`), but then either the
  namespace error above or a crash —
  `Scudo ERROR: misaligned pointer when deallocating address ...` in
  `rarch_main`.

Conclusion: **do not try to automate the install; do the four keys by hand.**

## Checklist for the next core update

1. `make android-arm` (or `android-arm64` — match the installed RetroArch's
   ABI; this device is 32-bit).
2. Push the `.so` to `/sdcard/Download/` and the game to
   `/storage/emulated/0/RetroArch/downloads/`.
3. RetroArch → Load Core → Install or Restore a Core → the `.so`.
4. Load Content → the `.arc1`.
5. Confirm in the log: `Geometry: 480x270`, no `Failed to load content`.

If it fails again, the first line to read is `[Core] Geometry:` — it dates
the installed core instantly.
