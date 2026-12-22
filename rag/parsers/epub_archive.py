"""Safe EPUB member addressing and bounded UTF-8 XML; never extract or fetch."""

from __future__ import annotations

import io
import posixpath
import stat
from urllib.parse import unquote, urlsplit

from lxml import etree

from rag.parsers.errors import ArchiveLimitsExceeded, FileDamaged
from rag.parsers.limits import _scan_member

MAX_DEPTH = 64
MAX_NODES = 100000
# Per XML member, enforced by a bounded read before parsing (audit R2 CR-02). libxml2 allocates a start tag's attributes before the
# start event, so this cap is what bounds one element: measured at about 23 MiB of parser memory per MiB of attribute markup, so 4 MiB
# keeps the worst single element near 100 MiB. Real chapters, packages and navigation files are far smaller, and a member this size of
# ordinary markup already approaches MAX_NODES.
MAX_XML_BYTES = 4 * 2**20


def member_path(name: str) -> str:
    decoded = unquote(name)
    if not decoded or decoded.startswith("/") or "\\" in decoded or "\x00" in decoded or len(decoded) > 4096:
        raise FileDamaged()
    if any(part in {"", ".", ".."} for part in decoded.rstrip("/").split("/")):
        raise FileDamaged()
    return decoded.rstrip("/")


def resolve(base: str, href: str) -> str:
    uri = urlsplit(href)
    if uri.scheme or uri.netloc or uri.query:
        raise FileDamaged()
    path = unquote(uri.path)
    if "\\" in path or "\x00" in path or path.startswith("/"):
        raise FileDamaged()
    target = posixpath.normpath(posixpath.join(posixpath.dirname(base), path)) if path else base
    return member_path(target)


def read_member(zf, member, limit: int = MAX_XML_BYTES) -> bytes:
    """Read at most ``limit`` bytes of a member; the declared size is not trusted. Used by the archive guard and the parser alike."""
    with zf.open(member) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ArchiveLimitsExceeded()
    return data


def xml(data: bytes):
    """Parse one bounded member. Elements and their attributes are counted on every start event, so the tree never grows past the
    caps; the byte cap bounds the one element whose attributes are allocated before its event."""
    if len(data) > MAX_XML_BYTES:
        raise ArchiveLimitsExceeded()
    _scan_member(io.BytesIO(data))
    try:
        events = etree.iterparse(io.BytesIO(data), events=("start", "end", "comment", "pi"), resolve_entities=False, load_dtd=False,
                                 no_network=True, recover=False, huge_tree=False, remove_comments=False)
        depth = nodes = 0
        for event, element in events:
            if event == "end":
                depth -= 1
                continue
            nodes += 1
            if event == "start":
                depth += 1
                nodes += len(element.attrib)
            if depth > MAX_DEPTH or nodes > MAX_NODES:
                raise ArchiveLimitsExceeded()
        return events.root
    except (etree.XMLSyntaxError, ValueError):
        raise FileDamaged() from None


def check_archive(zf) -> dict[str, str]:
    infos = zf.infolist()
    if len(infos) > 2000 or sum(info.file_size for info in infos) > 200 * 2**20:
        raise ArchiveLimitsExceeded()
    members = {}
    for info in infos:
        name = member_path(info.filename)
        if name in members or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1:
            raise FileDamaged()
        if info.file_size > 100 * 2**20 or (info.file_size and (not info.compress_size or info.file_size / info.compress_size > 200)):
            raise ArchiveLimitsExceeded()
        members[name] = info.filename
    # Scan every member, including unused markup, under the expansion bounds above.
    for info in infos:
        if info.is_dir():
            continue
        with zf.open(info) as handle:
            _scan_member(handle)
        if info.filename.lower().endswith((".xml", ".opf", ".ncx", ".xhtml")):
            if info.file_size > MAX_XML_BYTES:
                raise ArchiveLimitsExceeded()
            xml(read_member(zf, info))
    return members
