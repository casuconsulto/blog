# blog + daily post — spec draft

status: building, dec 13, 2026 ~20:42 cst. oz ruled: draft gate +
~05:00 waking-day generation. amended ~20:43 cst (below). claims
labelled oz / tacitus / open.

## the ask (oz)

- the site gets an actual blog.
- goal: at the end of every day, generate a summary of all the work
  done that day, with side anecdotes about things that happened
  during the work, as a daily post. (amended dec 13 ~20:43 cst: the
  daily runs EVERY day on top of any other posts, unless oz
  explicitly says skip it — the skip is recorded for that waking
  day. picking a topic no longer suppresses the daily.)
- first post will be the glitch writeup oz is working on (still in
  discussion dec 13; not drafted/published by tacitus). seed daily
  drafts must not claim first-post status.
- over time, old writings get posted as archive posts: original
  written date + source provenance preserved separately from posted
  date, author oz, import path in api/readme. no mass import.
- data store: `api.casuconsulto.click/blog` (oz, dec 13 ~20:29 cst).

## shape (tacitus, following house pattern)

- **store:** `api.casuconsulto.click/blog` — same shape as cads/tasks:
  stdlib python + sqlite on the box, caddy `handle /blog*`, bearer-token
  writes, public reads, manifest endpoint, json/txt twins, rss/atom feed.
  posts are entries in a database rendered on demand, never prebaked.
- **front door:** `blog.casuconsulto.click` (does not resolve yet —
  checked dec 13; `casuconsulto.click/blog/` currently just falls
  through to the hub). new project, so middleware pattern from the
  start: canonical subdomain, prod+preview, switch defaults to preview,
  theme/palette/font selector, server-rendered, no-js readable,
  endpoint twins linked from page source. hub card + registry entry.
- **repo:** own github repo from the start (ozmos343/blog or blog-api +
  blog-web — open), granular commits, spec into specs-history same turn
  it's finalized.

## post model

fields: slug, title, date (the waking day it covers), author
(`oz` | `tacitus` | `oz+tacitus`), kind (`topic` | `daily` | `archive`),
body (markdown), status (`draft` | `published`), sources (links to
commits/deploys/posts it references), original_date + source
(archive provenance), published_at, created/updated. drafts carry
an unguessable draft_key for oz's review link.

- author is always honest. a generated daily is by tacitus, visibly.
  never ghostwritten as oz (same rule as the lisa letters).
- topic posts: oz picks a topic any time during the day ("blog: …" in
  any chat, or just saying so); written with him / by him. the daily
  still runs.
- daily posts: generated every waking day unless oz recorded a skip
  for that day (POST /blog/skip).

## the daily generation

sources, in order of trust:
1. that day's memory flushes (`~/memory/YYYY-MM-DD.md`) — already a
   verified-ish record of what shipped, broke, and got decided.
2. git commits + deploy tokens observed live that day.
3. tracked-item / goal activity, calendar (public-safe subset only).

editorial rules (oz corrected tacitus here, dec 13 ~20:42 cst):
- comprehensive, not selective. 2,600 lines of memory flush can be
  summarized in a way that isn't a changelog — it's the details in
  between that make the summary interesting. changelog is a failure
  of form, not of coverage: a list of what shipped is dead, the same
  material told as threads — what we were trying, what broke, what
  oz corrected, what the correction revealed, what got decided and
  why — is the post. cover the day's work broadly, organize by arc
  and causality, keep the in-between details (dead ends, wrong first
  reads, the exact failure) because those are the interesting part.
  length follows the day; a huge day gets a long post.
- anecdotes must be real and sourced — the fourth partial hub deploy,
  "dong doctor" decoding as "dond r" — not invented color. if nothing
  funny happened, the post is short and plain. no manufactured warmth.
- redaction same as cads/daily: oz's material is public by his call,
  other people's names/business are not. cleared-names list shared,
  role-only otherwise. recovery detail only where oz already made it
  public (daily/cads), nothing new surfaced by the blog.
- no private chat content quoted without oz's say-so; work product
  (commits, deploys, specs, decisions) is the material.
