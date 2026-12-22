"""HTML parser (PARSE-12): text only, scripts, styles, templates and comments removed."""

from __future__ import annotations

from collections.abc import Iterator

from bs4 import BeautifulSoup, CData, Comment, NavigableString, Tag

from rag.parsers.errors import FileDamaged, FileTooLarge, NoReadableText
from rag.parsers.txt import _decode
from rag.parsers.types import ParsedBlock, ParseLimits, ParseReport, SourceFile

_DROP = ("script", "style", "noscript", "template", "head")
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
# Every block-level container. Its direct text runs become one block; child containers are walked in document order, so nested
# content is neither duplicated nor dropped (audit R2 CR-04). Any other element is inline and contributes to the enclosing run.
_CONTAINERS = frozenset({
    "html", "body", "main", "article", "section", "div", "header", "footer", "nav", "aside", "address", "form", "fieldset",
    "p", "li", "ul", "ol", "dl", "dd", "dt", "blockquote", "figure", "figcaption", "details", "summary", "table", "thead",
    "tbody", "tfoot", "caption", "td", "th", "center", "hr", "menu",
})
_TEXT_TYPES = (NavigableString, CData)


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def _walk(root: Tag) -> list[ParsedBlock]:
    """Iterative document-order walk; the parser's own depth limit bounds the frame stack."""
    blocks: list[ParsedBlock] = []

    def flush(run: list[str]) -> None:
        text = " ".join(" ".join(run).split())
        if text:
            blocks.append(ParsedBlock(text, "text"))
        run.clear()

    # frame: (children iterator, text run, owns the run)
    frames: list[tuple[object, list[str], bool]] = [(iter(root.children), [], True)]
    while frames:
        children, run, owner = frames[-1]
        child = next(children, None)  # type: ignore[call-overload]
        if child is None:
            frames.pop()
            if owner:
                flush(run)
            continue
        if not isinstance(child, Tag):
            if type(child) in _TEXT_TYPES and (piece := str(child).strip()):
                run.append(piece)
            continue
        if child.name == "tr":
            flush(run)
            text = "\t".join(t for t in (_text(c) for c in child.find_all(["td", "th"])) if t)
            if text:
                blocks.append(ParsedBlock(text, "text"))
        elif child.name in _HEADINGS or child.name == "pre":
            flush(run)
            text = _text(child)
            if text:
                level = int(child.name[1]) if child.name in _HEADINGS else 0
                blocks.append(ParsedBlock(text, "heading" if level else "text", heading_level=level))
        elif child.name in _CONTAINERS:
            flush(run)
            frames.append((iter(child.children), [], True))
        else:
            frames.append((iter(child.children), run, False))  # inline: shares the enclosing run
    return blocks


def parse(
    source: SourceFile,
    report: ParseReport,
    *,
    page_range: tuple[int, int] | None = None,
    limits: ParseLimits | None = None,
) -> Iterator[ParsedBlock]:
    del page_range
    limits = limits or ParseLimits()
    try:
        with source.path.open("rb") as handle:
            data = handle.read(limits.max_text_bytes + 1)
    except OSError:
        raise FileDamaged() from None
    if len(data) > limits.max_text_bytes:
        raise FileTooLarge()
    return iter(parse_markup(data))


def parse_markup(data: bytes) -> list[ParsedBlock]:
    """Inert bounded-by-caller markup extraction, shared with EPUB members."""
    markup = _decode(data)
    soup = BeautifulSoup(markup, "lxml")
    for node in soup.find_all(string=lambda s: isinstance(s, Comment)):
        node.extract()
    for tag in soup.find_all(_DROP):
        tag.decompose()
    blocks = _walk(soup)
    if not blocks:
        raise NoReadableText()
    return blocks
