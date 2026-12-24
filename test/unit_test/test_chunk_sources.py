"""Audit R2 WR-02 and WR-03: a chunk points only at the source it came from, not at its whole section or document."""

import pytest

from rag.chunking.factory import get_chunker, get_chunker_config
from rag.parsers.types import PageBox, ParsedBlock

pytestmark = pytest.mark.unit

SIZE = (600.0, 800.0)


def _box(page):
    return PageBox(page, 10, 20, 300, 40)


def _prose(page, word, count=40):
    return ParsedBlock(f"{word} " * count, boxes=(_box(page),), page_sizes={page: SIZE}, line_range=(page * 10, page * 10))


def _run(method, blocks, tokens=60):
    return list(get_chunker(method)(blocks, get_chunker_config(method, {"chunk_token_num": tokens})))


def _section(method):
    heading = ParsedBlock("Chapter 1", "heading", heading_level=1, boxes=(_box(1),), page_sizes={1: SIZE}, line_range=(1, 1))
    figure = ParsedBlock("", boxes=(_box(4),), page_sizes={4: SIZE}, image_ids=("f" * 32,))
    return [heading, _prose(2, "alpha"), _prose(3, "bravo"), figure, _prose(5, "charlie")]


@pytest.mark.parametrize("method", ["manual", "book", "paper", "laws"])
def test_split_pieces_point_only_at_the_blocks_they_contain(method):
    chunks = _run(method, _section(method))
    assert len(chunks) >= 3
    pages = {"alpha": 2, "bravo": 3, "charlie": 5}
    for chunk in chunks:
        body = {page for word, page in pages.items() if word in chunk.text}
        found = {box.page for box in chunk.positions}
        assert body <= found
        assert not (found & set(pages.values())) - body, "a page whose text is not in this piece"
        assert set(chunk.page_sizes) == found
    # The heading's own box belongs to the first piece only, and nothing that was stored is lost.
    assert [_box(1) in chunk.positions for chunk in chunks] == [True] + [False] * (len(chunks) - 1)
    assert [chunk.image_ids for chunk in chunks if chunk.image_ids] == [("f" * 32,)]
    assert {box.page for chunk in chunks for box in chunk.positions} == {1, 2, 3, 4, 5}


def test_manual_pieces_do_not_highlight_the_parent_heading():
    parent = ParsedBlock("Part", "heading", heading_level=1, boxes=(_box(1),), page_sizes={1: SIZE}, image_ids=("a" * 32,))
    child = ParsedBlock("Child", "heading", heading_level=2, boxes=(_box(2),), page_sizes={2: SIZE})
    (chunk,) = _run("manual", [parent, child, _prose(3, "alpha", 3)])
    assert chunk.text.startswith("Part\nChild\n")
    assert {box.page for box in chunk.positions} == {2, 3}
    assert chunk.image_ids == ("a" * 32,), "an asset on a parent heading stays referenced"


@pytest.mark.parametrize("method", ["manual", "book", "paper"])
def test_a_long_multiline_block_reports_the_lines_of_each_piece(method):
    text = "".join(f"line {n} " + "word " * 10 + "\n" for n in range(1, 21))
    chunks = _run(method, [ParsedBlock(text, line_range=(101, 120))], 50)
    assert len(chunks) > 2
    for chunk in chunks:
        numbers = [int(part.split()[0]) for part in chunk.text.split("line ")[1:] if part.split()]
        ((first, last),) = chunk.source_lines
        assert first <= 100 + min(numbers) <= 100 + max(numbers) <= last
        assert last - first < 19


def test_qa_pairs_point_at_their_own_lines_and_boxes():
    blocks = [
        ParsedBlock("Q: One?\nA: First.\n", line_range=(1, 2), boxes=(_box(1),), page_sizes={1: SIZE}),
        ParsedBlock("Q: Two?\nA: Second.\nQ: Three?\nA: Third.\n", line_range=(4, 7), boxes=(_box(2),), page_sizes={2: SIZE}),
        ParsedBlock("and more.\n", line_range=(9, 9), boxes=(_box(3),), page_sizes={3: SIZE}),
        ParsedBlock("", boxes=(_box(4),), page_sizes={4: SIZE}, image_ids=("b" * 32,)),
    ]
    one, two, three = _run("qa", blocks)
    assert (one.source_lines, two.source_lines, three.source_lines) == (((1, 2),), ((4, 5),), ((6, 7), (9, 9)))
    assert [{box.page for box in chunk.positions} for chunk in (one, two, three)] == [{1}, {2}, {2, 3, 4}]
    assert (one.image_ids, two.image_ids, three.image_ids) == ((), (), ("b" * 32,))


def test_a_block_whose_lines_do_not_match_its_range_keeps_the_whole_range():
    (first, *_rest) = _run("book", [ParsedBlock("word " * 300, line_range=(3, 9))], 50)
    assert first.source_lines == ((3, 9),)