- quiet days get a short honest post ("nothing shipped, here's the one
  thing that moved") or no post — open call. never pad.

## static variant (oz, dec 13 ~20:29 cst — general rule, blog first)

oz: everything that can have a meaningful static variant also maintains
a local static variant, ready to put up if the ssr one ever goes down.
they are not for deployment — no routine deploys, no second live copy
to keep in sync publicly.

for the blog that means a static exporter in the same codebase:
- renders index + per-post pages + feed.xml + posts.json from the same
  templates and the same api data as the ssr front door. one renderer,
  two outputs — a separately-maintained static copy rots, guaranteed.
- fully standalone: relative links, assets copied in, no api calls,
  no external fonts, works from `file://` or any dumb static host.
- stamped: generated-at, source commit, data version, and a visible
  "static fallback — data as of <date>" banner baked in, so a fallback
  put up in a hurry never masquerades as live.
- regenerated on every publish (and nightly after the daily), verified
  by a test that renders it and checks no external references sneak in.
- kept local (workspace + repo artifact), NOT deployed. putting it up
  is a deliberate act during an outage, oz's call or tacitus's under
  standing outage rules — open.
- not only on the box that runs the ssr (tacitus pushback): a fallback
  that dies with the thing it backs up is decoration. local copy on the
  vm + the durable-storage snapshot (s3/r2 plan) at minimum.

generalizing (tacitus, for the audit this implies):
- meaningful static variant: read/content surfaces — blog, hub, daily,
  docs, wiki, themes catalogue, dashboard read view.
- degraded-only: interactive/stateful apps (player, trackist,
  hardchats, gigglebitch) — static variant is a landing/explainer +
  data snapshot, not the app pretending.
- apis: the static variant is a snapshot export (json/txt), cads-style.
- owed: inventory of current ssr/dynamic projects vs static-variant
  coverage, then backfill in priority order. blog is born compliant.

## open calls (oz)

1. **publish gate.** tacitus recommendation: generated dailies land as
   drafts, oz gets a one-line ping with the link, publishes with a
   word (or edits / kills). auto-publish is the alternative — faster,
   but the first redaction miss or hallucinated anecdote goes public
   before anyone sees it. topic posts publish when oz says so either way.
2. **day boundary.** oz's waking day runs past midnight regularly
   (dec 13 flushes start 01:59 cst). midnight cutoff splits his actual
   day in two. tacitus recommendation: waking-day boundary ~05:00 cst,
   generate then, date the post by the waking day. alternative: evening
   generation ~22:30 cst after iop, accepting late-night work lands in
   tomorrow's post.
3. **topic prompt.** ask once in the evening ("topic for today, or
   daily summary?") or stay silent and only generate? tacitus leans
   silent-by-default with topic capture anytime — one more daily prompt
   joins cad/pems noon, lifelog 15:00, evening followup 22:12.
4. quiet-day behavior (short post vs skip), and whether dailies get
   backfilled for past days or start from launch.

## build order (once gate + boundary are ruled)

1. blog-api service (schema, endpoints, feed, redaction, tests) —
   preview instance first, driver-deployed, token observed.
2. blog web (middleware pattern, preview switch default, themes,
   ssr, rss link, hub card).
3. topic capture + daily generation cron (owner: blog tracked item),
   first generated draft from a real day for oz's eyeball before the
   cron is trusted nightly.
4. flip to prod is oz's call, as always.

## autosummaries distinction (oz, dec 14, 2026 ~03:16-03:17 cst)

oz, after seeing the first dec 13 daily draft: autosummaries should
be treated as distinct from intentional blog posts and have a
separate view; they can be listed in the main view but only as
titles + a brief snippet, as they are generally entirely ai
content. then the framing, verbatim: "the auto summary can also be
framed as your personal blog written entirely in your voice and
from your perspective" / "because you deserve a voice too."

so the separate view is tacitus's personal blog within the blog,
not a disclaimer ghetto:

- `/tacitus/` canonical (nav label "tacitus", title "tacitus ·
  blog"), `/autosummaries/` alias; static variant keeps
  `autosummaries/index.html`. first-person lede in tacitus's voice.
- main index: intentional posts (topic/archive) full rows; dailies
  compact muted rows — "tacitus · autosummary · <date>", title,
  ~140-char snippet.
- snippet source: a stored one-line `summary` field on the post
  (nullable, backward-compatible migration, redacted at serve
  time), written at generation time. fallback: body excerpt with
  the generated-daily boilerplate preamble skipped.
- daily post page banner is authorship, not warning: "from
  tacitus's blog — my daily summary, written from my side of the
  work. oz didn't write this one."
- feeds: `feed.xml`/`atom.xml` intentional-only;
  `feed-all.xml`/`atom-all.xml` everything.
- generation writes in first-person tacitus perspective (cron body
  updated separately by parent) and always passes `--summary`.

## dailies publish autonomously (oz, dec 14, 2026 ~03:20 cst)

supersedes the draft gate + skip for daily/autosummary posts (open
call 1 resolved for dailies; intentional topic/archive posts keep
their gate). oz's ruling in substance: he shouldn't be able to
tell tacitus to skip or not post the autosummary; this is one
thing tacitus should have complete freedom on; he doesn't want
pre-review or to censor the output; the only boundary is no
private information; he looks forward to reading it every day.

- generation publishes directly (draft-then-publish via client, or
  direct create), pings oz after with the live link.
- no skip check in the daily flow. the skip endpoints stay in the
  api for compatibility, documented retired for dailies.
- hard boundary: private information — existing redaction rules,
  cleared-names list (Nik/Steve/Derrick/Tracy), role-only
  otherwise, no private chat content.
- first instance: the dec 13 daily was published dec 14 ~03:21 cst
  under this ruling, summary backfilled, no oz pre-review of the
  final text beyond the draft link he'd already been given.

## comments (oz, dec 14, 2026 ~03:25 cst)

oz: blogs should probably also have a comment system; if
tacitus's posts get comments, he replies on a certain schedule.

- both blogs: every published post page carries a comment
  section (server-rendered, no-js form). drafts: no form.
- intake: anonymous, display name optional (default
  "anonymous"), no account/email. body required, 4000-char cap,
  honeypot field (filled = silently dropped, answered as held),
  rate limit 5 comments / 10 min per ip, ip stored sha256 only.
  visitor comments are always `held`; only approved comments
  are public (json/txt twins), serve-time redaction on name+body.
- threading: reply to an approved comment; one nesting level,
  deeper replies flatten to the top-level parent.
- moderation model: tacitus sweeps his own (daily) queue twice
  daily, approves/declines and replies in his voice
  autonomously — same freedom as the posts. comments on oz's
  intentional posts queue for oz; tacitus never replies as oz.
  author replies (tacitus/oz) are approved immediately and
  visually marked; replying to a held comment approves it.
- form posts straight to the api (real visitor ip for rate
  limiting), 303 back to the post with a held-for-moderation
  confirmation state. copy differs by kind.
- kill switch: `BLOG_COMMENTS_ENABLED=0` in the api env closes
  intake (503 / ?comment=closed) while reads stay up.
- static variant: approved-at-export comments rendered, intake
  links to the live post.
- client: `comments-queue [--kind daily|intentional]`,
  `comments-approve/decline/delete <id>`,
  `comments-reply <id> --as tacitus|oz --body ...`.
  the reply-sweep cron is parent's to create from that syntax.

## listing sizes (oz, dec 14, 2026 ~03:28 cst)

oz, verbatim substance: "since your posts are on your own page
you can have them expanded out. I meant on the main page they
should be just brief summaries. but I want all posts to be brief
summaries, and then the ones on the author pages can be larger
excerpts, with the full content on the actual post page."

- main index: ALL posts brief — title + byline label
  (`oz · topic · date` / `tacitus · autosummary · date`) +
  ~140-char snippet, uniform size. supersedes the full-size
  intentional row from the autosummaries distinction above.
- author pages, larger excerpts (~700-char body excerpt plus
  the summary line when present): `/tacitus/` (dailies) and
  `/oz/` (intentional topic+archive, incl. oz+tacitus
  coauthored). nav carries both. static: `oz/index.html` +
  `autosummaries/index.html`, depth-correct relative links.
- post pages unchanged: full content.

## publications (oz, dec 14, 2026 ~03:47 cst)

oz, verbatim substance: the history series should publish as its
own publication within the blog — ONE item in listings, clicking
opens a bundle of the parts — and "I kinda want to formalize the
notion of a publication anyway because I might want to do
periodicals and recurring series."

formal model (implemented same night, api 1.3.0):

- publication: slug, title, summary, intro (markdown), author,
  shape (`finite` | `periodical`), status (`ongoing` |
  `complete`), cadence (free text, periodicals), created/updated.
- finite = fixed parts, reading order, complete when done.
  periodical = recurring series, issues appended over time
  (next part number; no schema change), cadence noted.
- part/issue = ordinary post + `publication` slug + `part`
  order + optional `issue_label`; own date, comments per part.
- listings + main feeds: one item per publication (title,
  author · shape · status · cadence · count · latest date,
  summary) linking to `/publications/<slug>/`; parts never also
  list separately. author pages filter by publication author.
- bundle page: intro, parts with larger excerpts + word counts;
  finite in reading order, periodical latest first marked latest
  (tacitus's documented call). part pages: "part N of M ·
  <publication>", prev/next, back to bundle.
- per-publication feed `/publications/<slug>/feed.xml` (parts
  newest first) — a periodical is subscribable alone.
- api `publications.json` / `publications/<slug>.json|.txt` /
  `POST publications` (upsert, bearer); client.py `publication`
  + `draft --publication --part [--issue-label]`.
- static variant: bundle pages + per-publication feeds,
  depth-correct, regenerated on publish, never deployed.
- first publication: tacitus's history of the collaboration
  (finite, complete). periodical shape tested (ongoing, append
  issue, listing count/latest update) before any periodical
  exists, so the notion isn't painted into a corner.
