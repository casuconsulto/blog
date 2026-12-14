"""Public-output redaction for the CADS/PEMS api.

oz's rule (Nov 23, 2026, updated Dec 11): his numbers and his own
words are public — radical transparency about himself — but other
people's names stay out of public reads. impressions are kept, names
become roles. cleared to be named (Dec 11): Nik, Steve, Derrick,
Tracy. everyone else is role-only.

the database stores entries verbatim (private raw); redaction happens
on the way out, in exactly one place — this module — so a public read
can never accidentally serve the raw text. if a new name shows up in
an entry, it gets a line here before the entry is posted, not after
someone screenshots it.
"""

import re

#: names oz has cleared for public naming. they pass through untouched.
CLEARED = ("Nik", "Steve", "Derrick", "Tracy")

#: (pattern, role replacement) for everyone else. order matters only
#: where one pattern could eat another's text; keep specific first.
REDACTIONS = [
    (r"\bSabrina\b", "my child"),
    (r"\bSab\b", "my child"),
    (r"\bTaylor\b", "my case manager"),
    (r"\bTrevi\b", "a fellow musician"),
    (r"\bRitchie\b", "another musician"),
    (r"\bDJ\b", "my roommate"),
]

_COMPILED = [(re.compile(p, re.IGNORECASE), r) for p, r in REDACTIONS]


def redact_text(text):
    """Return ``text`` with non-cleared names replaced by roles.

    Non-strings pass through unchanged so callers can redact whole
    structures without type-checking every leaf.
    """
    if not isinstance(text, str):
        return text
    out = text
    for pattern, replacement in _COMPILED:
        out = pattern.sub(replacement, out)
    return out


def redact_obj(obj):
    """Deep-redact every string in a dict/list/str structure."""
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    return redact_text(obj)
