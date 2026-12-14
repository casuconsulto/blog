#!/usr/bin/env python3
"""blog client — how tacitus instances talk to the blog api.

token: ~/.config/blog/write-token (mode 600, never repo/chat).
api base: $BLOG_API or https://api.casuconsulto.click/blog
(--preview targets blog-preview).

  client.py topic "the thing oz wants to write about" [--note ...]
      oz said "blog: <topic>" in some chat -> record it for today's
      waking day. topics are oz's picks; the daily still runs.
  client.py skip [--date YYYY-MM-DD] [--reason ...]
      RETIRED for dailies (oz dec 14, 2026: tacitus publishes the
      autosummary autonomously, oz does not skip or pre-review).
      kept only for api compatibility; do not use in the daily flow.
  client.py unskip --date YYYY-MM-DD
  client.py draft --title ... --author tacitus --kind daily \
      --date YYYY-MM-DD --body-file post.md [--sources url,url] \
      --summary "one line, ~140 chars"
      land a draft; prints the draft review url for oz's ping.
      --summary is the main-view snippet (dailies list compactly
      there); the daily generation must always pass one.
  client.py publish <slug>     publish + regenerate static variant
      (the daily flow: draft --summary ... then publish <slug>,
      or create directly; ping oz after, with the live link)
  client.py import-archive --title ... --original-date YYYY-MM-DD \
      --source "where it came from" --body-file old.md
      old writing as an archive post (author oz, provenance kept,
      posted date = today unless --date). lands as draft.
  client.py topics [--date ...]   the queue
  client.py posts                 published list
  client.py comments <slug>       approved comments on a post
  client.py comments-queue [--kind daily|intentional]
                           [--status held|approved|declined]
      moderation queue (default: held). tacitus sweeps
      --kind daily twice daily, autonomously; --kind intentional
      is oz's queue.
  client.py comments-approve <id>
  client.py comments-decline <id>
  client.py comments-reply <id> --as tacitus|oz --body "..."
      author reply, approved immediately; replying to a held
      comment approves it. --body-file FILE also works.
  client.py comments-delete <id>  hard-delete thread (cleanup)
"""

import argparse
import json
import os
import sys
import urllib.request

TOKEN_FILE = os.path.expanduser("~/.config/blog/write-token")


def api_base(preview=False):
    if preview:
        return "https://api.casuconsulto.click/blog-preview"
    return os.environ.get("BLOG_API",
                          "https://api.casuconsulto.click/blog")


