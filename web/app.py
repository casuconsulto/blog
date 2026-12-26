#!/usr/bin/env python3
"""blog web — server-rendered front door for blog.casuconsulto.click.

middleware pattern (oz dec 13, 2026; contract in deploy-budget
docs/toggle.md), aohell shape: prod origin
(blog-prod.preview.casuconsulto.click) and preview origin
(blog.preview.casuconsulto.click) are two environments of one
lazy tenant on ec2 (wave 3b blog shell flip, dec 25 2026; the
cloudzy blog-web units are the rollback), and the host-router
shell asks the budget switch which environment serves the
canonical host, per request. switch is born on preview;
flipping to prod is oz's release act.

data comes from the blog api (api.casuconsulto.click/blog; both
environments read the prod api — preview is a code preview, not
a data fork) fetched server-side per request, so pages are full
html on arrival, no-js readable, endpoint twins linked from the
page source, comments as fresh as the api's approved set at
request time (no static snapshot), and drafts render only via
their unguessable key link, with a draft banner + noindex. env
and api base are read at request time, never import time: the
lazy tenant host partitions environments by instance environ,
and a top-level read would see the host process env instead.

the (under development) pill: fixed bottom-right, always visible,
out of flow (oz dec 13). shown when this instance is preview, or
when canonical middleware says the switch served preview
(x-canonical-preview: 1, always set by middleware, 0 on prod).
never keyed on a cookie: a stale blog-env-mode=preview cookie
forwarded to the prod origin kept the pill up on ?env=prod
(dec 13 ~21:06 cst) because the response set-cookie arrives
after the render. preview origins also send x-robots-tag
noindex unless canonical-preview traffic.

env: BLOG_WEB_PORT, BLOG_WEB_ENV (prod|preview), BLOG_API_BASE,
BLOG_TOKEN_FILE (deploy token), BLOG_WRITE_TOKEN (optional; lets
the web tier read drafts by slug for oz's review — key links work
without it).
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import render

def api_base():
    return os.environ.get("BLOG_API_BASE",
                          "https://api.casuconsulto.click/blog")


def web_env():
    return os.environ.get("BLOG_WEB_ENV", "preview")
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "assets")
CONTENT_TYPES = {".css": "text/css", ".js": "text/javascript",
                 ".woff2": "font/woff2", ".png": "image/png",
                 ".svg": "image/svg+xml", ".ico": "image/x-icon",
                 ".json": "application/json", ".txt": "text/plain",
                 ".webmanifest": "application/manifest+json"}

PILL = ('<a href="?env=clear" style="position:fixed;'
        'right:calc(12px + env(safe-area-inset-right));'
        'bottom:calc(12px + env(safe-area-inset-bottom));z-index:9999;'
        'background:#ff00c8;color:#fff;padding:6px 12px;'
        'border-radius:999px;font:12px/1.4 monospace;'
        'text-decoration:none;box-shadow:0 2px 10px rgba(0,0,0,.45)">'
        '(under development)</a>')


def previewing(env, headers):
    """pill iff this instance is preview or canonical middleware
    served preview. headers is a mapping with .get. cookies are
    deliberately ignored (stale-cookie pill bug, dec 13 2026)."""
    if env == "preview":
        return True
    return headers.get("x-canonical-preview") == "1"


def api_fetch(path, accept="application/json"):
    """one retry on transient api failure: web and api are
    sibling lazy tenants, and hot-cap admission can 503 the api
    tenant while this request holds the web tenant resident
    (wave 3b flip, dec 25 2026: canonical 502s under concurrent
    tenant flips). still a per-request read — retry is freshness
    with a second chance, not a cache."""
    last = None
    for attempt in range(3):
        if attempt:
            time.sleep(0.4 * attempt)
        req = urllib.request.Request(api_base() + path,
                                     headers={"Accept": accept})
        token = os.environ.get("BLOG_WRITE_TOKEN", "")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (502, 503, 504):
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
    raise last


def api_get(path):
    return json.loads(api_fetch(path))


class Handler(BaseHTTPRequestHandler):
    server_version = "blog-web/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        import sys
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _previewing(self):
        return previewing(web_env(), self.headers)

    def _send(self, code, body, content_type="text/html; charset=utf-8",
              cache=False):
        # cache: False = no-store, True = short revalidate (css/js
        # must pick up deploys), str = that Cache-Control verbatim
        # (fonts: long + stale-while-revalidate, so a repeat visit
        # never re-downloads a face and re-swaps text — dec 15
        # font jump; filenames aren't hashed, so not immutable).
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control",
                         cache if isinstance(cache, str)
                         else "public, max-age=60, must-revalidate"
                         if cache else "no-store")
        if web_env() == "preview" and \
                self.headers.get("x-canonical-preview") != "1":
            self.send_header("X-Robots-Tag", "noindex")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _page(self, code, html_text):
        if self._previewing():
            html_text = html_text.replace("</body>", PILL + "</body>")
        self._send(code, html_text)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                posts = api_get("/posts.json")["posts"]
                return self._page(200, render.render_index(posts))
            if path == "/health":
                return self._send(200, json.dumps(
                    {"ok": True, "service": "blog-web", "env": web_env()}),
                    "application/json")
            if path == "/.deploy-token":
                token_file = os.environ.get("BLOG_TOKEN_FILE") or \
                    os.path.join(os.path.dirname(
                        os.path.abspath(__file__)), ".deploy-token")
                try:
                    with open(token_file) as fh:
                        return self._send(200, fh.read(), "text/plain")
                except OSError:
                    return self._send(404, "no token", "text/plain")
            if path in ("/tacitus", "/tacitus/", "/autosummaries",
                        "/autosummaries/"):
                posts = api_get("/posts.json")["posts"]
                return self._page(
                    200, render.render_autosummaries(posts))
            if path in ("/oz", "/oz/"):
                posts = api_get("/posts.json")["posts"]
                return self._page(200, render.render_oz(posts))
            if path in ("/feed.xml", "/atom.xml", "/feed-all.xml",
                        "/atom-all.xml"):
                return self._send(
                    200, api_fetch(path, accept="*/*"),
                    "application/rss+xml; charset=utf-8"
                    if path.endswith("feed.xml")
                    or path.endswith("feed-all.xml")
                    else "application/atom+xml; charset=utf-8")
            m = re.fullmatch(
                r"/publications/([a-z0-9-]+)/feed\.xml", path)
            if m:
                return self._send(
                    200, api_fetch(
                        f"/publications/{m.group(1)}/feed.xml",
                        accept="*/*"),
                    "application/rss+xml; charset=utf-8")
            m = re.fullmatch(r"/publications/([a-z0-9-]+)/?", path)
            if m:
                info = api_get(
                    f"/publications/{m.group(1)}.json")["publication"]
                return self._page(200, render.render_publication(
                    info, info["parts"]))
            m = re.fullmatch(r"/posts/([a-z0-9-]+)/?", path)
            if m:
                post = api_get(f"/posts/{m.group(1)}.json")["post"]
                try:
                    comments = api_get(
                        f"/posts/{m.group(1)}/comments.json"
                    )["comments"]
                except Exception:
                    comments = []  # fail open: post still renders
                return self._page(200, render.render_post(
                    post, comments=comments,
                    comment_state=query.get("comment", [None])[0]))
            m = re.fullmatch(r"/drafts/([a-z0-9-]+)/?", path)
            if m:
                key = urllib.parse.quote(query.get("key", [""])[0])
                post = api_get(
                    f"/posts/{m.group(1)}.json?key={key}")["post"]
                return self._page(200, render.render_post(
                    post, draft=post["status"] != "published"))
            if path.startswith("/assets/"):
                return self._asset(path[len("/assets/"):])
            return self._page(404, render.page(
                "not found · blog",
                "<h1>not found</h1><p>that page isn't here. "
                '<a href="/">the blog is</a>.</p>'))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return self._page(404, render.page(
                    "not found · blog",
                    "<h1>not found</h1><p>no such post (or it's "
                    "still a draft behind the gate). "
                    '<a href="/">the blog is here</a>.</p>'))
            return self._page(502, render.page(
                "blog api unreachable",
                "<h1>the data store is unreachable</h1><p>the api "
                "answered with an error. the static fallback exists "
                "locally for exactly this.</p>"))
        except (urllib.error.URLError, TimeoutError, ValueError):
            return self._page(502, render.page(
                "blog api unreachable",
                "<h1>the data store is unreachable</h1><p>try "
                "again shortly.</p>"))

    def _asset(self, rel):
        rel = urllib.parse.unquote(rel)
        full = os.path.normpath(os.path.join(ASSETS, rel))
        if not full.startswith(ASSETS) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain")
        ext = os.path.splitext(full)[1]
        cache = ("public, max-age=86400, "
                 "stale-while-revalidate=604800"
                 if ext == ".woff2" else True)
        with open(full, "rb") as fh:
            return self._send(200, fh.read(),
                              CONTENT_TYPES.get(ext,
                                                "application/octet-stream"),
                              cache=cache)


def main():
    port = int(os.environ.get("BLOG_WEB_PORT", "8088"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
