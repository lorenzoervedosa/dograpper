"""What the engine reads of a saved file apart from its URL: whether its type is hypertext
HTTrack parses (htslib.h is_hypertext_mime) and its size on disk (htslib.c fsize).

A leaf: the update rules (mirror_run, crawl) and the change report (changes) all import
it, so none of them imports another for these.
"""

import os

from .links import JS_MIMES
from .naming import mime_type

HYPERTEXT = frozenset(("text/html", "application/xhtml+xml", "text/css", "image/svg+xml",
                       "image/svg-xml", "application/x-authorware-map", *JS_MIMES))


def hypertext(content_type: str | None) -> bool:
    """htslib.h is_hypertext_mime: a page, script, stylesheet or SVG, or no type at all
    (HTTrack reads it as HTML). shortcut: no guess from the extension for an
    application/octet-stream type (may_unknown); upgrade if a site serves documents so."""
    mime = mime_type(content_type)
    return not mime or mime in HYPERTEXT


def fsize(path: str) -> int:
    """htslib.c fsize: the file's size, -1 when it cannot be read."""
    try:
        return os.path.getsize(path)
    except OSError:
        return -1
