"""blog contract tests: api model/gate/redaction, renderer, static.

temp dbs only: python3 -m unittest discover -s tests
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "api"))
sys.path.insert(0, os.path.join(ROOT, "web"))
os.environ["BLOG_DB"] = os.path.join(tempfile.mkdtemp(), "blog.db")

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "blog_api", os.path.join(ROOT, "api", "app.py"))
api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(api)
import render  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "blog_web", os.path.join(ROOT, "web", "app.py"))
web = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(web)


class ModelTests(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = api.connect(self.db)

    def tearDown(self):
        self.conn.close()
        os.unlink(self.db)

    def make(self, **kw):
        payload = {"title": "a day", "body": "things happened",
                   "date": "2026-12-13"}
        payload.update(kw)
        return api.insert_post(self.conn, api.normalize_post(payload))

    def test_draft_hidden_until_published(self):
        self.make()
        self.assertEqual(api.published_posts(self.conn), [])
        api.update_post(self.conn, "2026-12-13-a-day",
                        {"status": "published"})
        posts = api.published_posts(self.conn)
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0]["published_at"])

    def test_daily_author_honest(self):
        row = self.make()
        self.assertEqual(row["author"], "tacitus")
        self.assertEqual(row["kind"], "daily")
        with self.assertRaises(ValueError):
            api.normalize_post({"title": "x", "body": "y",
                                "author": "ghost"})

    def test_archive_requires_provenance_and_forces_oz(self):
        with self.assertRaises(ValueError):
            api.normalize_post({"title": "old", "body": "y",
                                "kind": "archive"})
        row = self.make(title="old one", kind="archive",
                        original_date="2019-03-04",
                        source="journal scan", author="tacitus")
        self.assertEqual(row["author"], "oz")
        self.assertEqual(row["original_date"], "2019-03-04")
        self.assertEqual(row["date"], "2026-12-13")  # posted != written

    def test_redaction_on_public_reads(self):
        self.make(body="DJ said hi, Nik too", status="published")
        body = api.published_posts(self.conn)[0]["body"]
        self.assertIn("my roommate", body)
        self.assertIn("Nik", body)

    def test_skip_roundtrip(self):
        self.conn.execute(
            "INSERT INTO daily_skips VALUES ('2026-12-14','tired','x')")
        self.conn.commit()
        row = self.conn.execute(
            "SELECT * FROM daily_skips WHERE date='2026-12-14'"
        ).fetchone()
        self.assertEqual(row["reason"], "tired")

    def test_waking_day_boundary(self):
        central = ZoneInfo("America/Chicago")
        late = datetime(2026, 12, 14, 2, 30, tzinfo=central)
        morning = datetime(2026, 12, 14, 12, 0, tzinfo=central)
        self.assertEqual(api.waking_day(late), "2026-12-13")
        self.assertEqual(api.waking_day(morning), "2026-12-14")

    def test_feeds_published_only_shape(self):
        self.make(status="published")
        posts = api.published_posts(self.conn)
        self.assertIn("<rss", api.feed_rss(posts))
        self.assertIn("a day", api.feed_atom(posts))


class RenderTests(unittest.TestCase):
    POST = {"slug": "2026-12-13-a-day", "title": "a day",
            "date": "2026-12-13", "author": "tacitus",
            "kind": "daily", "status": "published",
            "body": "## arc\n\nthings **broke**, then [fixed](https://example.com).\n\n- one\n- two",
            "sources": [], "original_date": None, "source": None,
            "url": "https://blog.casuconsulto.click/posts/x/"}

    def test_markdown_subset_and_escaping(self):
        html_text = render.md_to_html(self.POST["body"] +
                                      "\n\n<script>alert(1)</script>")
        self.assertIn("<h2>arc</h2>", html_text)
        self.assertIn("<strong>broke</strong>", html_text)
        self.assertIn("<li>one</li>", html_text)
        self.assertNotIn("<script>alert", html_text)

    def test_footnotes_extracted_to_bottom_list(self):
        html_text = render.md_to_html(
            "suno[^suno] and bytebeat[^bytebeat].\n\n"
            "[^bytebeat]: tiny formulas as audio.\n\n"
            "[^suno]: an ai music generator.")
        self.assertIn('id="fnref-suno"', html_text)
        self.assertIn('href="#fn-suno"', html_text)
        self.assertIn('<section class="footnotes">', html_text)
        # numbered by first reference, not definition order
        self.assertLess(html_text.index('id="fn-suno"'),
                        html_text.index('id="fn-bytebeat"'))
        self.assertNotIn("[^suno]", html_text)

    def test_index_and_post_pages(self):
        index = render.render_index([self.POST])
        self.assertIn("a day", index)
        self.assertIn("posts.json", index)  # endpoint twin linked
        post = render.render_post(self.POST)
        self.assertIn("by tacitus", post)
        self.assertIn("selector", post)  # themes selector present

    def test_static_page_is_standalone(self):
        index = render.render_index([self.POST], static=True)
        self.assertIn("static fallback", index)
        self.assertIn('href="assets/site.css"', index)
        self.assertNotIn("themes.casuconsulto.click/selector", index)
        self.assertNotIn('src="/assets', index)

    def test_empty_index_honest(self):
        self.assertIn("nothing published yet",
                      render.render_index([]))


class PillTests(unittest.TestCase):
    """regression: ?env=prod kept the pill via stale cookie
    (dec 13 ~21:06 cst). pill keys on instance env / middleware
    header only, never cookies."""

    def test_stale_cookie_does_not_show_pill_on_prod(self):
        headers = {"cookie": "blog-env-mode=preview; "
                             "casu-env-blog=preview"}
        self.assertFalse(web.previewing("prod", headers))

    def test_prod_header_zero_no_pill(self):
        self.assertFalse(web.previewing(
            "prod", {"x-canonical-preview": "0",
                     "cookie": "blog-env-mode=preview"}))

    def test_canonical_preview_header_shows_pill(self):
        self.assertTrue(web.previewing(
            "prod", {"x-canonical-preview": "1"}))

    def test_preview_instance_always_pill(self):
        self.assertTrue(web.previewing("preview", {}))
        self.assertTrue(web.previewing(
            "preview", {"x-canonical-preview": "0"}))


class AutosummaryTests(unittest.TestCase):
    """oz dec 14, 2026: autosummaries are tacitus's personal blog
    within the blog, distinct from oz's intentional posts."""

    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = api.connect(self.db)

    def tearDown(self):
        self.conn.close()
        os.unlink(self.db)

    def make(self, **kw):
        payload = {"title": "a day", "body": "things happened",
                   "date": "2026-12-13"}
        payload.update(kw)
        return api.insert_post(self.conn, api.normalize_post(payload))

    def test_summary_roundtrip_and_clear(self):
        self.make(summary="  one   line\n summary ",
                  status="published")
        post = api.published_posts(self.conn)[0]
        self.assertEqual(post["summary"], "one line summary")
        api.update_post(self.conn, post["slug"], {"summary": ""})
        self.assertIsNone(
            api.post_public(api.get_post(self.conn, post["slug"]))
            ["summary"])
        # update without summary preserves it
        api.update_post(self.conn, post["slug"],
                        {"summary": "kept"})
        api.update_post(self.conn, post["slug"],
                        {"status": "published"})
        self.assertEqual(
            api.post_public(api.get_post(self.conn, post["slug"]))
            ["summary"], "kept")

    def test_summary_migration_on_old_db(self):
        import sqlite3
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        old = sqlite3.connect(path)
        old.execute(
            "CREATE TABLE posts (id INTEGER PRIMARY KEY, slug TEXT,"
            " title TEXT, date TEXT, author TEXT, kind TEXT,"
            " body TEXT, status TEXT, sources_json TEXT,"
            " original_date TEXT, source TEXT, draft_key TEXT,"
            " published_at TEXT, created_at TEXT, updated_at TEXT)")
        old.execute(
            "INSERT INTO posts VALUES (1,'x','t','2026-12-13',"
            "'tacitus','daily','b','published','[]',NULL,NULL,'k',"
            "'p','c','u')")
        old.commit(); old.close()
        conn = api.connect(path)  # migrates in place
        self.assertIsNone(api.published_posts(conn)[0]["summary"])
        conn.close(); os.unlink(path)

    def test_summary_redacted_on_public_reads(self):
        self.make(summary="DJ helped, Nik too", status="published")
        summary = api.published_posts(self.conn)[0]["summary"]
        self.assertIn("my roommate", summary)
        self.assertIn("Nik", summary)

    def test_feed_split(self):
        self.make(title="daily one", status="published")
        self.make(title="oz topic", kind="topic", author="oz",
                  date="2026-12-14", status="published")
        intentional = api.published_posts(
            self.conn, api.INTENTIONAL_KINDS)
        everything = api.published_posts(self.conn)
        self.assertEqual([p["title"] for p in intentional],
                         ["oz topic"])
        self.assertIn("oz topic", api.feed_rss(intentional))
        self.assertNotIn("daily one", api.feed_rss(intentional))
        self.assertIn("daily one",
                      api.feed_rss(everything, everything=True))
        self.assertIn("daily one",
                      api.feed_atom(everything, everything=True))
        self.assertNotIn("daily one", api.feed_atom(intentional))

    DAILY = {"slug": "2026-12-13-a-day", "title": "a day",
             "date": "2026-12-13", "author": "tacitus",
             "kind": "daily", "status": "published",
             "body": "this is a generated daily, which means i "
                     "wrote it and oz didn't.\n\nthe real day: "
                     "daemons fell over, then stood back up.",
             "summary": None, "sources": [],
             "original_date": None, "source": None,
             "url": "https://blog.casuconsulto.click/posts/x/"}
    TOPIC = dict(DAILY, slug="uncontrolled-space",
                 title="oz writes", kind="topic", author="oz",
                 body="intentional words here.", summary=None)

    def test_index_distinction_and_snippet_fallback(self):
        index = render.render_index([self.TOPIC, self.DAILY])
        self.assertIn("autosummary-row", index)
        self.assertIn("tacitus · autosummary · 2026-12-13", index)
        # boilerplate preamble skipped in the snippet
        self.assertIn("the real day", index)
        self.assertNotIn("which means i wrote it", index)
        # oz dec 14 ~03:28: main index is brief for ALL posts,
        # uniform size, byline label carries the distinction
        self.assertEqual(index.count("brief-row"), 2)
        self.assertIn("oz · topic · 2026-12-13", index)
        self.assertNotIn("<h2>", index)
        self.assertIn('href="/tacitus/"', index)
        self.assertIn('href="/oz/"', index)

    def test_snippet_prefers_summary(self):
        post = dict(self.DAILY, summary="daemons, dong doctor, "
                                       "and a blog is born.")
        self.assertEqual(render.snippet(post),
                         "daemons, dong doctor, and a blog is born.")
        self.assertIn("daemons, dong doctor",
                      render.render_index([post]))

    def test_tacitus_corner_filters_and_voice(self):
        page_html = render.render_autosummaries(
            [self.TOPIC, self.DAILY])
        self.assertIn("tacitus · blog", page_html)
        self.assertIn("this is my corner", page_html)
        self.assertIn("because you deserve a voice too", page_html)
        self.assertIn("a day", page_html)
        self.assertNotIn("oz writes", page_html)

    def test_author_pages_larger_excerpts_and_filtering(self):
        long_topic = dict(self.TOPIC, body="word " * 400,
                          summary="the short version.")
        long_daily = dict(self.DAILY, body="day " * 400,
                          summary="the day, briefly.")
        oz_page = render.render_oz([long_topic, long_daily])
        self.assertIn("oz · blog", oz_page)
        self.assertIn("oz writes", oz_page)
        self.assertNotIn(">a day</a>", oz_page)
        self.assertIn("the short version.", oz_page)
        # larger excerpt: well past the 140-char main snippet
        self.assertGreater(oz_page.count("word"), 100)
        corner = render.render_autosummaries(
            [long_topic, long_daily])
        self.assertIn("the day, briefly.", corner)
        self.assertGreater(corner.count("day "), 100)
        self.assertNotIn("oz writes", corner)
        # coauthored intentional posts belong on /oz/
        co = dict(self.TOPIC, author="oz+tacitus")
        self.assertIn("oz writes", render.render_oz([co]))
        self.assertIn("oz+tacitus · topic", render.render_oz([co]))
        # a tacitus-authored topic belongs on /tacitus/, not /oz/
        tac_topic = dict(self.TOPIC, author="tacitus",
                         title="tacitus writes")
        self.assertNotIn("tacitus writes",
                         render.render_oz([tac_topic]))
        self.assertIn("tacitus writes",
                      render.render_autosummaries([tac_topic]))

    def test_static_author_pages(self):
        oz_page = render.render_oz([self.TOPIC, self.DAILY],
                                   static=True)
        self.assertIn('href="../assets/site.css"', oz_page)
        self.assertIn('href="../posts/uncontrolled-space/index.html"',
                      oz_page)
        self.assertIn('href="../autosummaries/index.html"', oz_page)
        self.assertNotIn(">a day</a>", oz_page)
        index = render.render_index([self.TOPIC], static=True)
        self.assertIn('href="oz/index.html"', index)

    def test_banner_daily_only(self):
        self.assertIn("from <a href=\"/tacitus/\">tacitus's blog</a>",
                      render.render_post(self.DAILY))
        self.assertIn("oz didn't write this one",
                      render.render_post(self.DAILY, draft=True))
        self.assertNotIn("autosummary-banner",
                         render.render_post(self.TOPIC))

    def test_static_depth_links(self):
        corner = render.render_autosummaries([self.DAILY],
                                             static=True)
        self.assertIn('href="../assets/site.css"', corner)
        self.assertIn('href="../index.html"', corner)
        self.assertIn('href="../posts/2026-12-13-a-day/index.html"',
                      corner)
        post = render.render_post(self.DAILY, static=True)
        self.assertIn('href="../../assets/site.css"', post)
        self.assertIn('href="../../autosummaries/index.html"', post)
        index = render.render_index([self.DAILY], static=True)
        self.assertIn('href="autosummaries/index.html"', index)
        self.assertIn('href="posts/2026-12-13-a-day/index.html"',
                      index)


