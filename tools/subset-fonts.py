#!/usr/bin/env python3
"""subset the vendored nerd fonts for the blog (oz, dec 15 2026:
"blog fonts cause huge jump/layout shift").

root cause: every vendored face is an unsubsetted nerd font,
~1.0-1.25mb / ~11-12k glyphs (mostly private-use icons a blog
post never renders), declared font-display:swap with no preload
in the vendored themes-hub.css, and only discovered after that
269kb stylesheet downloads. text paints in ui-monospace
(~0.60em advance), then re-wraps wholesale when the real face
lands (shuretechmono 0.54em, bigblueterm 0.667em) — the jump.

fix: a latin+symbols subset per face (7-30kb), declared in
site.css under a "<family> Subset" name with a unicode-range,
first in every stack. glyphs outside the range fall through to
the full vendored face (still there, downloads only if a post
actually uses such a glyph), then a metric-matched local
fallback, then ui-monospace. gohu is already 20kb and symbols
is fallback-only, so neither gets a subset.

usage: python3 tools/subset-fonts.py [--css]
  regenerates web/assets/fonts/*-subset.woff2 and prints sizes;
  --css also prints the site.css block (faces + stacks) with
  fallback metrics computed from the real fonts, to paste
  between the font-jump markers in web/assets/site.css.
needs fonttools + brotli (vm has both).
"""

import os
import sys

from fontTools import subset
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "..", "web", "assets", "fonts")

# slug -> (family, [(weight, file), ...]); mirrors the vendored
# @font-face set in web/assets/shared/css/themes-hub.css minus
# gohu (already small) and symbols (fallback-only).
FACES = [
    ("bigblueterm", "BigBlueTerm437 Nerd Font Mono",
     [(400, "bigblueterm-regular.woff2")]),
    ("shuretechmono", "ShureTechMono Nerd Font Mono",
     [(400, "shuretechmono-regular.woff2")]),
    ("proggyclean", "ProggyClean Nerd Font Mono",
     [(400, "proggyclean-regular.woff2")]),
    ("3270", "3270 Nerd Font Mono",
     [(400, "3270-regular.woff2")]),
    ("lekton", "Lekton Nerd Font Mono",
     [(400, "lekton-regular.woff2"), (700, "lekton-bold.woff2")]),
    ("daddytimemono", "DaddyTimeMono Nerd Font Mono",
     [(400, "daddytimemono-regular.woff2")]),
    ("hack", "Hack Nerd Font Mono",
     [(400, "hack-regular.woff2"), (700, "hack-bold.woff2")]),
    ("fantasquesansm", "FantasqueSansM Nerd Font Mono",
     [(400, "fantasquesansm-regular.woff2"),
      (700, "fantasquesansm-bold.woff2")]),
    ("mononoki", "Mononoki Nerd Font Mono",
     [(400, "mononoki-regular.woff2"),
      (700, "mononoki-bold.woff2")]),
    ("heavydata", "HeavyData Nerd Font",
     [(400, "heavydata-regular.woff2")]),
    ("departuremono", "DepartureMono Nerd Font Mono",
     [(400, "departuremono-regular.woff2")]),
    ("monoid", "Monoid Nerd Font Mono",
     [(400, "monoid-regular.woff2"), (700, "monoid-bold.woff2")]),
]

# latin, latin-ext, combining marks, ipa-ish, punctuation,
# currency, letterlike, arrows, math, tech, enclosed, box/block/
# geometric, misc symbols + dingbats, cjk punctuation, variation
# selectors, fullwidth. everything a post plausibly sets; the
# rest (nerd-font private use, other scripts) falls through to
# the full face.
RANGES = [  # contiguous runs merged, same coverage
    (0x0000, 0x036F), (0x1E00, 0x1EFF), (0x2000, 0x20BF),
    (0x2100, 0x214F), (0x2190, 0x23FF), (0x2460, 0x27BF),
    (0x2B00, 0x2BFF), (0x3000, 0x303F), (0xFE00, 0xFE0F),
    (0xFE20, 0xFE2F), (0xFF00, 0xFFEF),
]
UNICODE_RANGE = ",".join(
    f"U+{a:04X}-{b:04X}" for a, b in RANGES)

