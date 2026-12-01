"""Heading extraction from HTML documents with position tracking.

Extracts headings (h1-h6) from HTML while simultaneously producing
clean text output, tracking heading positions in the stripped text
for hierarchical context injection into chunks.
"""

import os
from dataclasses import dataclass
from typing import List, Dict

from .html_stripper import render_markdown, render_plain


@dataclass
class Heading:
    """A heading extracted from an HTML document."""
    level: int          # 1-6 (h1=1, h6=6)
    text: str           # Heading text content
    char_offset: int    # Index of the heading's first character in the text


@dataclass
class ExtractedDocument:
    """Result of extraction: clean text + headings."""
    text: str
    headings: List[Heading]
    source_path: str = ""


def extract_with_headings(html: str, source_path: str = "", markdown: bool = False) -> ExtractedDocument:
    """Extract clean text and headings from an HTML document.

    Args:
        html: Raw HTML (may be pre-filtered by content_extractor).
        source_path: Relative path of the source file.
        markdown: Text as ``strip_html(html, markdown=True)``, with a link to
            ``source_path`` as a same-page link; each heading's offset is then
            the exact start of its ``#`` line. Otherwise the text is ``strip_html(html)``
            and the offset is the start of the heading's text.

    Returns:
        ExtractedDocument with text, headings, and source_path.
    """
    if markdown:
        text, found = render_markdown(html, os.path.basename(source_path))
        return ExtractedDocument(text=text, headings=[Heading(*h) for h in found],
                                 source_path=source_path)
    text, found = render_plain(html)
    return ExtractedDocument(text=text, headings=[Heading(*h) for h in found],
                             source_path=source_path)


def get_active_headings(headings: List[Heading], char_offset: int) -> List[Heading]:
    """Return the heading hierarchy active at a given text position.

    "Active" means the most recent heading of each level that appears
    before the offset, respecting hierarchy (a new h2 invalidates
    any existing h3, h4, etc.).

    Args:
        headings: List of headings sorted by char_offset.
        char_offset: Position in text for which we want context.

    Returns:
        List of active headings, ordered by level (h1 first).
    """
    active: Dict[int, Heading] = {}

    for h in headings:
        if h.char_offset > char_offset:
            break
        active[h.level] = h
        for level in list(active.keys()):
            if level > h.level:
                del active[level]

    return [active[level] for level in sorted(active.keys())]


def format_context_header(
    active_headings: List[Heading],
    source_path: str = "",
    chunk_index: int = 0,
    total_chunks: int = 0,
    word_count: int = 0,
    url: str = "",
    readiness: dict = None,
    title: str = "",
    metadata: dict = None,
) -> str:
    """Format a dograpper-context-v1 header for injection into chunks.

    ``title`` is written only by the page layout (ADR-0010), as the first field.
    ``metadata`` holds the flat page fields a generator adapter read
    (``version``, ``version_status`` for MediaWiki, #88); they follow ``url``.

    Returns formatted header string ending with \\n\\n, or empty string
    if no context is available.
    """
    import json

    payload = {}

    if title:
        payload["title"] = title
    if source_path:
        payload["source"] = source_path
    if url:
        payload["url"] = url
    if metadata:
        payload.update(metadata)
    if total_chunks > 1:
        payload["chunk_index"] = chunk_index
        payload["total_chunks"] = total_chunks
    if word_count > 0:
        payload["word_count"] = word_count
    if active_headings:
        payload["context_breadcrumb"] = [h.text for h in active_headings]
    if readiness:
        payload["llm_readiness"] = readiness

    payload["schema_version"] = "v1"

    if not payload or payload == {"schema_version": "v1"}:
        return ""

    # json.dumps leaves ">" alone, so a value holding "-->" would close the comment;
    # ">" only ever occurs inside JSON strings here, where > decodes back to it.
    json_str = json.dumps(payload, indent=2, ensure_ascii=False).replace(">", "\\u003e")
    return f"<!-- dograpper-context-v1\n{json_str}\n-->\n\n"