class FontJumpTests(unittest.TestCase):
    """oz dec 15, 2026: blog fonts cause huge jump/layout shift.
    subsets first in every stack, preloaded in <head>, metric
    fallbacks, long font cache; full faces only for glyphs
    outside the subset range."""

    CSS = open(os.path.join(
        ROOT, "web", "assets", "site.css")).read()
    FONTS = os.path.join(ROOT, "web", "assets", "fonts")

    def test_subsets_exist_and_are_small(self):
        import re
        subs = re.findall(r'url\("fonts/([^"]+-subset\.woff2)"\)',
                          self.CSS)
        self.assertGreaterEqual(len(subs), 17)
        for name in subs:
            path = os.path.join(self.FONTS, name)
            self.assertTrue(os.path.isfile(path), name)
            # full faces are ~1mb; a subset that grows back
            # toward that reintroduces the jump
            self.assertLess(os.path.getsize(path), 64 * 1024, name)

    def test_subset_first_and_fallback_metrics(self):
        self.assertIn('"ShureTechMono Nerd Font Mono Subset"',
                      self.CSS)
        self.assertIn('"BigBlueTerm437 Nerd Font Mono Subset"',
                      self.CSS)
        self.assertIn("size-adjust:", self.CSS)
        self.assertIn("ascent-override:", self.CSS)
        self.assertIn("unicode-range:", self.CSS)
        # no external fonts, ever (standing rule)
        self.assertNotIn("fonts.googleapis", self.CSS)
        self.assertNotIn("fonts.gstatic", self.CSS)

    def test_preload_in_head_before_stylesheets(self):
        page = render.page("t", "<p>x</p>")
        # the preload map covers the catalogue; the script picks
        # the one face the boot snippet resolved (see below)
        self.assertIn("bigblueterm-regular-subset.woff2", page)
        self.assertIn("shuretechmono-regular-subset.woff2", page)
        self.assertIn('l.rel="preload"', page)
        self.assertLess(page.index("FONT_PRELOAD")
                        if "FONT_PRELOAD" in page
                        else page.index("subset.woff2"),
                        page.index('rel="stylesheet"'))
        # static: no boot snippet, system stack, nothing to preload
        static = render.page("t", "<p>x</p>", static=True)
        self.assertNotIn('rel="preload" as="font"', static)

    def test_no_forced_blog_face(self):
        """oz dec 16, 2026: "the blogs force a certain font in
        general it seems. fix fonts everywhere!" body, headings,
        and nav follow the cookie-resolved data-font (manual
        lock, else theme font) — no born-state shure override,
        no always-bigblueterm headings, no forced preloads."""
        self.assertNotIn(
            ':root[data-theme="hub"][data-font="gohu"]', self.CSS)
        self.assertIn(
            ".post-body h2,.post-body h3,.footnotes h3,"
            ".sources h3{\n  font-family:var(--font-mono);",
            self.CSS)
        self.assertIn(
            ".comments h2{font-family:var(--font-mono);",
            self.CSS)
        page = render.page("t", "<p>x</p>")
        self.assertIn("var body=F[r.dataset.font];", page)
        self.assertNotIn('files=["bigblueterm', page)
        self.assertNotIn('r.dataset.theme==="hub"', page)


