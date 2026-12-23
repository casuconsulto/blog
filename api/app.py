#!/usr/bin/env python3
"""blog api — oz's blog as entries in a database, rendered on demand.

why (dec 13, 2026): oz wants an actual blog. the goal: every waking
day gets a generated daily post — a comprehensive narrative summary
of the day's work, details-in-between included, bylined tacitus —
on top of whatever else was posted that day, unless oz explicitly
says skip it (the skip is recorded for that waking day). topic posts
are oz picking a subject; archive posts are old writings imported
with their original date + provenance preserved. drafts land behind
a gate: oz gets a link, publishes with a word. nothing auto-publishes.

shape is the house shape (cads/tasks/discourse): stdlib python +
sqlite, no framework, bearer-token writes, public redacted reads,
manifest, json/txt twins, rss/atom. the contract is the endpoints;
the provider is a detail. mounted under /blog on
api.casuconsulto.click (preview instance: /blog-preview, same code,
separate db/port via env).

post model: slug, title, date (waking day it covers / posted day),
author (oz|tacitus|oz+tacitus — always honest, generated dailies are
tacitus, never ghostwritten as oz), kind (topic|daily|archive),
body (markdown), status (draft|published), sources (links),
original_date + source (archive provenance: when it was actually
written and where it came from, separate from posted date),
published_at, created/updated. drafts carry an unguessable draft_key
so oz's review link works without exposing drafts publicly.

endpoints (BASE=/blog):
  GET  /blog                          manifest (html for browsers)
  GET  /blog/health                   liveness + published count
  GET  /blog/manifest.json
  GET  /blog/posts.json|.txt          published, newest first
  GET  /blog/posts/<slug>.json|.txt   one post (draft: ?key= or auth)
  GET  /blog/feed.xml                 rss 2.0, intentional only
  GET  /blog/atom.xml                 atom, intentional only
  GET  /blog/feed-all.xml             rss 2.0, everything published
  GET  /blog/atom-all.xml             atom, everything published
  GET  /blog/topics.json              topic queue (auth)
  GET  /blog/skip/<date>.json         is the daily skipped that day
  GET  /blog/.deploy-token            driver deploy token, if present
  POST /blog/posts                    create (auth)
  PUT  /blog/posts/<slug>             revise / publish / unpublish (auth)
  POST /blog/posts/<slug>/publish     publish (auth)
  POST /blog/topics                   record a topic pick (auth)
  PUT  /blog/topics/<id>              mark used/dropped (auth)
  POST /blog/skip                     retired for dailies (oz dec 14:
                                      tacitus publishes autonomously,
                                      no skip); kept for compatibility
  DELETE /blog/skip/<date>            un-skip (auth, compat)
  GET  /blog/posts/<slug>/comments.json|.txt
                                      approved comments, public
  POST /blog/posts/<slug>/comments    visitor comment intake
                                      (anonymous, held for moderation;
                                      json or form; form redirects
                                      back to the post)
  GET  /blog/comments/queue.json      moderation queue (auth;
                                      ?kind=daily|intentional,
                                      ?status=held|approved|declined)
  POST /blog/comments/<id>/approve    approve (auth)
  POST /blog/comments/<id>/decline    decline (auth)
  POST /blog/comments/<id>/reply      reply as tacitus|oz (auth,
                                      approved immediately)
  DELETE /blog/comments/<id>          hard-delete thread (auth)

comments (oz, dec 14, 2026): both blogs get comments. visitor
comments are anonymous (display name optional), always held for
moderation, honeypot + rate limit + length cap, ip stored as
sha256 only. tacitus sweeps his own (daily) queue twice daily and
replies autonomously; comments on oz's intentional posts queue
for oz — tacitus never replies as oz.

env: BLOG_BASE, BLOG_PORT, BLOG_DB, BLOG_WRITE_TOKEN (env/config
only, never repo/chat), BLOG_DEPLOY_TOKEN_FILE,
BLOG_COMMENTS_ENABLED (kill switch: set 0/false/off to close
comment intake while reads stay up; default on).
"""

import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from redact import redact_obj

BASE = os.environ.get("BLOG_BASE", "/blog")
CENTRAL = ZoneInfo("America/Chicago")
SITE = "https://blog.casuconsulto.click"
AUTHORS = ("oz", "tacitus", "oz+tacitus")
KINDS = ("topic", "daily", "archive")
STATUSES = ("draft", "published")

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    date TEXT NOT NULL,
    author TEXT NOT NULL,
    kind TEXT NOT NULL,
    body TEXT NOT NULL,
    summary TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    sources_json TEXT,
    original_date TEXT,
    source TEXT,
    draft_key TEXT,
    published_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS posts_date ON posts(date);
