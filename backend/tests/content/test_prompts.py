import re

import pytest

from studyrun.config import ITEM_MIX
from studyrun.content.prompts import MAX_ITEMS, MIN_ITEMS, generation_request

COUNTS = re.compile(
    r"etwa (\d+) Fragen: etwa (\d+) mc, (\d+) true_false, (\d+) cloze und (\d+) free"
)


def counts(pages: int) -> tuple[int, dict[str, int]]:
    match = COUNTS.search(generation_request("Kapitel", 1, pages))
    assert match is not None
    total, mc, true_false, cloze, free = map(int, match.groups())
    return total, {"mc": mc, "true_false": true_false, "cloze": cloze, "free": free}


def test_mix_weights_sum_to_one():
    assert sum(ITEM_MIX.values()) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("pages", "expected"),
    [
        (1, {"mc": 4, "true_false": 1, "cloze": 1, "free": 2}),
        (5, {"mc": 5, "true_false": 2, "cloze": 2, "free": 1}),
        (10, {"mc": 10, "true_false": 3, "cloze": 3, "free": 4}),
        (20, {"mc": 20, "true_false": 6, "cloze": 6, "free": 8}),
    ],
)
def test_generation_request_splits_the_total_by_kind(pages, expected):
    total, by_kind = counts(pages)
    assert by_kind == expected
    assert sum(by_kind.values()) == total


@pytest.mark.parametrize("pages", range(1, 21))
def test_every_kind_follows_its_weight(pages):
    total, by_kind = counts(pages)
    assert MIN_ITEMS <= total <= MAX_ITEMS
    for kind, weight in ITEM_MIX.items():
        assert abs(by_kind[kind] - total * weight) <= 1, (kind, total)