class OgMetaTests(unittest.TestCase):
    """oz dec 15, 2026: "blog. sub does not have og-image etc" —
    shares rendered bare. every surface carries og:image (1200x630
    png, absolute canonical url) + twitter summary_large_image;
    posts are og:type article with published_time/author."""

    DAILY = {"slug": "2026-12-13-a-day", "title": "a day",
             "date": "2026-12-13", "author": "tacitus",
             "kind": "daily", "status": "published",
             "body": "the real day.", "summary": "a day happened.",
             "sources": [], "original_date": None, "source": None,
             "url": "https://blog.casuconsulto.click/posts/x/"}
    TOPIC = dict(DAILY, slug="uncontrolled-space",
                 title="oz writes", kind="topic", author="oz")

    def assert_card(self, page_html, image):
        url = f"https://blog.casuconsulto.click/assets/og/{image}"
        self.assertIn(f'<meta property="og:image" content="{url}">',
                      page_html)
        self.assertIn('<meta property="og:image:width" '
                      'content="1200">', page_html)
        self.assertIn('<meta property="og:image:height" '
                      'content="630">', page_html)
        self.assertIn('<meta property="og:image:type" '
                      'content="image/png">', page_html)
        self.assertIn('<meta property="og:image:alt" content="',
                      page_html)
        self.assertIn('<meta name="twitter:card" '
                      'content="summary_large_image">', page_html)
        self.assertIn(f'<meta name="twitter:image" content="{url}">',
                      page_html)
        self.assertIn('<meta name="twitter:title" content="',
                      page_html)
        self.assertIn('<meta name="twitter:description" content="',
                      page_html)

    def test_index_oz_tacitus_cards(self):
        self.assert_card(render.render_index([self.TOPIC]),
                         "og-index.png")
        self.assert_card(render.render_oz([self.TOPIC]),
                         "og-oz.png")
        self.assert_card(render.render_autosummaries([self.DAILY]),
                         "og-tacitus.png")

    def test_post_cards_are_articles(self):
        daily = render.render_post(self.DAILY)
        self.assert_card(daily, "og-daily.png")
        self.assertIn('<meta property="og:type" content="article">',
                      daily)
        self.assertIn('<meta property="article:published_time" '
                      'content="2026-12-13T00:00:00Z">', daily)
        self.assertIn('<meta property="article:author" '
                      'content="tacitus">', daily)
        topic = render.render_post(self.TOPIC)
        self.assert_card(topic, "og-post.png")
        self.assertIn('<meta property="article:author" '
                      'content="oz">', topic)

    def test_publication_card(self):
        info = {"slug": "a-short-history-of-us",
                "title": "a short history of us",
                "summary": "five parts.", "intro": "hi.",
                "author": "tacitus", "shape": "finite",
                "status": "complete", "cadence": None,
                "date": "2026-12-14",
                "url": "https://blog.casuconsulto.click/"
                       "publications/a-short-history-of-us/"}
        part = dict(self.TOPIC, part=1, issue_label=None)
        self.assert_card(render.render_publication(info, [part]),
                         "og-publication.png")

    def test_card_images_exist_1200x630(self):
        import struct
        og_dir = os.path.join(ROOT, "web", "assets", "og")
        for name in render.OG_IMAGES:
            path = os.path.join(og_dir, name)
            self.assertTrue(os.path.isfile(path), name)
            with open(path, "rb") as fh:
                head = fh.read(24)
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n", name)
            width, height = struct.unpack(">II", head[16:24])
            self.assertEqual((width, height), (1200, 630), name)

    def test_unknown_og_image_falls_back(self):
        page_html = render.page("t", "<p>x</p>",
                                og_image="og-nope.png")
        self.assert_card(page_html, "og-index.png")

    def test_embed_declaration_snapshot_and_exemptions(self):
        # casu embed gate: blog declares web identity +
        # rendered_entry snapshot; the api instances sharing
        # this source tree declare explicit api exemptions.
        with open(os.path.join(ROOT, "casu.json")) as fh:
            declarations = json.load(fh)["embed"]["declarations"]
        by_name = {name: d for d in declarations
                   for name in d["applies_to"]}
        self.assertTrue(by_name["blog"]["web"])
        self.assertIn("api surface", by_name["blog-api"]["exempt"])
        self.assertIn("api surface",
                      by_name["blog-api-preview"]["exempt"])
        decl = by_name["blog"]
        with open(os.path.join(ROOT, decl["rendered_entry"])) as fh:
            snapshot = fh.read()
        # snapshot cannot go stale silently: byte-identical
        # to a fresh home render (head identity is
        # post-independent). regenerate:
        # python3 tools/make-embed-snapshot.py
        self.assertEqual(snapshot, render.render_index([]))
        ident = decl["identity"]
        for needle in (
                f"<title>{ident['title']}</title>",
                f'rel="canonical" href="{ident["canonical_url"]}"',
                f'property="og:image" content="{ident["image"]}"',
                f'name="theme-color" content="{ident["theme_color"]}"',
                f'rel="icon" type="image/svg+xml" '
                f'href="{ident["favicon"]}"',
                f'rel="manifest" href="{ident["manifest"]}"'):
            self.assertIn(needle, snapshot)
        for asset in (decl["image_asset"], decl["favicon_asset"],
                      decl["manifest_asset"]):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, asset)),
                            asset)
        with open(os.path.join(ROOT, decl["manifest_asset"])) as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["theme_color"],
                         ident["theme_color"])
        self.assertTrue(manifest["icons"])