# advance of the ui-monospace fallbacks this is tuned against
# (sf mono / menlo / liberation mono / dejavu sans mono all sit
# at ~0.60em; consolas is narrower, ~0.55em, so windows gets a
# closer-but-not-exact match — still far better than unadjusted).
FALLBACK_ADVANCE = 0.60
FALLBACK_LOCALS = ('local("SF Mono"),local("Menlo"),'
                   'local("Consolas"),local("Liberation Mono"),'
                   'local("DejaVu Sans Mono")')


def subset_file(src, dst):
    opts = subset.Options(
        flavor="woff2", hinting=False,
        notdef_outline=True, recalc_bounds=True,
        name_IDs=[1, 2, 4, 6, 16, 17])
    font = subset.load_font(src, opts)
    ss = subset.Subsetter(options=opts)
    ss.populate(unicodes=[c for a, b in RANGES
                          for c in range(a, b + 1)])
    ss.subset(font)
    font.save(dst)


def metrics(path):
    """(advance, ascent, descent) as em fractions, descent < 0."""
    font = TTFont(path)
    upm = font["head"].unitsPerEm
    cmap = font.getBestCmap()
    adv = font["hmtx"][cmap[0x41]][0] / upm
    hhea = font["hhea"]
    return adv, hhea.ascent / upm, hhea.descent / upm


def css_block():
    lines = []
    for slug, family, weights in FACES:
        for weight, fname in weights:
            sub = fname.replace(".woff2", "-subset.woff2")
            lines.append(
                f'@font-face{{font-family:"{family} Subset";'
                f"font-style:normal;font-weight:{weight};"
                f"font-display:swap;"
                f'src:url("fonts/{sub}") format("woff2");'
                f"unicode-range:{UNICODE_RANGE}}}")
        # metric-matched local fallback: size-adjust scales the
        # fallback's advance onto the real face's, so a swap
        # mid-load does not re-wrap the post. overrides are
        # divided by size-adjust (css fonts 5: size-adjust
        # scales the override metrics too).
        adv, asc, desc = metrics(
            os.path.join(FONTS, weights[0][1]))
        adj = adv / FALLBACK_ADVANCE
        lines.append(
            f'@font-face{{font-family:"{family} Fallback";'
            f"src:{FALLBACK_LOCALS};"
            f"size-adjust:{adj * 100:.1f}%;"
            f"ascent-override:{asc / adj * 100:.1f}%;"
            f"descent-override:{-desc / adj * 100:.1f}%;"
            f"line-gap-override:0%}}")
    # gohu: no subset (20kb), fallback metrics only.
    adv, asc, desc = metrics(
        os.path.join(FONTS, "gohufont-uni-14.woff2"))
    adj = adv / FALLBACK_ADVANCE
    lines.append(
        f'@font-face{{font-family:"GohuFont Fallback";'
        f"src:{FALLBACK_LOCALS};size-adjust:{adj * 100:.1f}%;"
        f"ascent-override:{asc / adj * 100:.1f}%;"
        f"descent-override:{-desc / adj * 100:.1f}%;"
        f"line-gap-override:0%}}")
    lines.append(
        "/* stacks: subset first, full face for out-of-range\n"
        "   glyphs, symbols, metric fallback, system mono.\n"
        "   [data-theme] in the selector out-specifies the\n"
        "   vendored themes-hub.css --font-mono rules (site.css\n"
        "   links first, themes must win for everything else). */")
    for slug, family, _ in FACES:
        lines.append(
            f':root[data-theme][data-font="{slug}"]{{--font-mono:'
            f'"{family} Subset","{family}",'
            f'"Symbols Nerd Font Mono","{family} Fallback",'
            f"ui-monospace,Menlo,Consolas,monospace}}")
    lines.append(
        ':root[data-theme][data-font="gohu"]{--font-mono:'
        '"GohuFont","Symbols Nerd Font Mono","GohuFont Fallback",'
        "ui-monospace,Menlo,Consolas,monospace}")
    return "\n".join(lines)


def main():
    for slug, family, weights in FACES:
        for weight, fname in weights:
            src = os.path.join(FONTS, fname)
            dst = os.path.join(
                FONTS, fname.replace(".woff2", "-subset.woff2"))
            subset_file(src, dst)
            print(f"{os.path.basename(dst):42s} "
                  f"{os.path.getsize(src) // 1024:5d}KiB -> "
                  f"{os.path.getsize(dst) // 1024:3d}KiB")
    if "--css" in sys.argv:
        print(css_block())


if __name__ == "__main__":
    main()
