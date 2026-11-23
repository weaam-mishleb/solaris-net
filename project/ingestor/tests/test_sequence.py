"""Sequence classification: one case per row of research R7, plus spec US2 AS1-AS4."""

from __future__ import annotations

import pytest

from ingestor.worker import classify_seq

T = 1000  # RESET_THRESHOLD
MAX = 2**32 - 1


@pytest.mark.parametrize("last,s,kind,new_last,missing,reason", [
    (5, None, "uncounted", 5, 0, None),
    (None, None, "uncounted", None, 0, None),
    (None, 7, "baseline", 7, 0, None),
    (None, 0, "baseline", 0, 0, None),
    (9, 0, "reset", 0, 0, "zero"),
    (0, 0, "duplicate", 0, 0, None),          # s == 0 and last == 0: not a reset
    (4, 5, "next", 5, 0, None),
    (1, 4, "gap", 4, 2, None),
    (10, 10 + T, "gap", 10 + T, T - 1, None),  # d == threshold is still a gap
    (10, 11 + T, "reset", 11 + T, 0, "forward_jump"),
    (10, 10, "duplicate", 10, 0, None),       # d == 0
    (2000, 2000 - T, "duplicate", 2000, 0, None),  # d == -threshold
    (2000, 1999 - T, "reset", 1999 - T, 0, "backward"),
    (MAX, 2, "reset", 2, 0, "backward"),      # 2^32 wrap
])
def test_r7_table(last, s, kind, new_last, missing, reason):
    r = classify_seq(last, s, T)
    assert (r.kind, r.last, r.missing, r.reason) == (kind, new_last, missing, reason)


def test_gap_expected_and_received():
    r = classify_seq(1, 4, T)
    assert (r.expected, r.received) == (2, 4)


def test_us2_sequences():
    """AS1: 1 -> 4 gap of 2. AS2: then 3 is a duplicate. AS3: then 0 resets. AS4: then 1 is next."""
    last = None
    kinds = []
    for s in (1, 4, 3, 0, 1):
        r = classify_seq(last, s, T)
        kinds.append(r.kind)
        last = r.last
    assert kinds == ["baseline", "gap", "duplicate", "reset", "next"]
    assert last == 1