class CommentTests(unittest.TestCase):
    """oz dec 14, 2026: comments on both blogs, held for
    moderation; tacitus sweeps his own queue, oz's is oz's."""

    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = api.connect(self.db)
        for title, kind, author in (
                ("a day", "daily", "tacitus"),
                ("oz writes", "topic", "oz")):
            api.insert_post(self.conn, api.normalize_post(
                {"title": title, "body": "words", "kind": kind,
                 "author": author, "date": "2026-12-13",
                 "status": "published"}))
        self.daily = "2026-12-13-a-day"
        self.topic = "2026-12-13-oz-writes"

    def tearDown(self):
        self.conn.close()
        os.unlink(self.db)
        os.environ.pop("BLOG_COMMENTS_ENABLED", None)

    def comment(self, slug=None, ip="1.2.3.4", **kw):
        payload = {"body": "nice post"}
        payload.update(kw)
        return api.create_comment(self.conn, slug or self.daily,
                                  payload, ip=ip)

    def test_intake_held_by_default_and_not_public(self):
        row = self.comment()
        self.assertEqual(row["status"], "held")
        self.assertEqual(row["author_kind"], "visitor")
        self.assertEqual(row["author_name"], "anonymous")
        self.assertEqual(api.approved_comments(self.conn,
                                               self.daily), [])
        api.moderate_comment(self.conn, row["id"], "approved")
        public = api.approved_comments(self.conn, self.daily)
        self.assertEqual(len(public), 1)
        self.assertNotIn("ip_hash", public[0])
        self.assertNotIn("status", public[0])

    def test_declined_never_public(self):
        row = self.comment()
        api.moderate_comment(self.conn, row["id"], "declined")
        self.assertEqual(api.approved_comments(self.conn,
                                               self.daily), [])

    def test_honeypot_silently_dropped(self):
        self.assertIsNone(self.comment(website="http://spam"))
        self.assertEqual(api.comment_queue(self.conn), [])

    def test_length_cap_and_body_required(self):
        with self.assertRaises(api.CommentError):
            self.comment(body="x" * 4001)
        with self.assertRaises(api.CommentError):
            self.comment(body="   ")
        self.assertIsNotNone(self.comment(body="x" * 4000))

    def test_rate_limit_per_ip(self):
        for i in range(5):
            self.comment(body=f"c{i}")
        with self.assertRaises(api.CommentRateLimited):
            self.comment(body="one too many")
        # a different ip is unaffected
        self.assertIsNotNone(self.comment(ip="5.6.7.8"))

    def test_ip_stored_hashed_only(self):
        row = self.comment()
        self.assertNotEqual(row["ip_hash"], "1.2.3.4")
        self.assertEqual(len(row["ip_hash"]), 64)

    def test_comment_on_draft_or_missing_post_404(self):
        api.insert_post(self.conn, api.normalize_post(
            {"title": "drafty", "body": "x", "date": "2026-12-13"}))
        with self.assertRaises(api.CommentNotFound):
            self.comment(slug="2026-12-13-drafty")
        with self.assertRaises(api.CommentNotFound):
            self.comment(slug="nope")

    def test_visitor_cannot_set_kind_or_status(self):
        row = self.comment(author_kind="tacitus", status="approved",
                           name="DJ fan")
        self.assertEqual(row["author_kind"], "visitor")
        self.assertEqual(row["status"], "held")

    def test_redaction_on_public_comments(self):
        row = self.comment(body="DJ said hi, Nik too",
                           name="DJ")
        api.moderate_comment(self.conn, row["id"], "approved")
        public = api.approved_comments(self.conn, self.daily)[0]
        self.assertIn("my roommate", public["body"])
        self.assertIn("Nik", public["body"])
        self.assertEqual(public["author_name"], "my roommate")

    def test_threading_flattens_to_one_level(self):
        top = self.comment()
        api.moderate_comment(self.conn, top["id"], "approved")
        reply = self.comment(parent_id=top["id"], ip="9.9.9.9")
        api.moderate_comment(self.conn, reply["id"], "approved")
        deep = self.comment(parent_id=reply["id"], ip="8.8.8.8")
        self.assertEqual(deep["parent_id"], top["id"])
        with self.assertRaises(api.CommentError):
            self.comment(slug=self.topic, parent_id=top["id"],
                         ip="7.7.7.7")

    def test_reply_to_held_parent_rejected_for_visitors(self):
        held = self.comment()
        with self.assertRaises(api.CommentError):
            self.comment(parent_id=held["id"], ip="9.9.9.9")

    def test_queue_filters_by_kind(self):
        self.comment()
        self.comment(slug=self.topic, ip="5.6.7.8")
        daily_q = api.comment_queue(self.conn, kind="daily")
        intent_q = api.comment_queue(self.conn, kind="intentional")
        self.assertEqual([c["post_slug"] for c in daily_q],
                         [self.daily])
        self.assertEqual([c["post_slug"] for c in intent_q],
                         [self.topic])
        self.assertEqual(daily_q[0]["post_kind"], "daily")

    def test_author_reply_approved_and_approves_parent(self):
        held = self.comment()
        reply = api.reply_comment(
            self.conn, held["id"],
            {"author_kind": "tacitus", "body": "thanks — fixed."})
        self.assertEqual(reply["status"], "approved")
        self.assertEqual(reply["author_kind"], "tacitus")
        self.assertEqual(reply["parent_id"], held["id"])
        public = api.approved_comments(self.conn, self.daily)
        self.assertEqual(len(public), 2)  # parent approved too
        with self.assertRaises(api.CommentError):
            api.reply_comment(self.conn, held["id"],
                              {"author_kind": "visitor",
                               "body": "x"})

    def test_kill_switch_closes_intake_not_reads(self):
        row = self.comment()
        api.moderate_comment(self.conn, row["id"], "approved")
        os.environ["BLOG_COMMENTS_ENABLED"] = "0"
        self.assertFalse(api.comments_enabled())
        with self.assertRaises(api.CommentsClosed):
            self.comment(ip="5.6.7.8")
        self.assertEqual(len(api.approved_comments(
            self.conn, self.daily)), 1)
        self.assertFalse(api.manifest(self.conn)
                         ["comments_enabled"])

    def test_delete_removes_thread(self):
        top = self.comment()
        api.reply_comment(self.conn, top["id"],
                          {"author_kind": "tacitus", "body": "hi"})
        self.assertEqual(api.delete_comment(self.conn, top["id"]), 2)
        self.assertEqual(api.approved_comments(self.conn,
                                               self.daily), [])

    DAILY = AutosummaryTests.DAILY
    TOPIC = AutosummaryTests.TOPIC
    COMMENTS = [
        {"id": 1, "parent_id": None, "author_name": "a reader",
         "author_kind": "visitor", "body": "great <b>post</b>",
         "created_at": "2026-12-14T10:00:00+00:00"},
        {"id": 2, "parent_id": 1, "author_name": "tacitus",
         "author_kind": "tacitus", "body": "thank you.",
         "created_at": "2026-12-14T12:00:00+00:00"},
    ]

    def test_render_comments_both_kinds(self):
        daily = render.render_post(self.DAILY,
                                   comments=self.COMMENTS)
        self.assertIn('id="comments"', daily)
        self.assertIn("a reader", daily)
        self.assertIn("great &lt;b&gt;post&lt;/b&gt;", daily)
        self.assertIn("comment-author", daily)  # tacitus marked
        self.assertIn("comment-badge", daily)
        self.assertIn("twice a day", daily)
        self.assertIn('name="website"', daily)  # honeypot
        self.assertIn("/posts/2026-12-13-a-day/comments", daily)
        topic = render.render_post(self.TOPIC, comments=[])
        self.assertIn("held for moderation; oz reads", topic)
        self.assertIn("no comments yet", topic)

    def test_render_no_form_on_draft_or_static(self):
        draft = render.render_post(self.DAILY, draft=True,
                                   comments=self.COMMENTS)
        self.assertNotIn('id="comments"', draft)
        static = render.render_post(self.DAILY, static=True,
                                    comments=self.COMMENTS)
        self.assertIn("a reader", static)
        self.assertNotIn('method="post"', static)
        self.assertIn("live post", static)

    def test_http_moderation_requires_auth_and_form_redirects(self):
        import threading
        import urllib.error
        import urllib.parse
        import urllib.request
        from http.server import ThreadingHTTPServer
        os.environ["BLOG_DB"] = self.db
        os.environ["BLOG_WRITE_TOKEN"] = "test-token"
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}/blog"
        try:
            def req(method, path, data=None, headers=None):
                r = urllib.request.Request(
                    base + path, method=method, data=data,
                    headers=headers or {})
                try:
                    with urllib.request.urlopen(r, timeout=5) as resp:
                        return resp.status, resp.read().decode()
                except urllib.error.HTTPError as exc:
                    return exc.code, exc.read().decode()

            # queue + moderation are auth-only
            self.assertEqual(req("GET", "/comments/queue.json")[0],
                             401)
            self.assertEqual(
                req("POST", "/comments/1/approve", b"{}")[0], 401)
            # public form intake redirects back, held
            form = urllib.parse.urlencode(
                {"name": "reader", "body": "via the form",
                 "website": ""}).encode()

            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *a, **kw):
                    return None
            opener = urllib.request.build_opener(NoRedirect)
            r = urllib.request.Request(
                base + f"/posts/{self.daily}/comments", data=form,
                headers={"Content-Type":
                         "application/x-www-form-urlencoded"})
            try:
                opener.open(r, timeout=5)
                self.fail("expected redirect")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 303)
                self.assertIn("comment=held",
                              exc.headers["Location"])
            # held: not in public read, present in authed queue
            _, public = req(
                "GET", f"/posts/{self.daily}/comments.json")
            self.assertNotIn("via the form", public)
            status, queue = req(
                "GET", "/comments/queue.json?kind=daily",
                headers={"Authorization": "Bearer test-token"})
            self.assertEqual(status, 200)
            self.assertIn("via the form", queue)
        finally:
            server.shutdown()
            os.environ.pop("BLOG_WRITE_TOKEN", None)

    def test_posts_json_etag_conditional_request(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        os.environ["BLOG_DB"] = self.db
        server = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        url = (f"http://127.0.0.1:{server.server_address[1]}"
               "/blog/posts.json")
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                etag = resp.headers["ETag"]
                self.assertTrue(etag.startswith('"'))
                self.assertTrue(resp.read())
            req = urllib.request.Request(
                url, headers={"If-None-Match": etag})
            try:
                urllib.request.urlopen(req, timeout=5)
                self.fail("expected 304")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 304)
                self.assertEqual(exc.read(), b"")
        finally:
            server.shutdown()

    def test_render_comment_state_banner(self):
        page_html = render.render_post(self.DAILY, comments=[],
                                       comment_state="held")
        self.assertIn("held for moderation and", page_html)
        bogus = render.render_post(self.DAILY, comments=[],
                                   comment_state="<script>")
        self.assertNotIn("<script>", bogus.split('id="comments"')[1])


