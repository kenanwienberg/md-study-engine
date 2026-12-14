"""Safe Markdown rendering with Obsidian wikilink resolution and HTML sanitization."""

from __future__ import annotations

import re

import nh3
from markdown_it import MarkdownIt
from markupsafe import Markup

_MD = MarkdownIt("commonmark", {"html": True, "breaks": True}).enable(["table", "strikethrough"])

WIKILINK_PATTERN = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")

ALLOWED_TAGS = {
    "p",
    "br",
    "strong",
    "b",
    "em",
    "i",
    "del",
    "s",
    "code",
    "pre",
    "ul",
    "ol",
    "li",
    "blockquote",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "a",
    "span",
}

ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "code": {"class"},
    "th": {"align"},
    "td": {"align"},
    "span": {"class"},
}


def _replace_wikilinks(text: str) -> str:
    """Convert Obsidian wikilinks [[Target|Display]] or [[Target]] to plain display text."""
    return WIKILINK_PATTERN.sub(lambda m: m.group(2) or m.group(1), text)


def render_markdown(text: str | None) -> Markup:
    """Render Markdown safely to sanitized HTML."""
    if not text:
        return Markup("")
    with_wikilinks = _replace_wikilinks(text)
    raw_html = _MD.render(with_wikilinks)
    clean = nh3.clean(
        raw_html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
    )
    return Markup(clean)


def render_markdown_inline(text: str | None) -> Markup:
    """Render inline Markdown (bold, italic, code, wikilinks) safely without <p> wrappers."""
    if not text:
        return Markup("")
    with_wikilinks = _replace_wikilinks(text)
    raw_html = _MD.renderInline(with_wikilinks)
    clean = nh3.clean(
        raw_html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
    )
    return Markup(clean)
