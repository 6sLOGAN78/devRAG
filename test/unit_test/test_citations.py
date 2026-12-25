"""Canonical citation markers and deterministic embedding fallback (plan 05-10)."""
from __future__ import annotations

import math

import pytest

from rag.prompts.citations import canonicalise, insert_citations, strip_markers, valid_indices

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "count", "wanted"),
    [
        ("one ##0$$", 1, "one ##0$$"),
        ("one ## 0 $$", 1, "one ##0$$"),
        ("one ##0 $$", 1, "one ##0$$"),
        ("one ## 0$$", 1, "one ##0$$"),
        ("one [ID:0]", 1, "one ##0$$"),
        ("one [ID: 0]", 1, "one ##0$$"),
        ("one [0]", 1, "one [0]"),  # bare brackets are ordinary prose: a footnote or "step [2]" (audit R1 L-05)
        ("see step [2]", 3, "see step [2]"),
        ("one [id:2]", 3, "one ##2$$"),
        ("one [2]", 2, "one [2]"),
        ("one (3)", 4, "one (3)"),
        ("one ##3$$", 3, "one "),
        ("one ## 3 $$", 3, "one "),
        ("one [ID:3]", 3, "one "),
        ("one ##1$$##1$$", 2, "one ##1$$"),
        ("one ##0$$##2$$", 3, "one ##0$$##2$$"),
        ("事实[ID:1]。", 2, "事实##1$$。"),
        ("`code [ID:0]` prose [ID:0]", 1, "`code [ID:0]` prose ##0$$"),
        ("```\n[ID:0]\n``` prose [ID:0]", 1, "```\n[ID:0]\n``` prose ##0$$"),
        ("````\n[0]\n````", 1, "````\n[0]\n````"),
        ("no citation", 0, "no citation"),
        ("mixed [1] and ##0$$", 1, "mixed [1] and ##0$$"),
        ("##01$$", 2, "##1$$"),
    ],
)
def test_canonicalise_variants(raw, count, wanted):
    assert canonicalise(raw, count) == wanted


def test_valid_indices_are_distinct_in_first_seen_order_and_ignore_code():
    assert valid_indices("##2$$ ##0$$ ##2$$ `##1$$` ##9$$", 3) == [2, 0]


def test_strip_markers_removes_all_and_collapses_double_spaces():
    assert strip_markers("first ##0$$  second ##12$$") == "first second "


def _embed(texts):
    return [[1.0, 0.0, 0.0] if "alpha" in text else [0.0, 1.0, 0.0] for text in texts]


def test_fallback_cites_each_matching_sentence():
    result = insert_citations("alpha fact. beta fact!", {0: [1, 0, 0], 1: [0, 1, 0]}, _embed)
    assert result.inserted and result.text == "alpha fact.##0$$ beta fact!##1$$"


def test_fallback_uses_first_threshold_with_any_match():
    medium = [0.5, math.sqrt(0.75), 0]
    result = insert_citations("alpha fact.", {0: medium}, _embed)
    assert result.inserted and result.text == "alpha fact.##0$$"


def test_fallback_skips_code_and_cites_prose():
    result = insert_citations("```\nalpha code\n```\nalpha fact.", {0: [1, 0, 0]}, _embed)
    assert result.inserted and "alpha code\n```" in result.text and result.text.endswith("alpha fact.##0$$")


def test_fallback_does_not_embed_when_a_valid_marker_exists():
    calls = []
    result = insert_citations("already cited ##0$$", {0: [1, 0, 0]}, lambda texts: calls.append(texts) or _embed(texts))
    assert not result.inserted and result.text == "already cited ##0$$" and calls == []


def test_fallback_no_match_returns_original():
    result = insert_citations("alpha fact.", {0: [0, 0, 1]}, _embed)
    assert not result.inserted and result.text == "alpha fact."


@pytest.mark.parametrize("vectors", [{}, {0: [0, 0, 0]}, {0: []}])
def test_fallback_zero_or_missing_vectors_is_safe(vectors):
    result = insert_citations("alpha fact.", vectors, _embed)
    assert result.text == "alpha fact." and not result.inserted


def test_fallback_caps_two_citations_per_sentence():
    result = insert_citations("alpha fact.", {0: [1, 0, 0], 1: [1, 0, 0], 2: [1, 0, 0]}, _embed)
    assert result.inserted and result.text.count("##") == 2


def test_fallback_empty_answer_does_not_embed():
    result = insert_citations("   ", {0: [1, 0, 0]}, lambda _: pytest.fail("embed should not run"))
    assert not result.inserted and result.text == "   "


_HUGE = "1" * 5000  # beyond Python's 4300-digit int() conversion limit (audit R1 M-01)


@pytest.mark.parametrize(
    ("raw", "count", "wanted"),
    [
        (f"x ##{_HUGE}$$ y", 3, "x  y"),
        (f"x ## {_HUGE} $$ y", 3, "x  y"),
        (f"x [ID:{_HUGE}] y", 3, "x  y"),
        (f"x [{_HUGE}] y", 3, f"x [{_HUGE}] y"),
        (f"x ##{'0' * 5000}1$$", 3, "x ##1$$"),
        ("x ##1234567$$ ##0$$", 3, "x  ##0$$"),
    ],
    ids=["canonical", "spaced", "id-bracket", "bare-bracket-kept", "leading-zeros", "seven-digits"],
)
def test_canonicalise_treats_oversized_markers_as_out_of_range(raw, count, wanted):
    assert canonicalise(raw, count) == wanted


def test_valid_indices_ignores_oversized_markers():
    assert valid_indices(f"a ##{_HUGE}$$ b ##1$$", 3) == [1]


@pytest.mark.parametrize("sentence", [
    "I could not find it.", "I'm sorry, I couldn’t find that.", "I was unable to find the head gardener.",
    "The document does not mention warranties.", "The provided information doesn't contain the answer.",
    "提供的资料中没有找到产假的相关信息。", "抱歉，我找不到答案。", "文档未提及保修。",
])
def test_a_sentence_saying_nothing_was_found_gets_no_source(sentence):
    result = insert_citations(sentence, {0: [1, 0, 0]}, lambda texts: [[1.0, 0.0, 0.0] for _ in texts])
    assert result.text == sentence and result.inserted is False


@pytest.mark.parametrize("sentence", [
    "The plan does not include dental cover.", "Divers could not find the wreck in 1920.", "该计划不包含牙科。", "潜水员没有找到沉船。",
])
def test_a_negative_fact_from_the_source_still_gets_its_source(sentence):
    result = insert_citations(sentence, {0: [1, 0, 0]}, lambda texts: [[1.0, 0.0, 0.0] for _ in texts])
    assert result.text == f"{sentence}##0$$"


def test_only_the_found_part_of_a_mixed_answer_is_cited():
    result = insert_citations("alpha fact. I could not find the rest.", {0: [1, 0, 0]}, lambda texts: [[1.0, 0.0, 0.0] for _ in texts])
    assert result.text == "alpha fact.##0$$ I could not find the rest."
