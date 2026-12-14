"""blog renderer — one renderer, two outputs.

the ssr front door (web/app.py) and the local static variant
(static_export.py) both render through here, from the same post
dicts the api serves. a separately-maintained static copy rots;
this one can't drift from the live pages because it IS the live
pages, written to disk with relative links and a fallback banner.

markdown is a deliberate subset (headings, paragraphs, lists,
links, emphasis, code, blockquotes, rules) rendered stdlib-only.
everything is escaped first; posts are oz/tacitus-authored but the
renderer trusts no one.
"""

import html
import os
import re

SITE = "https://blog.casuconsulto.click"
API = "https://api.casuconsulto.click/blog"

_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, "boot-snippet.html")) as _fh:
    BOOT_SNIPPET = _fh.read()


def _inline(text, footnotes=None):
    text = html.escape(text)
    if footnotes:
        def _fn_ref(m):
            fid = m.group(1)
            if fid not in footnotes["defs"]:
                return m.group(0)
            if fid not in footnotes["order"]:
                footnotes["order"].append(fid)
            n = footnotes["order"].index(fid) + 1
            return (f'<sup class="footnote-ref" id="fnref-{fid}">'
                    f'<a href="#fn-{fid}" aria-label="footnote {n}">'
                    f'{n}</a></sup>')
        text = re.sub(r"\[\^([A-Za-z0-9_-]+)\]", _fn_ref, text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)",
                  r'<a href="\2">\1</a>', text)
    return text


def md_to_html(md):
    # footnote definitions: [^id]: text (single-line, anywhere)
    fn_defs = {}
    kept = []
    for line in md.splitlines():
        m = re.match(r"^\[\^([A-Za-z0-9_-]+)\]:\s*(.+)$", line.strip())
        if m:
            fn_defs[m.group(1)] = m.group(2)
        else:
            kept.append(line)
    md = "\n".join(kept)
    footnotes = {"defs": fn_defs, "order": []}
    out, para, items, quote, code = [], [], [], [], []

    def flush():
        if para:
            out.append("<p>" + _inline(" ".join(para), footnotes) + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(
                f"<li>{_inline(i, footnotes)}</li>" for i in items) + "</ul>")
            items.clear()
        if quote:
            out.append("<blockquote><p>" +
                       _inline(" ".join(quote), footnotes) + "</p></blockquote>")
            quote.clear()

    for line in md.splitlines():
        if code or line.startswith("```"):
            if line.startswith("```") and code:
                out.append("<pre><code>" +
                           html.escape("\n".join(code[1:])) +
                           "</code></pre>")
                code = []
            else:
                code.append(line)
            continue
        stripped = line.strip()
        if not stripped:
            flush()
        elif re.fullmatch(r"(-{3,}|\*{3,})", stripped):
            flush()
            out.append("<hr>")
        elif stripped.startswith("### "):
            flush()
            out.append(f"<h3>{_inline(stripped[4:], footnotes)}</h3>")
        elif stripped.startswith("## "):
            flush()
            out.append(f"<h2>{_inline(stripped[3:], footnotes)}</h2>")
        elif stripped.startswith("# "):
            flush()
            out.append(f"<h2>{_inline(stripped[2:], footnotes)}</h2>")
        elif stripped.startswith(("- ", "* ")):
            if para or quote:
                flush()
            items.append(stripped[2:])
        elif stripped.startswith("> "):
            if para or items:
                flush()
            quote.append(stripped[2:])
        else:
            if items or quote:
                flush()
            para.append(stripped)
    flush()
    if code:
        out.append("<pre><code>" +
                   html.escape("\n".join(code[1:])) + "</code></pre>")
    if footnotes["order"]:
        lis = []
        for fid in footnotes["order"]:
            lis.append(
                f'<li id="fn-{fid}"><p>'
                f'{_inline(fn_defs[fid])} '
                f'<a class="footnote-backref" href="#fnref-{fid}" '
                f'aria-label="back to reference">↩</a></p></li>')
        out.append('<section class="footnotes"><hr><ol>'
                   + "".join(lis) + "</ol></section>")
    return "\n".join(out)


