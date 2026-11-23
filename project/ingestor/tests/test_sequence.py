"""Sequence classification: one case per row of research R7 (revised: D3, answer A4).

seq_num = epoch * 65536 + seq. The firmware raises epoch at a reboot and when seq passes
65535, so the value rises by 1 per message, also across that wrap; only a reboot jumps.
"""

from __future__ import annotations

import pytest

from ingestor.worker import classify_seq

T = 1000  # RESET_THRESHOLD


def n(epoch: int, seq: int) -> int:
    """epoch:seq -> seq_num."""
    return epoch * 65536 + seq


@pytest.mark.parametrize("last,s,kind,new_last,missing,reason", [
    # uncounted / baseline
    (n(5, 3), None, "uncounted", n(5, 3), 0, None),
    (None, None, "uncounted", None, 0, None),
    (None, n(5, 40), "baseline", n(5, 40), 0, None),          # nothing before it is counted
    # next, including the per-boot wrap (A4: no special case, no "wrap" reason)
    (n(5, 9), n(5, 10), "next", n(5, 10), 0, None),
    (n(5, 65535), n(6, 0), "next", n(6, 0), 0, None),
    # reboot: newer epoch, d != 1, never counted as missing
    (n(3, 65000), n(4, 0), "reset", n(4, 0), 0, "reboot"),    # not a gap of 535
    (n(3, 57), n(6, 4), "reset", n(6, 4), 0, "reboot"),       # several reboots while unheard
    (n(5, 65530), n(6, 3), "reset", n(6, 3), 0, "reboot"),    # accepted limitation: loss across a wrap
    # older epoch
    (n(6, 0), n(5, 9), "reset", n(5, 9), 0, "backward"),
    # same epoch: the Phase B rules
    (n(0, 9), n(0, 0), "reset", 0, 0, "zero"),
    (n(5, 10), n(5, 14), "gap", n(5, 14), 3, None),
    (n(5, 10), n(5, 10 + T), "gap", n(5, 10 + T), T - 1, None),           # d == threshold
    (n(5, 10), n(5, 11 + T), "reset", n(5, 11 + T), 0, "forward_jump"),   # d == threshold + 1
    (n(5, 10), n(5, 10), "duplicate", n(5, 10), 0, None),                 # d == 0
    (n(5, 2000), n(5, 2000 - T), "duplicate", n(5, 2000), 0, None),       # d == -threshold
    (n(5, 2000), n(5, 1999 - T), "reset", n(5, 1999 - T), 0, "backward"),
])
def test_r7_table(last, s, kind, new_last, missing, reason):
    r = classify_seq(last, s, T)
    assert (r.kind, r.last, r.missing, r.reason) == (kind, new_last, missing, reason)


def test_gap_expected_and_received():
    r = classify_seq(n(5, 10), n(5, 14), T)
    assert (r.expected, r.received) == (n(5, 11), n(5, 14))


def test_reboot_carries_both_epochs():
    r = classify_seq(n(3, 65000), n(4, 0), T)
    assert (r.previous_epoch, r.new_epoch) == (3, 4)
    assert classify_seq(n(6, 0), n(5, 9), T).previous_epoch is None  # only for reboots


def test_us2_sequences():
    """Spec US2 AS1-AS6 for one node, then the wrap for a second node."""
    last, kinds = None, []
    for s in (n(3, 1), n(3, 4), n(3, 3), n(3, 5), n(4, 0), n(3, 58)):
        r = classify_seq(last, s, T)
        kinds.append(r.reason or r.kind)
        last = r.last
    assert kinds == ["baseline", "gap", "duplicate", "next", "reboot", "backward"]

    last, kinds = None, []
    for s in (n(5, 65534), n(5, 65535), n(6, 0), n(6, 1)):
        r = classify_seq(last, s, T)
        kinds.append(r.kind)
        last = r.last
    assert kinds == ["baseline", "next", "next", "next"]