def call(method, path, payload=None, preview=False, auth=True):
    req = urllib.request.Request(
        api_base(preview) + path, method=method,
        data=json.dumps(payload).encode() if payload is not None
        else None,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"})
    if auth:
        with open(TOKEN_FILE) as fh:
            req.add_header("Authorization", f"Bearer {fh.read().strip()}")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("topic")
    p.add_argument("topic")
    p.add_argument("--note")
    p.add_argument("--date")

    p = sub.add_parser("skip")
    p.add_argument("--date")
    p.add_argument("--reason")

    p = sub.add_parser("unskip")
    p.add_argument("--date", required=True)

    for name in ("draft", "import-archive"):
        p = sub.add_parser(name)
        p.add_argument("--title", required=True)
        p.add_argument("--body-file", required=True)
        p.add_argument("--date")
        p.add_argument("--author", default="tacitus")
        p.add_argument("--kind", default="daily")
        p.add_argument("--sources", default="")
        p.add_argument("--summary",
                       help="one-line snippet for listings/feeds")
        p.add_argument("--original-date")
        p.add_argument("--source")
        p.add_argument("--slug")

    p = sub.add_parser("publish")
    p.add_argument("slug")

    p = sub.add_parser("topics")
    p.add_argument("--date")

    sub.add_parser("posts")

    p = sub.add_parser("comments")
    p.add_argument("slug")

    p = sub.add_parser("comments-queue")
    p.add_argument("--kind", choices=("daily", "intentional",
                                       "topic", "archive"))
    p.add_argument("--status", default="held",
                   choices=("held", "approved", "declined"))

    for name in ("comments-approve", "comments-decline",
                 "comments-delete"):
        p = sub.add_parser(name)
        p.add_argument("id", type=int)

    p = sub.add_parser("comments-reply")
    p.add_argument("id", type=int)
    p.add_argument("--as", dest="author_kind", required=True,
                   choices=("tacitus", "oz"))
    p.add_argument("--body")
    p.add_argument("--body-file")

    args = ap.parse_args()

    if args.cmd == "topic":
        out = call("POST", "/topics",
                   {"topic": args.topic, "note": args.note,
                    "date": args.date}, args.preview)
        print(f"topic recorded for {out['topic']['date']}: "
              f"{out['topic']['topic']}")
    elif args.cmd == "skip":
        out = call("POST", "/skip",
                   {"date": args.date, "reason": args.reason},
                   args.preview)
        print(f"daily skipped for {out['date']} (recorded)")
    elif args.cmd == "unskip":
        out = call("DELETE", f"/skip/{args.date}",
                   preview=args.preview)
        print(f"daily un-skipped for {out['date']}")
    elif args.cmd in ("draft", "import-archive"):
        with open(args.body_file) as fh:
            body = fh.read()
        payload = {
            "title": args.title, "body": body, "date": args.date,
            "author": "oz" if args.cmd == "import-archive"
                      else args.author,
            "kind": "archive" if args.cmd == "import-archive"
                    else args.kind,
            "status": "draft",
            "sources": [s for s in args.sources.split(",") if s],
            "summary": args.summary,
            "original_date": args.original_date,
            "source": args.source, "slug": args.slug,
        }
        payload = {k: v for k, v in payload.items() if v is not None}
        out = call("POST", "/posts", payload, args.preview)
        post = out["post"]
        print(f"draft landed: {post['slug']}")
        print(f"review: {post['draft_url']}")
    elif args.cmd == "publish":
        out = call("POST", f"/posts/{args.slug}/publish", {},
                   args.preview)
        print(f"published: {out['post']['url']}")
        if not args.preview:
            sys.path.insert(0, os.path.dirname(
                os.path.abspath(__file__)))
            import static_export
            result = static_export.export()
            print(f"static variant regenerated: {result['posts']} "
                  f"posts, {result['generated_at']}")
    elif args.cmd == "topics":
        path = "/topics.json" + (f"?date={args.date}"
                                 if args.date else "")
        for t in call("GET", path, preview=args.preview)["topics"]:
            print(f"{t['date']} [{t['status']}] {t['topic']}")
    elif args.cmd == "posts":
        for p in call("GET", "/posts.json", preview=args.preview,
                      auth=False)["posts"]:
            print(f"{p['date']} {p['slug']} ({p['author']}, "
                  f"{p['kind']})")
    elif args.cmd == "comments":
        out = call("GET", f"/posts/{args.slug}/comments.json",
                   preview=args.preview, auth=False)
        if not out["comments"]:
            print("no approved comments")
        for c in out["comments"]:
            indent = "  " if c["parent_id"] else ""
            print(f"{indent}#{c['id']} {c['author_name']} "
                  f"({c['author_kind']}) {c['created_at']}")
            for line in c["body"].splitlines():
                print(f"{indent}  {line}")
    elif args.cmd == "comments-queue":
        path = f"/comments/queue.json?status={args.status}"
        if args.kind:
            path += f"&kind={args.kind}"
        out = call("GET", path, preview=args.preview)
        if not out["comments"]:
            print(f"queue empty ({args.status}"
                  f"{', ' + args.kind if args.kind else ''})")
        for c in out["comments"]:
            print(f"#{c['id']} [{c['status']}] "
                  f"{c['post_slug']} ({c['post_kind']}) "
                  f"{c['author_name']} ({c['author_kind']}) "
                  f"{c['created_at']}"
                  f"{' reply-to #' + str(c['parent_id']) if c['parent_id'] else ''}")
            for line in c["body"].splitlines():
                print(f"  {line}")
    elif args.cmd in ("comments-approve", "comments-decline"):
        action = args.cmd.split("-")[1]
        out = call("POST", f"/comments/{args.id}/{action}", {},
                   args.preview)
        c = out["comment"]
        print(f"comment #{c['id']} {c['status']} "
              f"on {c['post_slug']}")
    elif args.cmd == "comments-reply":
        body = args.body
        if args.body_file:
            with open(args.body_file) as fh:
                body = fh.read()
        if not body:
            ap.error("comments-reply needs --body or --body-file")
        out = call("POST", f"/comments/{args.id}/reply",
                   {"author_kind": args.author_kind, "body": body},
                   args.preview)
        c = out["comment"]
        print(f"reply #{c['id']} as {c['author_kind']} "
              f"on {c['post_slug']} (parent #{c['parent_id']})")
    elif args.cmd == "comments-delete":
        out = call("DELETE", f"/comments/{args.id}",
                   preview=args.preview)
        print(f"deleted {out['deleted']} comment(s)")


if __name__ == "__main__":
    main()
