"""Sicheres Markdown-Rendering mit Wikilink-Aufloesung und HTML-Bereinigung (FA-37, NFA-05)."""

from __future__ import annotations

import re

import nh3
from markdown_it import MarkdownIt
from markupsafe import Markup

_MD = MarkdownIt("commonmark", {"html": True, "breaks": True}).enable(["table", "strikethrough"])

WIKILINK_MUSTER = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")

ERLAUBTE_TAGS = {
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

ERLAUBTE_ATTRIBUTE = {
    "a": {"href", "title"},
    "code": {"class"},
    "th": {"align"},
    "td": {"align"},
    "span": {"class"},
}


def _ersetze_wikilinks(text: str) -> str:
    """Wandelt Obsidian-Wikilinks [[Ziel|Anzeige]] bzw. [[Ziel]] in Klartext um (FA-37)."""
    return WIKILINK_MUSTER.sub(lambda m: m.group(2) or m.group(1), text)


def render_markdown(text: str | None) -> Markup:
    """Rendert Markdown sicher zu bereinigtem HTML (AK-36, NFA-05)."""
    if not text:
        return Markup("")
    mit_wikilinks = _ersetze_wikilinks(text)
    roh_html = _MD.render(mit_wikilinks)
    sauber = nh3.clean(
        roh_html,
        tags=ERLAUBTE_TAGS,
        attributes=ERLAUBTE_ATTRIBUTE,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
    )
    return Markup(sauber)


def render_markdown_inline(text: str | None) -> Markup:
    """Rendert Inline-Markdown (Fett, Kursiv, Code, Wikilinks) sicher ohne <p>-Wrapper."""
    if not text:
        return Markup("")
    mit_wikilinks = _ersetze_wikilinks(text)
    roh_html = _MD.renderInline(mit_wikilinks)
    sauber = nh3.clean(
        roh_html,
        tags=ERLAUBTE_TAGS,
        attributes=ERLAUBTE_ATTRIBUTE,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
    )
    return Markup(sauber)