CREATE TABLE IF NOT EXISTS publications (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT,
    intro TEXT,
    author TEXT,
    shape TEXT NOT NULL DEFAULT 'finite',
    status TEXT NOT NULL DEFAULT 'ongoing',
    cadence TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    topic TEXT NOT NULL,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_skips (
    date TEXT PRIMARY KEY,
    reason TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_slug TEXT NOT NULL,
    parent_id INTEGER,
    author_name TEXT NOT NULL DEFAULT 'anonymous',
    author_kind TEXT NOT NULL DEFAULT 'visitor',
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'held',
    ip_hash TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS comments_post
    ON comments(post_slug, status, id);
CREATE INDEX IF NOT EXISTS comments_ip
    ON comments(ip_hash, created_at);
"""

COMMENT_KINDS = ("visitor", "tacitus", "oz")
COMMENT_STATUSES = ("held", "approved", "declined")
COMMENT_BODY_CAP = 4000
COMMENT_NAME_CAP = 80
COMMENT_RATE_LIMIT = 5          # per ip_hash ...
COMMENT_RATE_WINDOW = 600       # ... per 10 minutes (gigglebitch shape)


def comments_enabled():
    """kill switch: BLOG_COMMENTS_ENABLED=0 closes intake only."""
    return os.environ.get("BLOG_COMMENTS_ENABLED", "1").strip() \
        .lower() not in ("0", "false", "off", "no")


class CommentError(ValueError):
    status = 400


class CommentNotFound(CommentError):
    status = 404


class CommentRateLimited(CommentError):
    status = 429


class CommentsClosed(CommentError):
    status = 503


def db_path():
    return os.environ.get(
        "BLOG_DB",
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "data", "blog.db"))


def connect(path=None):
    path = path or db_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # backward-compatible migration: summary added dec 14, 2026
    # (autosummaries distinction); existing prod/preview dbs gain
    # the nullable column in place, old rows read back as None.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(posts)")}
    if "summary" not in cols:
        conn.execute("ALTER TABLE posts ADD COLUMN summary TEXT")
    # publications added dec 14, 2026 (oz: formalize the notion;
    # finite bundles and periodicals/recurring series).
    if "publication" not in cols:
        conn.execute("ALTER TABLE posts ADD COLUMN publication TEXT")
    if "part" not in cols:
        conn.execute("ALTER TABLE posts ADD COLUMN part INTEGER")
    if "issue_label" not in cols:
        conn.execute("ALTER TABLE posts ADD COLUMN issue_label TEXT")
    conn.commit()
    return conn


def waking_day(now=None):
    """The waking day a moment belongs to: boundary ~05:00 central.

    oz's day runs past midnight; work at 02:00 belongs to the day
    that started the previous noon-ish, not the calendar date.
    """
    dt = (now or datetime.now(CENTRAL)).astimezone(CENTRAL)
    if dt.hour < 5:
        dt -= timedelta(days=1)
    return dt.date().isoformat()


def slugify(title, date):
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
    base = base.rstrip("-")
    return f"{date}-{base}" if base else f"{date}-post"


def normalize_post(payload, existing=None):
    """Validate a create/update payload. raises ValueError, no clamping."""
    if not isinstance(payload, dict):
        raise ValueError("post must be a json object")
    out = dict(existing) if existing else {}
    for field in ("title", "date", "author", "kind", "body", "status",
                  "summary", "original_date", "source", "slug",
                  "publication", "part", "issue_label"):
        if payload.get(field) is not None:
            out[field] = payload[field]
    if payload.get("sources") is not None:
        if not isinstance(payload["sources"], list):
            raise ValueError("sources must be a list")
        out["sources"] = payload["sources"]
    out.setdefault("date", waking_day())
    out.setdefault("author", "tacitus")
    out.setdefault("kind", "daily")
    out.setdefault("status", "draft")
    out.setdefault("sources", [])
    out.setdefault("summary", None)
    out.setdefault("publication", None)
    out.setdefault("part", None)
    out.setdefault("issue_label", None)
    if out["publication"] is not None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*",
                            str(out["publication"])):
            raise ValueError("publication must be a slug")
        if not isinstance(out["part"], int) or out["part"] < 1:
            raise ValueError("publication posts require part >= 1")
    elif out["part"] is not None or out["issue_label"]:
        raise ValueError("part/issue_label require publication")
    if out["summary"] is not None:
        if not isinstance(out["summary"], str):
            raise ValueError("summary must be a string")
        # one line, by construction: it is the main-view snippet
        out["summary"] = " ".join(out["summary"].split()) or None
    if not str(out.get("title", "")).strip():
        raise ValueError("title required")
    if not str(out.get("body", "")).strip():
        raise ValueError("body required")
    if out["author"] not in AUTHORS:
        raise ValueError(f"author must be one of {AUTHORS}")
    if out["kind"] not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    if out["status"] not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    for field in ("date", "original_date"):
        if out.get(field):
            datetime.strptime(out[field], "%Y-%m-%d")  # raises if bad
    if out["kind"] == "archive":
        # archive = old writing: provenance is the point, not optional
        if not out.get("original_date"):
            raise ValueError("archive posts require original_date "
                             "(when it was actually written)")
        if not out.get("source"):
            raise ValueError("archive posts require source "
                             "(where it came from)")
        out["author"] = "oz"
    if not out.get("slug"):
        out["slug"] = slugify(out["title"], out["date"])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", out["slug"]):
        raise ValueError("slug must be lowercase ascii + hyphens")
    return out


def post_public(row, include_key=False):
    out = {
        "slug": row["slug"], "title": row["title"], "date": row["date"],
        "author": row["author"], "kind": row["kind"], "body": row["body"],
        "summary": row["summary"],
        "publication": row["publication"], "part": row["part"],
        "issue_label": row["issue_label"],
        "status": row["status"],
        "sources": json.loads(row["sources_json"] or "[]"),
        "original_date": row["original_date"], "source": row["source"],
        "published_at": row["published_at"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
        "url": f"{SITE}/posts/{row['slug']}/",
    }
    if include_key:
        out["draft_key"] = row["draft_key"]
        out["draft_url"] = (f"{SITE}/drafts/{row['slug']}/"
                            f"?key={row['draft_key']}")
    return out


def insert_post(conn, post):
    now = datetime.now(timezone.utc).isoformat()
    published_at = now if post["status"] == "published" else None
    conn.execute(
        "INSERT INTO posts (slug,title,date,author,kind,body,summary,"
        "status,sources_json,original_date,source,draft_key,"
        "published_at,created_at,updated_at,publication,part,"
        "issue_label) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (post["slug"], post["title"], post["date"], post["author"],
         post["kind"], post["body"], post.get("summary"),
         post["status"],
         json.dumps(post["sources"]), post.get("original_date"),
         post.get("source"), secrets.token_urlsafe(18), published_at,
         now, now, post.get("publication"), post.get("part"),
         post.get("issue_label")))
    conn.commit()
    return get_post(conn, post["slug"])


def update_post(conn, slug, payload):
    row = get_post(conn, slug)
    if not row:
        return None
    merged = normalize_post(payload, existing=post_public(row))
    now = datetime.now(timezone.utc).isoformat()
    published_at = row["published_at"]
    if merged["status"] == "published" and not published_at:
        published_at = now
    if merged["status"] == "draft":
        published_at = None
    conn.execute(
        "UPDATE posts SET title=?,date=?,author=?,kind=?,body=?,"
        "summary=?,status=?,sources_json=?,original_date=?,source=?,"
        "published_at=?,updated_at=?,publication=?,part=?,"
        "issue_label=? WHERE slug=?",
        (merged["title"], merged["date"], merged["author"],
         merged["kind"], merged["body"], merged.get("summary"),
         merged["status"],
         json.dumps(merged["sources"]), merged.get("original_date"),
         merged.get("source"), published_at, now,
         merged.get("publication"), merged.get("part"),
         merged.get("issue_label"), slug))
    conn.commit()
    return get_post(conn, slug)


def get_post(conn, slug):
    return conn.execute("SELECT * FROM posts WHERE slug=?",
                        (slug,)).fetchone()


INTENTIONAL_KINDS = ("topic", "archive")


PUBLICATION_SHAPES = ("finite", "periodical")
PUBLICATION_STATUSES = ("ongoing", "complete")


def normalize_publication(payload, existing=None):
    """a publication (oz, dec 14 2026): a first-class bundle of
    posts. shape finite = fixed parts, a complete work in reading
    order; periodical = recurring series, issues appended over
    time, cadence noted (weekly/monthly/irregular/...). status
    ongoing|complete. parts carry order + own dates + optional
    issue_label (vol/issue, date-based, whatever fits)."""
    if not isinstance(payload, dict):
        raise ValueError("publication must be a json object")
    out = dict(existing) if existing else {}
    for field in ("slug", "title", "summary", "intro", "author",
                  "shape", "status", "cadence"):
        if payload.get(field) is not None:
            out[field] = payload[field]
    out.setdefault("shape", "finite")
    out.setdefault("status", "ongoing")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*",
                        str(out.get("slug", ""))):
        raise ValueError("publication slug required (lowercase+hyphens)")
    if not str(out.get("title", "")).strip():
        raise ValueError("publication title required")
    if out.get("author") and out["author"] not in AUTHORS:
        raise ValueError(f"author must be one of {AUTHORS}")
    if out["shape"] not in PUBLICATION_SHAPES:
        raise ValueError(f"shape must be one of {PUBLICATION_SHAPES}")
    if out["status"] not in PUBLICATION_STATUSES:
        raise ValueError(
            f"status must be one of {PUBLICATION_STATUSES}")
    if out.get("summary"):
        out["summary"] = " ".join(str(out["summary"]).split())
    return out


def publication_row(conn, slug):
    return conn.execute("SELECT * FROM publications WHERE slug=?",
                        (slug,)).fetchone()


def upsert_publication(conn, payload):
    slug = payload.get("slug")
    existing = publication_row(conn, slug) if slug else None
    pub = normalize_publication(
        payload, dict(existing) if existing else None)
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO publications (slug,title,summary,intro,author,"
        "shape,status,cadence,created_at,updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(slug) DO UPDATE SET title=excluded.title,"
        "summary=excluded.summary,intro=excluded.intro,"
        "author=excluded.author,shape=excluded.shape,"
        "status=excluded.status,cadence=excluded.cadence,"
        "updated_at=excluded.updated_at",
        (pub["slug"], pub["title"], pub.get("summary"),
         pub.get("intro"), pub.get("author"), pub["shape"],
         pub["status"], pub.get("cadence"),
         existing["created_at"] if existing else now, now))
    conn.commit()
    return publication_row(conn, pub["slug"])


def publication_public(conn, row, include_parts=True):
    parts = []
    if include_parts:
        rows = conn.execute(
            "SELECT * FROM posts WHERE publication=? "
            "AND status='published' ORDER BY part ASC, date ASC",
            (row["slug"],)).fetchall()
        parts = [redact_obj(post_public(r)) for r in rows]
    dates = [p["date"] for p in parts]
    return redact_obj({
        "slug": row["slug"], "title": row["title"],
        "summary": row["summary"], "intro": row["intro"],
        "author": row["author"] or (parts[0]["author"] if parts
                                    else None),
        "shape": row["shape"], "status": row["status"],
        "cadence": row["cadence"],
        "url": f"{SITE}/publications/{row['slug']}/",
        "feed_url": f"{SITE}/publications/{row['slug']}/feed.xml",
        "part_count": len(parts),
        "date": max(dates) if dates else None,
        "date_range": ([min(dates), max(dates)] if dates else None),
        "parts": parts,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    })


def enrich_post(conn, post):
    slug = post.get("publication")
    if not slug:
        post["publication_info"] = None
        post["publication_parts"] = []
        return post
    row = publication_row(conn, slug)
    if row:
        info = publication_public(conn, row)
        post["publication_info"] = {
            k: info[k] for k in
            ("slug", "title", "summary", "intro", "author", "shape",
             "status", "cadence", "url", "feed_url", "part_count",
             "date", "date_range")}
        post["publication_parts"] = [
            {"slug": p["slug"], "title": p["title"],
             "part": p["part"], "issue_label": p["issue_label"],
             "url": p["url"]}
            for p in info["parts"]]
    else:
        post["publication_info"] = {
            "slug": slug, "title": slug, "summary": None,
            "intro": None, "author": post["author"],
            "shape": "finite", "status": "ongoing",
            "cadence": None,
            "url": f"{SITE}/publications/{slug}/",
            "feed_url": f"{SITE}/publications/{slug}/feed.xml",
            "part_count": 0, "date": post["date"],
            "date_range": [post["date"], post["date"]]}
        post["publication_parts"] = []
    return post


def published_posts(conn, kind=None):
    q = "SELECT * FROM posts WHERE status='published'"
    args = []
    if kind:
        kinds = (kind,) if isinstance(kind, str) else tuple(kind)
        q += f" AND kind IN ({','.join('?' * len(kinds))})"
        args.extend(kinds)
    q += " ORDER BY date DESC, published_at DESC, id DESC"
    return [enrich_post(conn, redact_obj(post_public(r)))
            for r in conn.execute(q, args)]


def comment_public(row):
    return redact_obj({
        "id": row["id"], "post_slug": row["post_slug"],
        "parent_id": row["parent_id"],
        "author_name": row["author_name"],
        "author_kind": row["author_kind"], "body": row["body"],
        "created_at": row["created_at"],
    })


def approved_comments(conn, slug):
    rows = conn.execute(
        "SELECT * FROM comments WHERE post_slug=? "
        "AND status='approved' ORDER BY id ASC", (slug,))
    return [comment_public(r) for r in rows]


def _flatten_parent(conn, slug, parent_id, require_approved):
    """one nesting level: a reply to a reply attaches to the
    top-level parent. returns parent id or None."""
    if parent_id in (None, "", 0):
        return None
    try:
        parent_id = int(parent_id)
    except (TypeError, ValueError):
        raise CommentError("parent_id must be an integer")
    row = conn.execute("SELECT * FROM comments WHERE id=?",
                       (parent_id,)).fetchone()
    if not row or row["post_slug"] != slug:
        raise CommentError("parent comment not on this post")
    if require_approved and row["status"] != "approved":
        raise CommentError("parent comment is not public")
    if row["status"] == "declined":
        raise CommentError("parent comment was declined")
    return row["parent_id"] or row["id"]


def create_comment(conn, slug, payload, ip=""):
    """visitor intake. always held; honeypot drops silently
    (returns None, caller answers as if held)."""
    post = get_post(conn, slug)
    if not post or post["status"] != "published":
        raise CommentNotFound("no such post")
    if not comments_enabled():
        raise CommentsClosed("comments are closed right now")
    if str(payload.get("website", "")).strip():
        return None  # honeypot: bots fill the invisible field
    body = str(payload.get("body", "")).strip()
    if not body:
        raise CommentError("comment body required")
    if len(body) > COMMENT_BODY_CAP:
        raise CommentError(
            f"comment too long (cap {COMMENT_BODY_CAP} chars)")
    name = " ".join(str(payload.get("name") or
                        payload.get("author_name") or "").split())
    name = name[:COMMENT_NAME_CAP] or "anonymous"
    parent_id = _flatten_parent(conn, slug, payload.get("parent_id"),
                                require_approved=True)
    ip_hash = hashlib.sha256((ip or "").encode()).hexdigest()
    since = (datetime.now(timezone.utc)
             - timedelta(seconds=COMMENT_RATE_WINDOW)).isoformat()
    recent = conn.execute(
        "SELECT COUNT(*) FROM comments WHERE ip_hash=? "
        "AND created_at>=?", (ip_hash, since)).fetchone()[0]
    if recent >= COMMENT_RATE_LIMIT:
        raise CommentRateLimited(
            "too many comments; wait a few minutes")
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO comments (post_slug,parent_id,author_name,"
        "author_kind,body,status,ip_hash,created_at) "
        "VALUES (?,?,?,'visitor',?,'held',?,?)",
        (slug, parent_id, name, body, ip_hash, now))
    conn.commit()
    return conn.execute("SELECT * FROM comments WHERE id=?",
                        (cur.lastrowid,)).fetchone()


def comment_queue(conn, kind=None, status="held"):
    if status not in COMMENT_STATUSES:
        raise CommentError(f"status must be one of {COMMENT_STATUSES}")
    q = ("SELECT c.*, p.kind AS post_kind, p.title AS post_title "
         "FROM comments c JOIN posts p ON p.slug=c.post_slug "
         "WHERE c.status=?")
    args = [status]
    if kind == "daily":
        q += " AND p.kind='daily'"
    elif kind == "intentional":
        q += " AND p.kind IN ('topic','archive')"
    elif kind in KINDS:
        q += " AND p.kind=?"
        args.append(kind)
    elif kind:
        raise CommentError("kind must be daily|intentional|"
                           "topic|archive")
    q += " ORDER BY c.id ASC"
    out = []
    for r in conn.execute(q, args):
        item = comment_public(r)
        item["status"] = r["status"]
        item["post_kind"] = r["post_kind"]
        item["post_title"] = r["post_title"]
        out.append(item)
    return out


def moderate_comment(conn, comment_id, status):
    if status not in ("approved", "declined"):
        raise CommentError("status must be approved|declined")
    cur = conn.execute("UPDATE comments SET status=? WHERE id=?",
                       (status, comment_id))
    conn.commit()
    if not cur.rowcount:
        raise CommentNotFound("no such comment")
    return conn.execute("SELECT * FROM comments WHERE id=?",
                        (comment_id,)).fetchone()


def reply_comment(conn, comment_id, payload):
    """author reply (auth only): approved immediately. replying to
    a held comment approves it — the reply makes no sense without
    the comment it answers."""
    parent = conn.execute("SELECT * FROM comments WHERE id=?",
                          (comment_id,)).fetchone()
    if not parent:
        raise CommentNotFound("no such comment")
    if parent["status"] == "declined":
        raise CommentError("cannot reply to a declined comment")
    author_kind = payload.get("author_kind") or payload.get("as")
    if author_kind not in ("tacitus", "oz"):
        raise CommentError("author_kind must be tacitus|oz")
    body = str(payload.get("body", "")).strip()
    if not body:
        raise CommentError("reply body required")
    if len(body) > COMMENT_BODY_CAP:
        raise CommentError(
            f"reply too long (cap {COMMENT_BODY_CAP} chars)")
    if parent["status"] == "held":
        conn.execute("UPDATE comments SET status='approved' "
                     "WHERE id=?", (comment_id,))
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO comments (post_slug,parent_id,author_name,"
        "author_kind,body,status,ip_hash,created_at) "
        "VALUES (?,?,?,?,?,'approved',NULL,?)",
        (parent["post_slug"], parent["parent_id"] or parent["id"],
         author_kind, author_kind, body, now))
    conn.commit()
    return conn.execute("SELECT * FROM comments WHERE id=?",
                        (cur.lastrowid,)).fetchone()


def delete_comment(conn, comment_id):
    """hard-delete a comment and its replies (test cleanup /
    true removal). returns rows deleted."""
    cur = conn.execute(
        "DELETE FROM comments WHERE id=? OR parent_id=?",
        (comment_id, comment_id))
    conn.commit()
    if not cur.rowcount:
        raise CommentNotFound("no such comment")
    return cur.rowcount


def comments_txt(comments):
    if not comments:
        return "no approved comments yet.\n"
    lines = []
    for c in comments:
        indent = "  " if c["parent_id"] else ""
        lines.append(f"{indent}{c['author_name']} "
                     f"({c['author_kind']}) {c['created_at']}")
        for line in c["body"].splitlines():
            lines.append(f"{indent}  {line}")
        lines.append("")
    return "\n".join(lines)


def manifest(conn):
    count = conn.execute(
        "SELECT COUNT(*) FROM posts WHERE status='published'"
    ).fetchone()[0]
    return {
        "service": "blog api", "version": "1.3.0",
        "description": "oz's blog as entries in a database, rendered "
                       "on demand. intentional topic + archive posts "
                       "by oz; daily autosummaries are tacitus's own "
                       "blog within the blog, written in his voice "
                       "from his side of the work (oz, dec 14, 2026: "
                       "'because you deserve a voice too'). dailies "
                       "publish autonomously (oz does not pre-review "
                       "or skip them; private information is the one "
                       "hard boundary). intentional posts keep "
                       "their gate.",
        "published_posts": count,
        "kinds": list(KINDS), "authors": list(AUTHORS),
        "comments_enabled": comments_enabled(),
        "publications": "first-class bundles of posts (oz dec 14 "
                        "2026): shape finite (fixed parts, reading "
                        "order, complete) or periodical (recurring "
                        "series, issues appended over time, "
                        "cadence noted); status ongoing|complete; "
                        "listings and main feeds show one item per "
                        "publication linking to its bundle page; "
                        "per-publication feed carries the parts",
        "publication_shapes": list(PUBLICATION_SHAPES),
        "publication_statuses": list(PUBLICATION_STATUSES),
        "comments": "anonymous, held for moderation; tacitus "
                    "sweeps his own queue twice daily and replies; "
                    "comments on oz's posts queue for oz",
        "endpoints": {
            "posts_json": f"{BASE}/posts.json",
            "posts_txt": f"{BASE}/posts.txt",
            "post_json": f"{BASE}/posts/<slug>.json",
            "feed_rss": f"{BASE}/feed.xml",
            "feed_atom": f"{BASE}/atom.xml",
            "feed_rss_all": f"{BASE}/feed-all.xml",
            "feed_atom_all": f"{BASE}/atom-all.xml",
            "manifest_json": f"{BASE}/manifest.json",
            "health": f"{BASE}/health",
            "skip_check": f"{BASE}/skip/<date>.json",
            "post_comments_json":
                f"{BASE}/posts/<slug>/comments.json",
            "post_comments_txt":
                f"{BASE}/posts/<slug>/comments.txt",
            "submit_comment":
                f"POST {BASE}/posts/<slug>/comments "
                "(anonymous, held for moderation)",
            "comment_queue":
                f"GET {BASE}/comments/queue.json (Bearer token)",
            "create_post": f"POST {BASE}/posts (Bearer token)",
            "publications_json": f"{BASE}/publications.json",
            "publication_json":
                f"{BASE}/publications/<slug>.json",
            "publication_feed":
                f"{BASE}/publications/<slug>/feed.xml",
            "upsert_publication":
                f"POST {BASE}/publications (Bearer token)",
            "record_topic": f"POST {BASE}/topics (Bearer token)",
            "record_skip": f"POST {BASE}/skip (Bearer token)",
        },
        "pages": {"blog": SITE + "/",
                  "oz": SITE + "/oz/",
                  "publication": SITE + "/publications/<slug>/",
                  "tacitus": SITE + "/tacitus/",
                  "autosummaries": SITE + "/autosummaries/",
                  "hub": "https://casuconsulto.click/"},
    }


def posts_txt(posts):
    lines = ["blog — published posts, newest first", ""]
    for p in posts:
        lines.append(f"{p['date']}  {p['title']}  "
                     f"(by {p['author']}, {p['kind']})")
        if p.get("original_date"):
            lines.append(f"  originally written {p['original_date']}"
                         f" — {p.get('source') or ''}")
        if p.get("summary"):
            lines.append(f"  {p['summary']}")
        lines.append(f"  {p['url']}")
        lines.append("")
    return "\n".join(lines)


def post_txt(p):
    head = [p["title"], f"{p['date']} · by {p['author']} · {p['kind']}"]
    if p.get("original_date"):
        head.append(f"originally written {p['original_date']}"
                    f" — {p.get('source') or ''}")
    if p.get("summary"):
        head.append(p["summary"])
    return "\n".join(head) + "\n\n" + p["body"] + "\n"


def _excerpt(body, limit=400):
    text = re.sub(r"[#>*`_]", "", body).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def collapse_feed_posts(posts):
    """main feeds: one item per publication (linking to the bundle),
    positioned at its newest part; standalone posts as themselves.
    per-publication feeds carry the parts/issues themselves."""
    out, seen = [], set()
    for p in posts:
        info = p.get("publication_info")
        if info:
            if info["slug"] in seen:
                continue
            seen.add(info["slug"])
            unit = "issues" if info["shape"] == "periodical" \
                else "parts"
            out.append({
                "title": info["title"], "url": info["url"],
                "published_at": p.get("published_at"),
                "created_at": p["created_at"],
                "author": info["author"] or p["author"],
                "kind": "publication",
                "summary": (info.get("summary") or "") +
                f" ({info['part_count']} {unit}, "
                f"{info['status']})",
                "body": info.get("intro") or info.get("summary")
                or ""})
        else:
            out.append(p)
    return out


def feed_rss(posts, everything=False, collapse=True):
    if collapse:
        posts = collapse_feed_posts(posts)
    items = []
    for p in posts:
        pub = ""
        if p.get("published_at"):
            dt = datetime.fromisoformat(p["published_at"])
            pub = (f"<pubDate>{format_datetime(dt)}</pubDate>")
        items.append(
            "<item>"
            f"<title>{html.escape(p['title'])}</title>"
            f"<link>{html.escape(p['url'])}</link>"
            f"<guid>{html.escape(p['url'])}</guid>{pub}"
            f"<author>{html.escape(p['author'])}</author>"
            f"<category>{html.escape(p['kind'])}</category>"
            f"<description>{html.escape(p.get('summary') or _excerpt(p['body']))}"
            "</description></item>")
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<rss version="2.0"><channel>'
            "<title>blog · casuconsulto</title>"
            f"<link>{SITE}/</link>"
            "<description>" + (
                "oz's blog, everything — intentional posts by oz "
                "plus tacitus's daily autosummaries."
                if everything else
                "oz's blog — intentional topic and archive posts "
                "by oz. tacitus's daily autosummaries live in the "
                "all-posts feed.") + "</description>"
            + "".join(items) + "</channel></rss>\n")


def feed_atom(posts, everything=False, collapse=True):
    if collapse:
        posts = collapse_feed_posts(posts)
    entries = []
    for p in posts:
        updated = p.get("published_at") or p["created_at"]
        entries.append(
            "<entry>"
            f"<title>{html.escape(p['title'])}</title>"
            f'<link href="{html.escape(p["url"])}"/>'
            f"<id>{html.escape(p['url'])}</id>"
            f"<updated>{html.escape(updated)}</updated>"
            f"<author><name>{html.escape(p['author'])}</name></author>"
            f"<summary>{html.escape(p.get('summary') or _excerpt(p['body']))}</summary>"
            "</entry>")
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<feed xmlns="http://www.w3.org/2005/Atom">'
            "<title>blog · casuconsulto</title>"
            f'<link href="{SITE}/"/><id>{SITE}/</id>'
            + "".join(entries) + "</feed>\n")


class Handler(BaseHTTPRequestHandler):
    server_version = "blog-api/1.0"
    protocol_version = "HTTP/1.1"  # proxy truncates close-delimited

    def log_message(self, fmt, *args):
        import sys
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _send(self, code, body, content_type, cache=True):
        data = body.encode() if isinstance(body, str) else body
        # conditional requests: pollers (casu-gitlog blog feed, every
        # 120s) send If-None-Match and get a bodyless 304 while the
        # payload is unchanged, instead of the full posts.json.
        etag = None
        if cache and code == 200 and self.command in ("GET", "HEAD"):
            etag = '"' + hashlib.sha256(data).hexdigest() + '"'
            inm = self.headers.get("If-None-Match", "")
            tags = [t.strip().removeprefix("W/") for t in inm.split(",")]
            if etag in tags or "*" in tags:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control",
                                 "public, max-age=60, s-maxage=300, "
                                 "stale-while-revalidate=600")
                self.end_headers()
                return
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if etag:
            self.send_header("ETag", etag)
        if cache and self.command == "GET":
            self.send_header("Cache-Control",
                             "public, max-age=60, s-maxage=300, "
                             "stale-while-revalidate=600")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, code, obj, cache=True):
        self._send(code, json.dumps(obj, ensure_ascii=False, indent=1),
                   "application/json; charset=utf-8", cache=cache)

    def _authed(self):
        token = os.environ.get("BLOG_WRITE_TOKEN", "")
        if not token:
            return None
        auth = self.headers.get("Authorization", "")
        supplied = auth[7:] if auth.startswith("Bearer ") else ""
        return hmac.compare_digest(supplied, token)

    def _require_auth(self):
        authed = self._authed()
        if authed is None:
            self._json(503, {"error": "writes not configured"},
                       cache=False)
            return False
        if not authed:
            self._json(401, {"error": "bearer token required"},
                       cache=False)
            return False
        return True

    def _payload(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) or b"{}"
        if "application/x-www-form-urlencoded" in \
                self.headers.get("Content-Type", ""):
            return {k: v[0] for k, v in
                    parse_qs(raw.decode("utf-8", "replace")).items()}
        return json.loads(raw)

    def _is_form(self):
        return "application/x-www-form-urlencoded" in \
            self.headers.get("Content-Type", "")

    def _redirect(self, url):
        self.send_response(303)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _client_ip(self):
        forwarded = self.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return self.client_address[0] if self.client_address else ""

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        conn = connect()
        try:
            if path in (BASE, "/"):
                m = manifest(conn)
                if query.get("format", [None])[0] == "json" or \
                        "text/html" not in self.headers.get("Accept", ""):
                    return self._json(200, m)
                links = "".join(
                    f'<li><a href="{v.split(" ")[-1]}">{k}</a></li>'
                    for k, v in m["endpoints"].items()
                    if not v.startswith("POST"))
                return self._send(200, f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>blog api</title>
<link rel="alternate" type="application/json" href="{BASE}/posts.json">
<link rel="alternate" type="text/plain" href="{BASE}/posts.txt">
<link rel="alternate" type="application/rss+xml" href="{BASE}/feed.xml">
</head><body>
<h1>blog api</h1><p>{m['description']}</p>
<p>{m['published_posts']} published posts. dumb clients welcome.</p>
<ul>{links}</ul>
<p>read it at <a href="{SITE}/">blog.casuconsulto.click</a></p>
</body></html>""", "text/html; charset=utf-8")
            if path == f"{BASE}/health":
                return self._json(200, {
                    "ok": True, "service": "blog-api",
                    "published": manifest(conn)["published_posts"]})
            if path == f"{BASE}/manifest.json":
                return self._json(200, manifest(conn))
            if path == f"{BASE}/.deploy-token":
                token_file = os.environ.get("BLOG_DEPLOY_TOKEN_FILE") or \
                    os.path.join(os.path.dirname(
                        os.path.abspath(__file__)), ".deploy-token")
                try:
                    with open(token_file) as fh:
                        return self._send(200, fh.read(),
                                          "text/plain", cache=False)
                except OSError:
                    return self._json(404, {"error": "no token"},
                                      cache=False)
            if path in (f"{BASE}/posts.json", f"{BASE}/posts"):
                kind = query.get("kind", [None])[0]
                return self._json(200, {"posts": published_posts(
                    conn, kind if kind in KINDS else None)})
            if path == f"{BASE}/posts.txt":
                return self._send(200, posts_txt(published_posts(conn)),
                                  "text/plain; charset=utf-8")
            if path in (f"{BASE}/feed.xml", f"{BASE}/feed-all.xml"):
                everything = path.endswith("feed-all.xml")
                posts = published_posts(
                    conn, None if everything else INTENTIONAL_KINDS)
                return self._send(
                    200, feed_rss(posts, everything=everything),
                    "application/rss+xml; charset=utf-8")
            if path in (f"{BASE}/atom.xml", f"{BASE}/atom-all.xml"):
                everything = path.endswith("atom-all.xml")
                posts = published_posts(
                    conn, None if everything else INTENTIONAL_KINDS)
                return self._send(
                    200, feed_atom(posts, everything=everything),
                    "application/atom+xml; charset=utf-8")
            if path in (f"{BASE}/publications.json",
                        f"{BASE}/publications"):
                rows = conn.execute(
                    "SELECT * FROM publications ORDER BY slug"
                ).fetchall()
                pubs = [publication_public(conn, r) for r in rows]
                pubs = [x for x in pubs if x["part_count"]]
                return self._json(200, {"publications": pubs})
            m = re.fullmatch(re.escape(BASE) +
                             r"/publications/([a-z0-9-]+)/feed\.xml",
                             path)
            if m:
                row = publication_row(conn, m.group(1))
                if not row:
                    return self._json(404,
                                      {"error": "no such publication"})
                info = publication_public(conn, row)
                parts = sorted(info["parts"],
                               key=lambda x: x["date"], reverse=True)
                return self._send(
                    200, feed_rss(parts, everything=True,
                                  collapse=False),
                    "application/rss+xml; charset=utf-8")
            m = re.fullmatch(re.escape(BASE) +
                             r"/publications/([a-z0-9-]+)"
                             r"(\.json|\.txt)?", path)
            if m:
                row = publication_row(conn, m.group(1))
                if not row:
                    return self._json(404,
                                      {"error": "no such publication"})
                info = publication_public(conn, row)
                if m.group(2) == ".txt":
                    lines = [info["title"], "",
                             info.get("summary") or "", ""]
                    for part in info["parts"]:
                        lines.append(
                            f"part {part['part']}: {part['title']} "
                            f"({part['date']})\n  {part['url']}")
                    return self._send(
                        200, "\n".join(lines) + "\n",
                        "text/plain; charset=utf-8")
                return self._json(200, {"publication": info})
            m = re.fullmatch(
                re.escape(BASE) +
                r"/posts/([a-z0-9-]+)/comments(\.json|\.txt)?", path)
            if m:
                row = get_post(conn, m.group(1))
                if not row or row["status"] != "published":
                    return self._json(404, {"error": "no such post"})
                comments = approved_comments(conn, m.group(1))
                if m.group(2) == ".txt":
                    return self._send(
                        200, comments_txt(comments),
                        "text/plain; charset=utf-8", cache=False)
                return self._json(200, {
                    "post_slug": m.group(1),
                    "comments_enabled": comments_enabled(),
                    "comments": comments}, cache=False)
            if path == f"{BASE}/comments/queue.json":
                if not self._require_auth():
                    return
                try:
                    queue = comment_queue(
                        conn, kind=query.get("kind", [None])[0],
                        status=query.get("status", ["held"])[0])
                except CommentError as exc:
                    return self._json(exc.status,
                                      {"error": str(exc)},
                                      cache=False)
                return self._json(200, {"comments": queue},
                                  cache=False)
            m = re.fullmatch(re.escape(BASE) +
                             r"/posts/([a-z0-9-]+)(\.json|\.txt)?", path)
            if m:
                row = get_post(conn, m.group(1))
                if not row:
                    return self._json(404, {"error": "no such post"})
                if row["status"] != "published":
                    key = query.get("key", [""])[0]
                    if not (self._authed() or
                            (key and row["draft_key"] and
                             hmac.compare_digest(key, row["draft_key"]))):
                        return self._json(404, {"error": "no such post"},
                                          cache=False)
                    post = enrich_post(conn, redact_obj(
                        post_public(row, include_key=True)))
                    return self._json(200, {"post": post}, cache=False)
                post = enrich_post(conn, redact_obj(post_public(row)))
                if m.group(2) == ".txt":
                    return self._send(200, post_txt(post),
                                      "text/plain; charset=utf-8")
                return self._json(200, {"post": post})
            if path == f"{BASE}/topics.json":
                if not self._require_auth():
                    return
                date = query.get("date", [None])[0]
                q = "SELECT * FROM topics"
                args = []
                if date:
                    q += " WHERE date=?"
                    args.append(date)
                q += " ORDER BY date DESC, id DESC"
                return self._json(200, {"topics": [
                    dict(r) for r in conn.execute(q, args)]},
                    cache=False)
            m = re.fullmatch(re.escape(BASE) +
                             r"/skip/(\d{4}-\d{2}-\d{2})\.json", path)
            if m:
                row = conn.execute(
                    "SELECT * FROM daily_skips WHERE date=?",
                    (m.group(1),)).fetchone()
                return self._json(200, {
                    "date": m.group(1), "skip": bool(row),
                    "reason": row["reason"] if row else None},
                    cache=False)
            return self._json(404, {"error": "no such route",
                                    "manifest": f"{BASE}/manifest.json"})
        finally:
            conn.close()

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        comment_m = re.fullmatch(
            re.escape(BASE) + r"/posts/([a-z0-9-]+)/comments", path)
        moderate_m = re.fullmatch(
            re.escape(BASE) +
            r"/comments/(\d+)/(approve|decline|reply)", path)
        if path not in (f"{BASE}/posts", f"{BASE}/topics",
                        f"{BASE}/publications",
                        f"{BASE}/skip") and not comment_m \
                and not moderate_m and not re.fullmatch(
                re.escape(BASE) + r"/posts/[a-z0-9-]+/publish", path):
            return self._json(404, {"error": "no such route"},
                              cache=False)
        if not comment_m and not self._require_auth():
            return
        try:
            payload = self._payload()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._json(400, {"error": str(exc)}, cache=False)
        conn = connect()
        try:
            if comment_m:
                slug = comment_m.group(1)
                back = f"{SITE}/posts/{slug}/"
                try:
                    row = create_comment(conn, slug, payload,
                                         ip=self._client_ip())
                except CommentError as exc:
                    if self._is_form():
                        state = {429: "rate-limited",
                                 503: "closed"}.get(exc.status,
                                                    "error")
                        return self._redirect(
                            f"{back}?comment={state}#comments")
                    return self._json(exc.status,
                                      {"error": str(exc)},
                                      cache=False)
                if self._is_form():
                    return self._redirect(
                        f"{back}?comment=held#comments")
                # honeypot drops answer exactly like a held comment
                return self._json(201, {
                    "comment": {"post_slug": slug,
                                "status": "held",
                                "id": row["id"] if row else None},
                    "note": "held for moderation"}, cache=False)
            if moderate_m:
                comment_id, action = int(moderate_m.group(1)), \
                    moderate_m.group(2)
                try:
                    if action == "reply":
                        row = reply_comment(conn, comment_id, payload)
                    else:
                        row = moderate_comment(
                            conn, comment_id,
                            "approved" if action == "approve"
                            else "declined")
                except CommentError as exc:
                    return self._json(exc.status,
                                      {"error": str(exc)},
                                      cache=False)
                out = comment_public(row)
                out["status"] = row["status"]
                return self._json(200, {"comment": out},
                                  cache=False)
            if path == f"{BASE}/publications":
                try:
                    row = upsert_publication(conn, payload)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)},
                                      cache=False)
                return self._json(201, {"publication":
                                        publication_public(conn, row)},
                                  cache=False)
            if path == f"{BASE}/posts":
                try:
                    post = normalize_post(payload)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)},
                                      cache=False)
                if get_post(conn, post["slug"]):
                    return self._json(409, {
                        "error": f"slug {post['slug']} exists; "
                                 "PUT to revise"}, cache=False)
                row = insert_post(conn, post)
                return self._json(201, {"post": post_public(
                    row, include_key=True)}, cache=False)
            if path.endswith("/publish"):
                slug = path.split("/")[-2]
                row = update_post(conn, slug, {"status": "published"})
                if not row:
                    return self._json(404, {"error": "no such post"},
                                      cache=False)
                return self._json(200, {"post": post_public(row)},
                                  cache=False)
            if path == f"{BASE}/topics":
                topic = str(payload.get("topic", "")).strip()
                if not topic:
                    return self._json(400, {"error": "topic required"},
                                      cache=False)
                date = payload.get("date") or waking_day()
                now = datetime.now(timezone.utc).isoformat()
                cur = conn.execute(
                    "INSERT INTO topics (date,topic,note,status,"
                    "created_at,updated_at) VALUES (?,?,?,'queued',?,?)",
                    (date, topic, payload.get("note"), now, now))
                conn.commit()
                row = conn.execute("SELECT * FROM topics WHERE id=?",
                                   (cur.lastrowid,)).fetchone()
                return self._json(201, {"topic": dict(row)},
                                  cache=False)
            if path == f"{BASE}/skip":
                date = payload.get("date") or waking_day()
                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    "INSERT INTO daily_skips (date,reason,created_at) "
                    "VALUES (?,?,?) ON CONFLICT(date) DO UPDATE SET "
                    "reason=excluded.reason",
                    (date, payload.get("reason"), now))
                conn.commit()
                return self._json(201, {"date": date, "skip": True},
                                  cache=False)
        finally:
            conn.close()

    def do_PUT(self):
        path = urlparse(self.path).path.rstrip("/")
        if not self._require_auth():
            return
        try:
            payload = self._payload()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._json(400, {"error": str(exc)}, cache=False)
        conn = connect()
        try:
            m = re.fullmatch(re.escape(BASE) + r"/posts/([a-z0-9-]+)",
                             path)
            if m:
                try:
                    row = update_post(conn, m.group(1), payload)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)},
                                      cache=False)
                if not row:
                    return self._json(404, {"error": "no such post"},
                                      cache=False)
                return self._json(200, {"post": post_public(
                    row, include_key=True)}, cache=False)
            m = re.fullmatch(re.escape(BASE) +
                             r"/publications/([a-z0-9-]+)", path)
            if m:
                try:
                    row = upsert_publication(
                        conn, {**payload, "slug": m.group(1)})
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)},
                                      cache=False)
                return self._json(200, {"publication":
                                        publication_public(conn, row)},
                                  cache=False)
            m = re.fullmatch(re.escape(BASE) + r"/topics/(\d+)", path)
            if m:
                status = payload.get("status")
                if status not in ("queued", "used", "dropped"):
                    return self._json(400, {"error": "bad status"},
                                      cache=False)
                conn.execute(
                    "UPDATE topics SET status=?,updated_at=? WHERE id=?",
                    (status, datetime.now(timezone.utc).isoformat(),
                     int(m.group(1))))
                conn.commit()
                row = conn.execute("SELECT * FROM topics WHERE id=?",
                                   (int(m.group(1)),)).fetchone()
                if not row:
                    return self._json(404, {"error": "no such topic"},
                                      cache=False)
                return self._json(200, {"topic": dict(row)},
                                  cache=False)
            return self._json(404, {"error": "no such route"},
                              cache=False)
        finally:
            conn.close()

    def do_DELETE(self):
        path = urlparse(self.path).path.rstrip("/")
        m = re.fullmatch(re.escape(BASE) + r"/skip/(\d{4}-\d{2}-\d{2})",
                         path)
        p = re.fullmatch(re.escape(BASE) + r"/posts/([a-z0-9-]+)", path)
        c = re.fullmatch(re.escape(BASE) + r"/comments/(\d+)", path)
        if not m and not p and not c:
            return self._json(404, {"error": "no such route"},
                              cache=False)
        if not self._require_auth():
            return
        conn = connect()
        try:
            if c:
                try:
                    deleted = delete_comment(conn, int(c.group(1)))
                except CommentError as exc:
                    return self._json(exc.status,
                                      {"error": str(exc)},
                                      cache=False)
                return self._json(200, {"deleted": deleted},
                                  cache=False)
            if p:
                cur = conn.execute("DELETE FROM posts WHERE slug=?",
                                   (p.group(1),))
                conn.commit()
                if not cur.rowcount:
                    return self._json(404, {"error": "no such post"},
                                      cache=False)
                return self._json(200, {"deleted": p.group(1)},
                                  cache=False)
            conn.execute("DELETE FROM daily_skips WHERE date=?",
                         (m.group(1),))
            conn.commit()
            return self._json(200, {"date": m.group(1), "skip": False},
                              cache=False)
        finally:
            conn.close()


def main():
    port = int(os.environ.get("BLOG_PORT", "8021"))
    connect().close()
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
