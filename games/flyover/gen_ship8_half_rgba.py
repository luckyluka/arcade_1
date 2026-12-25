#!/usr/bin/env python3
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "ship8_half_assets.h"
OUT = HERE / "ship8_half_rgba.h"

text = SRC.read_text()
ids = re.findall(r"#define SHIP8_(\d+)_W", text)
# unique
ids = sorted(set(ids))

out = ["/* GENERATED: 32-bit RGBA ships (R,G,B,A), 0 alpha for index 0. */", ""]
for sid in ids:
    w = int(re.search(rf"#define SHIP8_{sid}_W (\d+)", text).group(1))
    h = int(re.search(rf"#define SHIP8_{sid}_H (\d+)", text).group(1))
    cm = re.search(rf"static const unsigned char ship8_{sid}_c\[\d+\] = \{{(.*?)\}};", text, re.S)
    data = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", cm.group(1))]
    pm = re.search(rf"static const unsigned int ship8_{sid}_pal_main\[256\] = \{{(.*?)\}};", text, re.S)
    pal = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{6,8})", pm.group(1))]
    assert len(data) == w*h
    assert len(pal) == 256
    out.append(f"#define SHIP8_{sid}_W {w}")
    out.append(f"#define SHIP8_{sid}_H {h}")
    out.append("")
    out.append(f"static const unsigned char ship8_{sid}_rgba[{w*h*4}] = {{")
    lines = []
    for i, idx in enumerate(data):
        if idx == 0:
            r,g,b,a = 0,0,0,0
        else:
            c = pal[idx]
            r,g,b = (c>>16)&255, (c>>8)&255, c&255
            a = 255
        lines.append(f"0x{r:02X},0x{g:02X},0x{b:02X},0x{a:02X},")
        if (i+1) % 8 == 0:
            out.append("    " + " ".join(lines)); lines = []
    if lines:
        out.append("    " + " ".join(lines))
    out.append("};")
    out.append("")

OUT.write_text("\n".join(out))
print("wrote", OUT)