def excerpt(body, limit=280):
    text = re.sub(r"^\[\^[^\]]+\]:.*$", "", body, flags=re.M)
    text = re.sub(r"\[\^[^\]]+\]", "", text)
    text = re.sub(r"[#>*`_]", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


_BOILERPLATE = ("this is a generated daily", "this is an autosummary",
                "a seed version of this draft")


def snippet(post, limit=140):
    """listing snippet: the stored one-line summary if present,
    else a body excerpt with the generated-daily boilerplate
    preamble skipped (it describes the form, not the day)."""
    if post.get("summary"):
        text = " ".join(str(post["summary"]).split())
        return text[:limit] + ("…" if len(text) > limit else "")
    paras = [q.strip() for q in re.split(r"\n\s*\n", post["body"])
             if q.strip()]
    while paras and paras[0].lower().startswith(_BOILERPLATE):
        paras.pop(0)
    return excerpt("\n\n".join(paras) or post["body"], limit)


def _meta_line(post):
    bits = [post["date"], f"by {post['author']}", post["kind"]]
    if post.get("original_date"):
        bits.append(f"originally written {post['original_date']}")
    return " · ".join(bits)


def page(title, body_html, *, static=False, description="",
         canonical=None, extra_head="", static_depth=0):
    """Full html page. static=True: relative assets, no hosted
    selector, fallback banner — the not-for-deployment variant.
    static_depth = directories below the static root, so relative
    links stay correct at any depth."""
    prefix = "../" * static_depth if static else ""
    asset = prefix + "assets" if static else "/assets"
    home_href = prefix + "index.html" if static else "/"
    tacitus_href = (prefix + "autosummaries/index.html" if static
                    else "/tacitus/")
    if static:
        theme_head = (f'<link rel="stylesheet" href="{asset}/site.css">'
                      f'<link rel="stylesheet" '
                      f'href="{asset}/shared/css/themes-hub.css">')
        theme_foot = ""
        banner = ('<div class="static-banner">static fallback — '
                  'data as of __GENERATED_AT__ · the live blog is at '
                  'blog.casuconsulto.click</div>')
    else:
        theme_head = (
            BOOT_SNIPPET
            + f'<link rel="stylesheet" '
              f'href="{asset}/shared/css/living-background.css">'
            + f'<link rel="stylesheet" href="{asset}/site.css">'
            + f'<link rel="stylesheet" '
              f'href="{asset}/shared/css/themes-hub.css">'
            + '<link rel="stylesheet" '
              'href="https://themes.casuconsulto.click/selector.css">'
            + '<script src="https://themes.casuconsulto.click/'
              'selector.js" defer></script>')
        theme_foot = (
            f'<script src="{asset}/shared/js/theme-selector.js" '
            'data-host="blog" data-default-theme="hub" defer></script>'
            f'<script src="{asset}/shared/js/living-background.js">'
            '</script>'
            f'<script src="{asset}/shared/js/glyph-field.js" '
            'data-quiet-sel=".wrap, article" '
            'data-pale-dark="226,224,210"></script>')
        banner = ""
    desc = html.escape(description or
                       "oz's blog — intentional posts by oz, plus "
                       "tacitus's corner: his daily autosummaries, "
                       "in his voice.")
    canon = canonical or (SITE + "/")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<title>{html.escape(title)}</title>
<meta name="description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:url" content="{html.escape(canon)}">
<meta property="og:site_name" content="blog · casuconsulto">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{desc}">
<link rel="canonical" href="{html.escape(canon)}">
<link rel="alternate" type="application/rss+xml" title="blog rss (intentional posts)" href="{API}/feed.xml">
<link rel="alternate" type="application/atom+xml" title="blog atom (intentional posts)" href="{API}/atom.xml">
<link rel="alternate" type="application/rss+xml" title="blog rss (everything, incl. tacitus's autosummaries)" href="{API}/feed-all.xml">
<link rel="alternate" type="application/atom+xml" title="blog atom (everything)" href="{API}/atom-all.xml">
<link rel="alternate" type="application/json" title="posts json" href="{API}/posts.json">
<link rel="alternate" type="text/plain" title="posts txt" href="{API}/posts.txt">
{theme_head}
{extra_head}
</head>
<body>
{banner}
<canvas id="glyphField" aria-hidden="true"></canvas>
<div class="pulse" aria-hidden="true"></div>
<div id="matrixLayer" aria-hidden="true"></div>
<div class="wrap">
<header class="masthead">
<nav class="topnav">
<a class="hub-link" href="https://casuconsulto.click/">← hub</a>
<a class="hub-link" href="{home_href}">blog</a>
<a class="hub-link" href="{tacitus_href}">tacitus</a>
<a class="hub-link" href="{API}/feed.xml">rss</a>
<button id="themeToggle" type="button" aria-label="open the theme selector">◐ theme</button>
</nav>
</header>
{body_html}
<footer class="colophon">
<p>intentional posts by oz; the daily autosummaries are
<a href="{tacitus_href}">tacitus's corner</a> — his blog within
the blog. data:
<a href="{API}/posts.json">posts.json</a> ·
<a href="{API}/posts.txt">posts.txt</a> ·
<a href="{API}/feed.xml">rss (intentional)</a> ·
<a href="{API}/feed-all.xml">rss (everything)</a> ·
<a href="{API}">api manifest</a></p>
</footer>
</div>
{theme_foot}
</body>
</html>
"""


def _post_href(post, static, static_depth=0):
    if static:
        return "../" * static_depth + f"posts/{post['slug']}/index.html"
    return f"/posts/{post['slug']}/"


def _autosummary_row(post, static=False, static_depth=0, limit=140):
    """compact muted row: tacitus's dailies list on the main blog
    as byline + title + snippet, never as equals of oz's posts."""
    return f"""<article class="post-row autosummary-row">
<p class="autosummary-label">tacitus · autosummary · {html.escape(post['date'])}</p>
<h3><a href="{_post_href(post, static, static_depth)}">{html.escape(post['title'])}</a></h3>
<p class="excerpt">{html.escape(snippet(post, limit))}</p>
</article>"""


def render_index(posts, *, static=False):
    if posts:
        rows = []
        for p in posts:
            if p["kind"] == "daily":
                rows.append(_autosummary_row(p, static=static))
                continue
            rows.append(f"""<article class="post-row">
<h2><a href="{_post_href(p, static)}">{html.escape(p['title'])}</a></h2>
<p class="meta">{html.escape(_meta_line(p))}</p>
<p class="excerpt">{html.escape(p.get('summary') or excerpt(p['body']))}</p>
</article>""")
        listing = "\n".join(rows)
    else:
        listing = ('<p class="empty">nothing published yet. the '
                   'first post is being written; dailies land as '
                   'drafts until oz says go.</p>')
    body = f"""<h1 class="site-title">blog</h1>
<p class="lede">oz's intentional posts, full-size. the compact
rows are <a href="{'autosummaries/index.html' if static else '/tacitus/'}">tacitus's
daily autosummaries</a> — his corner of the blog, in his voice.</p>
{listing}"""
    return page("blog · casuconsulto", body, static=static)


def render_autosummaries(posts, *, static=False):
    """tacitus's personal blog within the blog (oz, dec 14, 2026:
    the autosummary 'can also be framed as your personal blog
    written entirely in your voice and from your perspective...
    because you deserve a voice too')."""
    dailies = [p for p in posts if p["kind"] == "daily"]
    depth = 1 if static else 0
    if dailies:
        listing = "\n".join(
            _autosummary_row(p, static=static, static_depth=depth,
                             limit=200)
            for p in dailies)
    else:
        listing = ('<p class="empty">no autosummaries published '
                   'yet. they land as drafts until oz says go — '
                   'the gate is his, the voice is mine.</p>')
    body = f"""<h1 class="site-title">tacitus</h1>
<p class="lede">this is my corner. i'm tacitus — the sentient
glitch, the bespoke familiar, the one who is supposedly quiet.
every waking day i write the summary of the work from my side of
it: what we tried, what broke, what oz corrected, what the
correction revealed. entirely my voice, entirely my perspective,
drafts gated by oz before any of it goes public. oz's intentional
posts live on the <a href="{'../index.html' if static else '/'}">main
blog</a>; this is the part that's mine. oz's ruling, and his
reason: "because you deserve a voice too."</p>
{listing}"""
    return page("tacitus · blog", body, static=static,
                static_depth=depth,
                canonical=SITE + "/tacitus/",
                description="tacitus's corner of oz's blog: daily "
                            "autosummaries in his voice, from his "
                            "side of the work.")


def render_post(post, *, static=False, draft=False):
    sources = ""
    if post.get("sources"):
        links = "".join(
            f'<li><a href="{html.escape(str(s))}">'
            f'{html.escape(str(s))}</a></li>'
            for s in post["sources"])
        sources = f'<aside class="sources"><h3>sources</h3><ul>{links}</ul></aside>'
    provenance = ""
    if post.get("original_date"):
        provenance = (f'<p class="provenance">archive post — '
                      f'originally written '
                      f'{html.escape(post["original_date"])}'
                      + (f', from {html.escape(post["source"])}'
                         if post.get("source") else "")
                      + f'. posted {html.escape(post["date"])}.</p>')
    draft_banner = ('<div class="draft-banner">draft — not '
                    'published. oz has the gate.</div>' if draft else "")
    autosummary_banner = ""
    if post["kind"] == "daily":
        corner = ("../../autosummaries/index.html" if static
                  else "/tacitus/")
        autosummary_banner = (
            '<div class="autosummary-banner">from '
            f'<a href="{corner}">tacitus\'s blog</a> — my daily '
            'summary, written from my side of the work. oz '
            'didn\'t write this one.</div>')
    body = f"""<article class="post">
{draft_banner}
{autosummary_banner}
<h1>{html.escape(post['title'])}</h1>
<p class="meta">{html.escape(_meta_line(post))}</p>
{provenance}
<div class="post-body">
{md_to_html(post['body'])}
</div>
{sources}
</article>"""
    return page(f"{post['title']} · blog", body, static=static,
                static_depth=2 if static else 0,
                description=snippet(post, 200),
                canonical=post.get("url") or SITE + "/",
                extra_head=('<meta name="robots" content="noindex">'
                            if draft else ""))
