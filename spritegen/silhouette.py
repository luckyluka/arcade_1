import random, sys
from pathlib import Path
from PIL import Image, ImageDraw

S, CX = 512, 256
FILL, BG = (150, 150, 160), (255, 0, 255)

def draw(d, half):
    """half = outline of the RIGHT half as (dx, y), from nose (dx=0) to tail (dx=0)."""
    half = [(max(0, x), min(max(y, 6), 506)) for x, y in half]
    d.polygon([(CX + x, y) for x, y in half], fill=FILL)
    d.polygon([(CX - x, y) for x, y in half], fill=FILL)

def canard(r, top, s):
    y = top + r.randint(60, 110)
    t = s + r.randint(35, 70)
    return [(s * 0.6, y - 25), (t, y + r.randint(10, 30)), (t - 6, y + r.randint(36, 52)), (s, y + r.randint(50, 70))]

def tail_block(r, ew, bot):
    n = r.randint(8, 26)
    return [(ew, bot), (ew * r.uniform(0.35, 0.6), bot), (ew * r.uniform(0.3, 0.5), bot - n), (0, bot - n)]

def raptor(r):                      # swept-back blade wings
    top, bot = r.randint(24, 60), r.randint(440, 484)
    s = r.randint(20, 32); y1 = r.randint(180, 240)
    tip = r.randint(170, 242); ytip = r.randint(370, 430); cw = r.randint(24, 46)
    rx = s + r.randint(26, 52); ry = ytip - r.randint(10, 50)
    ew = s * r.uniform(0.7, 0.95)
    pts = [(0, top), (s * 0.45, top + r.randint(60, 90))]
    if r.random() < .55: pts += canard(r, top, s)
    pts += [(s, y1), (tip, ytip), (tip - 8, ytip + cw), (rx, ry), (ew + 8, ry + 24)]
    pts += tail_block(r, ew, bot)
    return pts

def viper(r):                       # forward-swept wings
    top, bot = r.randint(30, 70), r.randint(430, 480)
    s = r.randint(18, 30); y1 = r.randint(280, 340)
    tip = r.randint(150, 225); ytip = y1 - r.randint(60, 130); cw = r.randint(30, 55)
    pts = [(0, top), (s * 0.5, top + r.randint(60, 100)), (s + 4, y1 - 30),
           (tip, ytip), (tip - 4, ytip + cw), (s + 22, y1 + r.randint(60, 90)), (s * 1.3, bot - 40)]
    pts += tail_block(r, s * 0.85, bot)
    return pts

def stacked(r):                     # two wing pairs
    top, bot = r.randint(28, 60), r.randint(440, 484)
    s = r.randint(20, 30)
    y1 = r.randint(150, 190); t1 = r.randint(90, 130); sw1 = r.randint(50, 90); c1 = r.randint(25, 40)
    y2 = y1 + sw1 + c1 + r.randint(10, 40)
    t2 = r.randint(190, 242); sw2 = r.randint(70, 130); c2 = r.randint(28, 50)
    pts = [(0, top), (s * 0.45, top + r.randint(60, 90)),
           (s, y1), (t1, y1 + sw1), (t1 - 6, y1 + sw1 + c1), (s + 6, y1 + sw1 + c1 + 8),
           (s + 6, y2), (t2, y2 + sw2), (t2 - 8, y2 + sw2 + c2), (s + r.randint(20, 40), y2 + sw2 + c2 - 30)]
    pts += tail_block(r, s * 0.9, bot)
    return pts

def manta(r):                       # wide toothed trailing edge
    top, bot = r.randint(60, 110), r.randint(400, 450)
    s = r.randint(26, 40); y1 = r.randint(170, 220)
    tip = r.randint(215, 245); ytip = y1 + r.randint(80, 140)
    pts = [(0, top), (s * 0.7, top + r.randint(50, 80)), (s + 4, y1), (tip, ytip)]
    k = r.randint(2, 4); base = ytip + r.randint(10, 30)
    ex = s * 1.1; dy = r.randint(22, 44)
    for i in range(k):
        xx = tip - (tip - ex) * (i + 1) / (k + 1)
        pts += [(xx + 8, base + dy), (xx, base)]
    pts += [(ex, base + 20)]
    pts += tail_block(r, ex * 0.8, bot)
    return pts

def gunship(r):                     # stepped armoured hull
    top, bot = r.randint(50, 90), r.randint(420, 470)
    w = r.randint(80, 130); y1 = r.randint(150, 200)
    pts = [(0, top), (w * 0.3, top + 24), (w * 0.55, y1 - 20), (w * 0.75, y1),
           (w, y1 + 24), (w, y1 + r.randint(70, 110)), (w * 0.8, y1 + r.randint(110, 150)),
           (w * 0.95, y1 + r.randint(150, 190)), (w * 0.9, bot - 50), (w * 0.6, bot)]
    pts += [(w * 0.3, bot), (w * 0.25, bot - 24), (0, bot - 24)]
    return pts

def dagger(r):                      # long needle nose, small rear wings
    top, bot = r.randint(14, 30), r.randint(450, 490)
    s = r.randint(14, 22); y1 = r.randint(300, 350)
    tip = r.randint(100, 160); ytip = bot - r.randint(0, 30)
    pts = [(0, top), (s * 0.35, top + 140), (s, y1), (tip, ytip), (tip - 6, ytip + 16),
           (s + 16, bot - 40)]
    pts += tail_block(r, s * 1.1, bot)
    return pts

def twinpod(r):                     # swept wings with rear engine pods
    top, bot = r.randint(30, 70), r.randint(440, 484)
    s = r.randint(20, 30); y1 = r.randint(190, 240)
    tip = r.randint(180, 238); ytip = r.randint(340, 390); cw = r.randint(24, 40)
    p0 = s + r.randint(26, 40); p1 = p0 + r.randint(22, 36)
    ry = ytip - r.randint(10, 30)
    pts = [(0, top), (s * 0.45, top + r.randint(60, 90)), (s, y1), (tip, ytip), (tip - 8, ytip + cw),
           (p1, ry), (p1, bot), (p0, bot), (p0, ry + 50), (s * 0.8, ry + 50)]
    pts += tail_block(r, s * 0.7, bot - 20)
    return pts

def crescent(r):                    # swept-forward arc wings
    top, bot = r.randint(70, 120), r.randint(420, 470)
    s = r.randint(18, 28); y1 = r.randint(300, 350)
    tip = r.randint(200, 245); ytip = r.randint(120, 190)
    pts = [(0, top), (s * 0.6, top + 80), (s + 6, y1 - 60), (tip, ytip), (tip - 4, ytip + 18),
           (s + 40, y1 - 10), (s + 36, y1 + 40), (s + 8, bot - 60)]
    pts += tail_block(r, s * 0.9, bot)
    return pts

KINDS = [raptor, viper, stacked, manta, gunship, dagger, twinpod, crescent]

n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
start = int(sys.argv[2]) if len(sys.argv) > 2 else 0
out_dir = Path("silhouettes"); out_dir.mkdir(exist_ok=True)

with open(out_dir / "index.txt", "a") as idx:
    for k in range(start, start + n):
        r = random.Random(k)
        fn = KINDS[k % len(KINDS)]
        im = Image.new("RGB", (S, S), BG)
        draw(ImageDraw.Draw(im), fn(r))
        im.save(out_dir / f"sil_{k}.png")
        idx.write(f"sil_{k}.png\t{fn.__name__}\n")
print(f"wrote {n} silhouettes to {out_dir}/ (types listed in index.txt)")