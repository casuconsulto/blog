#!/usr/bin/env python3
"""static variant exporter — the not-for-deployment fallback.

oz's standing rule (dec 13, 2026): everything that can have a
meaningful static variant maintains a local one, ready to put up
if the ssr one goes down; they are not for deployment. this renders
the blog through the same renderer as the live front door
(web/render.py) into ~/workspace/blog/static/ (or --out): index,
per-post pages, feed.xml, atom.xml, posts.json, assets copied in,
relative links, no external references, fallback banner + stamp.

regenerated on every publish (client.py publish does it) and after
the nightly daily draft lands. kept local on the vm — never
deployed routinely. putting it up is a deliberate outage act.

usage: python3 static_export.py [--api URL] [--out DIR]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "web"))
import render  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(api, path):
    # curl transport: vm egress proxy truncates large urllib
    # responses mid-body (dec 14 2026, posts.json outgrew it).
    proc = subprocess.run(
        ["curl", "-sS", "--max-time", "30",
         "-H", "Accept: application/json", api + path],
        capture_output=True, timeout=40)
    if proc.returncode != 0:
        raise RuntimeError(
            f"fetch {path}: {proc.stderr.decode(errors='replace')}")
    return proc.stdout


def source_commit():
    try:
        return subprocess.run(
            ["git", "-C", HERE, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return "unknown"


def export(api="https://api.casuconsulto.click/blog",
           out=os.path.join(HERE, "static")):
    posts = json.loads(fetch(api, "/posts.json"))["posts"]
    stamp = datetime.now(ZoneInfo("America/Chicago")).strftime(
        "%Y-%m-%d %H:%M %Z")
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)

    def write(rel, text):
        path = os.path.join(out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text.replace("__GENERATED_AT__", stamp))

    write("index.html", render.render_index(posts, static=True))
    # tacitus's corner; renderer handles depth-relative links.
    # live canonical is /tacitus/ with /autosummaries/ as alias;
    # static keeps the one autosummaries/ directory.
    write(os.path.join("autosummaries", "index.html"),
          render.render_autosummaries(posts, static=True))
    write(os.path.join("oz", "index.html"),
          render.render_oz(posts, static=True))
    for post in posts:
        # approved-at-export comments ride along; intake stays
        # live-only (renderer links to the live post instead).
        try:
            comments = json.loads(fetch(
                api, f"/posts/{post['slug']}/comments.json")
            )["comments"]
        except Exception:
            comments = []
        write(os.path.join("posts", post["slug"], "index.html"),
              render.render_post(post, static=True,
                                 comments=comments))
    try:
        publications = json.loads(
            fetch(api, "/publications.json"))["publications"]
    except Exception:
        publications = []
    for pub in publications:
        write(os.path.join("publications", pub["slug"],
                           "index.html"),
              render.render_publication(pub, pub["parts"],
                                        static=True))
        try:
            write(os.path.join("publications", pub["slug"],
                               "feed.xml"),
                  fetch(api, f"/publications/{pub['slug']}/feed.xml"
                        ).decode())
        except Exception:
            pass
    write("feed.xml", fetch(api, "/feed.xml").decode())
    write("atom.xml", fetch(api, "/atom.xml").decode())
    write("feed-all.xml", fetch(api, "/feed-all.xml").decode())
    write("atom-all.xml", fetch(api, "/atom-all.xml").decode())
    write("posts.json", json.dumps(
        {"posts": posts, "publications": publications,
         "generated_at": stamp,
         "source_commit": source_commit(),
         "note": "static fallback snapshot — not the live blog"},
        ensure_ascii=False, indent=1))
    shutil.copytree(os.path.join(HERE, "web", "assets"),
                    os.path.join(out, "assets"))
    write("GENERATED.txt",
          f"static fallback variant of blog.casuconsulto.click\n"
          f"generated_at: {stamp}\n"
          f"source_commit: {source_commit()}\n"
          f"posts: {len(posts)}\n"
          "not for deployment — put up only if the ssr blog is down.\n")
    return {"out": out, "posts": len(posts), "generated_at": stamp}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="https://api.casuconsulto.click/blog")
    ap.add_argument("--out", default=os.path.join(HERE, "static"))
    args = ap.parse_args()
    print(json.dumps(export(args.api, args.out)))
