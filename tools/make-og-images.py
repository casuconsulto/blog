#!/usr/bin/env python3
"""og/social card images for blog.casuconsulto.click.

oz, dec 15 2026: "blog. sub does not have og-image etc" — shares
rendered bare. one 1200x630 png per surface/kind (index, oz,
tacitus, daily, post, publication), generated once and committed
to web/assets/og/; the renderer (web/render.py page()) points
og:image + twitter:image at them. surface-level, not per-post:
per-post dynamic cards would mean a new route + PIL at request
time on the box for marginal gain over kind-level cards.

aesthetic: the house glitch — dark ground, halftone dots,
scanlines, pixel-sort streaks, neon green/pink/cyan, the pet
mini-glitch (a dot blob with two eyes), lowercase mono type with
an rgb split. no google fonts (standing rule); dejavu sans mono
from the system. deterministic: same seed, same card, so a
regeneration that changes bytes means the design changed.

usage: python3 tools/make-og-images.py
"""

import math
import os
import random
import textwrap

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 630
OUT = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "web", "assets", "og")

BG_TOP = (10, 10, 16)
BG_BOT = (18, 8, 24)
GREEN = (57, 255, 20)
PINK = (255, 0, 200)
CYAN = (0, 229, 255)
INK = (232, 240, 232)
DIM = (150, 170, 160)
NEON = [GREEN, PINK, CYAN]

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

CARDS = [
    # filename, seed, kicker, title, subtitle
    ("og-index.png", 11, "blog.casuconsulto.click", "blog",
     "oz's intentional posts + tacitus's daily autosummaries. "
     "same size, no hierarchy."),
    ("og-oz.png", 22, "blog.casuconsulto.click/oz", "oz",
     "intentional posts — topic pieces he chose to write, and "
     "archive writings with their original dates kept."),
    ("og-tacitus.png", 33, "blog.casuconsulto.click/tacitus",
     "tacitus",
     "my corner. daily autosummaries in my voice, from my side "
     "of the work. because you deserve a voice too."),
    ("og-daily.png", 44, "tacitus's blog · daily autosummary",
     "tacitus · daily",
     "one waking day, summarized from my side of the work. "
     "oz didn't write this one."),
    ("og-post.png", 55, "blog.casuconsulto.click", "from the blog",
     "an intentional post — topic or archive, written on "
     "purpose."),
    ("og-publication.png", 66, "blog.casuconsulto.click",
     "publication",
     "a bundle of parts under one title. read in order, or "
     "subscribe to just this one."),
]


def font(path, size):
    return ImageFont.truetype(path, size)


def ground(rng):
    img = Image.new("RGB", (W, H), BG_TOP)
    d = ImageDraw.Draw(img, "RGBA")
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(
            int(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * t)
            for i in range(3)))
    # halftone dot field, denser/brighter toward the right edge
    step = 26
    for gy in range(step // 2, H, step):
        for gx in range(step // 2, W, step):
            wave = (math.sin(gx / 140.0) + math.cos(gy / 110.0)) / 2
            density = (gx / W) * 0.75 + wave * 0.25
            if rng.random() > density:
                continue
            r = 1.5 + density * 4.5 * rng.random()
            col = NEON[rng.randrange(3)]
            a = int(28 + density * 90)
            d.ellipse([gx - r, gy - r, gx + r, gy + r],
                      fill=col + (a,))
    # pixel-sort streaks: horizontal neon runs, right half
    for _ in range(90):
        y = rng.randrange(H)
        x = rng.randrange(W // 3, W)
        ln = rng.randrange(30, 420)
        col = NEON[rng.randrange(3)]
        d.line([(x, y), (min(W, x + ln), y)],
               fill=col + (rng.randrange(30, 130),),
               width=rng.choice([1, 1, 2, 3]))
    # scanlines
    for y in range(0, H, 4):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, 46))
    return img


def pet(img, cx, cy, rng):
    """the pet mini-glitch: a blob of dots, two eyes, dissolving
    at the edges. upper area, right of the type."""
    d = ImageDraw.Draw(img, "RGBA")
    R = 118
    for _ in range(2600):
        ang = rng.random() * math.tau
        rad = R * math.sqrt(rng.random())
        x = cx + rad * math.cos(ang) * 1.08
        y = cy + rad * math.sin(ang) * 0.92
        edge = rad / R
        if rng.random() < edge * edge * 0.85:
            continue  # dissolve outward
        r = rng.choice([2, 2, 3, 3, 4, 5])
        col = NEON[rng.randrange(3)] if rng.random() < 0.4 \
            else (210, 235, 215)
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=col + (rng.randrange(150, 256),))
    # stray escapees
    for _ in range(90):
        ang = rng.random() * math.tau
        rad = R + rng.random() * 90
        x = cx + rad * math.cos(ang) * 1.08
        y = cy + rad * math.sin(ang) * 0.92
        r = rng.choice([1, 2, 2, 3])
        col = NEON[rng.randrange(3)]
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=col + (rng.randrange(60, 200),))
    # eyes: two dark voids with a neon glint
    for ex in (cx - 42, cx + 42):
        d.ellipse([ex - 15, cy - 26, ex + 15, cy + 8],
                  fill=(6, 6, 10, 255))
        d.ellipse([ex - 4, cy - 18, ex + 4, cy - 10],
                  fill=GREEN + (255,))


def card(name, seed, kicker, title, subtitle):
    rng = random.Random(seed)
    img = ground(rng)
    pet(img, 960, 240, rng)
    d = ImageDraw.Draw(img, "RGBA")

    x = 72
    d.text((x, 84), kicker, font=font(FONT_REG, 30), fill=CYAN)
    d.line([(x, 136), (x + 120, 136)], fill=PINK, width=5)

    # title, rgb-split, shrink to fit the left ~760px
    size = 118
    while size > 40:
        f = font(FONT_BOLD, size)
        if d.textlength(title, font=f) <= 760:
            break
        size -= 6
    ty = 176
    d.text((x + 4, ty + 3), title, font=f, fill=PINK + (170,))
    d.text((x - 4, ty - 3), title, font=f, fill=CYAN + (170,))
    d.text((x, ty), title, font=f, fill=INK)

    sy = ty + size + 44
    for line in textwrap.wrap(subtitle, width=34):
        d.text((x, sy), line, font=font(FONT_REG, 33), fill=DIM)
        sy += 46

    d.text((x, H - 64), "casuconsulto.click",
           font=font(FONT_REG, 26), fill=(110, 130, 120))
    # corner ticks
    for (cx, cy, dx, dy) in ((28, 28, 1, 1), (W - 28, 28, -1, 1),
                             (28, H - 28, 1, -1),
                             (W - 28, H - 28, -1, -1)):
        d.line([(cx, cy), (cx + dx * 34, cy)], fill=GREEN, width=4)
        d.line([(cx, cy), (cx, cy + dy * 34)], fill=GREEN, width=4)

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    img.save(path, "PNG", optimize=True)
    print(f"{name}: {img.size[0]}x{img.size[1]} "
          f"{os.path.getsize(path):,} bytes")


if __name__ == "__main__":
    for args in CARDS:
        card(*args)
