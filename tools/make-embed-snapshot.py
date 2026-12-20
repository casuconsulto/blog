#!/usr/bin/env python3
"""Regenerate the committed rendered-home snapshot the casu
embed gate validates (casu.json embed.declarations
rendered_entry for the blog property). web/render.py's head
values are placeholders doctor cannot parse literally, so
the snapshot is the rendered truth; tests/test_blog.py pins
it byte-for-byte against a fresh render_index([]) (head
identity is post-independent) so it cannot go stale
silently. Run after any render/identity change:
    python3 tools/make-embed-snapshot.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "web"))
import render  # noqa: E402


def main():
    out_dir = os.path.join(ROOT, "embed")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "home.html")
    with open(out, "w") as fh:
        fh.write(render.render_index([]))
    print("embed snapshot: embed/home.html")


if __name__ == "__main__":
    main()
