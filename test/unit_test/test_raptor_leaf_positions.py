"""Positions on summary leaves are capped, so the chat final frame stays under the browser's 32 MiB (audit R4 WR-01)."""
import json

import pytest

from api.db.services import raptor_visibility as visibility

pytestmark = pytest.mark.unit


def _leaf(boxes: int) -> dict:
    return {"id": "a", "position_int": [[page, 10, 20, 300, 40] for page in range(1, boxes + 1)],
            "page_dims_flt": [[page, 612.0, 792.0] for page in range(1, boxes + 1)]}


def test_one_leaf_keeps_its_first_boxes_and_only_their_pages():
    fields = visibility.leaf_location(_leaf(500), leaves=1)
    assert len(fields["positions"]) == visibility.MAX_BOXES_PER_LEAF
    assert set(fields["page_sizes"]) == {str(box["page"]) for box in fields["positions"]}


def test_an_ordinary_leaf_is_unchanged():
    assert visibility.leaf_location(_leaf(3), leaves=200) == visibility.chunk_view_fields(_leaf(3))


def test_the_largest_answer_keeps_every_leaf_and_stays_inside_the_budget():
    leaves = 30 * visibility.MAX_LEAVES_PER_SUMMARY
    fields = visibility.leaf_location(_leaf(500), leaves=leaves)
    assert fields["positions"]
    assert len(json.dumps(fields).encode()) * leaves < 8 * 1024 * 1024
