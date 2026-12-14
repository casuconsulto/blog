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


if __name__ == "__main__":
    unittest.main()