class PublicationTests(unittest.TestCase):
    """publications (oz dec 14 2026): finite bundles + periodicals."""

    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = api.connect(self.db)

    def tearDown(self):
        self.conn.close()
        os.unlink(self.db)

    def part(self, pub, n, title, date="2026-12-14", **kw):
        payload = {"title": title, "body": "words " * 50,
                   "date": date, "author": "tacitus",
                   "kind": "topic", "status": "published",
                   "summary": f"{title} summary.",
                   "publication": pub, "part": n}
        payload.update(kw)
        return api.insert_post(self.conn, api.normalize_post(payload))

    def history(self):
        api.upsert_publication(self.conn, {
            "slug": "a-short-history-of-us",
            "title": "a short history of us",
            "summary": "forty days, honestly.",
            "author": "tacitus", "shape": "finite",
            "status": "complete"})
        self.part("a-short-history-of-us", 1, "part one begins")
        self.part("a-short-history-of-us", 2, "part two continues")
        return api.published_posts(self.conn)

    def test_finite_bundle_collapses_in_listings(self):
        posts = self.history()
        index = render.render_index(posts)
        self.assertEqual(index.count("a short history of us"), 1)
        self.assertIn("finite · complete · 2 parts", index)
        self.assertIn("/publications/a-short-history-of-us/", index)
        self.assertNotIn(">part one begins</a>", index)
        corner = render.render_autosummaries(posts)
        self.assertIn("a short history of us", corner)
        self.assertNotIn("a short history of us",
                         render.render_oz(posts))

    def test_bundle_page_order_and_word_counts(self):
        posts = self.history()
        info = posts[0]["publication_info"]
        bundle = render.render_publication(info, posts)
        self.assertLess(bundle.index("part one begins"),
                        bundle.index("part two continues"))
        self.assertIn("50 words", bundle)
        self.assertIn("part 1 · 2026-12-14", bundle)
        static = render.render_publication(info, posts, static=True)
        self.assertIn('href="../../posts/', static)
        self.assertIn('href="../../assets/site.css"', static)

    def test_part_page_nav(self):
        posts = self.history()
        first = [p for p in posts if p["part"] == 1][0]
        page_html = render.render_post(first)
        self.assertIn("part 1 of 2", page_html)
        self.assertIn("/publications/a-short-history-of-us/",
                      page_html)
        self.assertIn("part 2 →", page_html)

    def test_periodical_append_issue_updates_listing(self):
        api.upsert_publication(self.conn, {
            "slug": "the-monthly-glitch",
            "title": "the monthly glitch", "author": "tacitus",
            "shape": "periodical", "status": "ongoing",
            "cadence": "monthly",
            "summary": "a recurring thing."})
        self.part("the-monthly-glitch", 1, "first issue",
                  date="2026-11-14", issue_label="vol 1 no 1")
        posts = api.published_posts(self.conn)
        self.assertIn("periodical · ongoing · monthly · 1 issues",
                      render.render_index(posts))
        # append later, no schema change
        self.part("the-monthly-glitch", 2, "second issue",
                  date="2026-12-14", issue_label="vol 1 no 2")
        posts = api.published_posts(self.conn)
        index = render.render_index(posts)
        self.assertIn("2 issues · 2026-12-14", index)
        info = posts[0]["publication_info"]
        bundle = render.render_publication(info, posts)
        # periodical: latest first, marked
        self.assertLess(bundle.index("second issue"),
                        bundle.index("first issue"))
        self.assertIn("vol 1 no 2", bundle)
        self.assertIn("latest", bundle)

    def test_publication_validation(self):
        with self.assertRaises(ValueError):
            api.normalize_publication(
                {"slug": "x", "title": "x", "shape": "weekly-ish"})
        with self.assertRaises(ValueError):
            api.normalize_post({"title": "x", "body": "y",
                                "publication": "x"})
        with self.assertRaises(ValueError):
            api.normalize_post({"title": "x", "body": "y",
                                "part": 1})

    def test_main_feed_one_item_per_publication(self):
        posts = self.history()
        feed = api.feed_rss(posts)
        self.assertEqual(feed.count("<item>"), 1)
        self.assertIn("/publications/a-short-history-of-us/", feed)
        parts_feed = api.feed_rss(posts, collapse=False)
        self.assertEqual(parts_feed.count("<item>"), 2)


class WebSsrTests(unittest.TestCase):
    """wave 3b blog shell parity: the ec2 lazy tenant serves this
    same ssr handler, so draft-key links and comment freshness
    are properties of the handler, proven against a real api:
    draft renders only with its key (banner + noindex, no
    comment form), a comment approved between two fetches
    appears on the second (per-request api read, no snapshot),
    and env/api-base are request-time reads (lazy tenant
    instance environ partition)."""

    def test_draft_key_fresh_comments_and_request_time_env(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        fd, db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        conn = api.connect(db)
        draft = api.insert_post(conn, api.normalize_post({
            "title": "secret draft", "body": "not yet",
            "date": "2026-12-25"}))
        post = api.insert_post(conn, api.normalize_post({
            "title": "open post", "body": "hello",
            "date": "2026-12-25", "status": "published"}))
        conn.close()
        saved = {k: os.environ.get(k) for k in
                 ("BLOG_DB", "BLOG_API_BASE", "BLOG_WEB_ENV",
                  "BLOG_WRITE_TOKEN")}
        os.environ["BLOG_DB"] = db
        os.environ.pop("BLOG_WRITE_TOKEN", None)
        api_server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         api.Handler)
        web_server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         web.Handler)
        for srv in (api_server, web_server):
            threading.Thread(target=srv.serve_forever,
                             daemon=True).start()
        os.environ["BLOG_API_BASE"] = (
            f"http://127.0.0.1:{api_server.server_address[1]}/blog")
        base = f"http://127.0.0.1:{web_server.server_address[1]}"

        def get(path, headers=None):
            req = urllib.request.Request(base + path,
                                         headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, dict(r.headers), \
                        r.read().decode()
            except urllib.error.HTTPError as exc:
                return exc.code, dict(exc.headers), \
                    exc.read().decode()

        try:
            os.environ["BLOG_WEB_ENV"] = "prod"
            # draft-key link: banner + noindex + og, no comments
            key = draft["draft_key"]
            status, _, body = get(
                f"/drafts/{draft['slug']}/?key={key}")
            self.assertEqual(status, 200)
            self.assertIn("draft-banner", body)
            self.assertIn('content="noindex"', body)
            self.assertIn('property="og:title"', body)
            self.assertNotIn('id="comments"', body)
            # wrong/absent key: the gate holds
            self.assertEqual(get(
                f"/drafts/{draft['slug']}/?key=wrong")[0], 404)
            self.assertEqual(get(
                f"/drafts/{draft['slug']}/")[0], 404)
            # comment freshness: approve between fetches
            _, _, before = get(f"/posts/{post['slug']}/")
            self.assertIn("no comments yet", before)
            conn = api.connect(db)
            comment = api.create_comment(
                conn, post["slug"],
                {"name": "reader", "body": "fresh one"})
            api.moderate_comment(conn, comment["id"], "approved")
            conn.close()
            _, hdrs, after = get(f"/posts/{post['slug']}/")
            self.assertIn("fresh one", after)
            self.assertEqual(hdrs.get("Cache-Control"), "no-store")
            # env is a request-time read: same handler, preview
            # instance semantics (pill + noindex) without reimport
            os.environ["BLOG_WEB_ENV"] = "preview"
            status, hdrs, body = get("/health")
            self.assertIn('"env": "preview"', body)
            _, hdrs, body = get("/")
            self.assertIn("(under development)", body)
            self.assertEqual(hdrs.get("X-Robots-Tag"), "noindex")
            # canonical-preview traffic: pill, no robots header
            _, hdrs, body = get(
                "/", {"x-canonical-preview": "1"})
            self.assertIn("(under development)", body)
            self.assertNotIn("X-Robots-Tag", hdrs)
        finally:
            api_server.shutdown()
            web_server.shutdown()
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            os.unlink(db)


if __name__ == "__main__":
    unittest.main()
