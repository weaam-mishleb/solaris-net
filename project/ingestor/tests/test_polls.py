"""Polls and poll answers (contract v0.2 DRAFT, PR #53; SCRUM-57).

Repository behaviour runs on both back ends (``repo``); the PostgreSQL run shares one database, so
every test uses its own Gateway id, node ids and poll_id range. The run of Yair's ``poll_demo()``
needs his polling code (PR #54): it skips unless SOLARIS_GATEWAY_POLLING_DIR names the gateway/
folder of a checkout of feature/gateway-polling, or the code is on main.
"""

from __future__ import annotations

import csv
import io
import json
import os
import random
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ingestor import report
from ingestor.analytics.polls import poll_summary
from ingestor.storage.base import (
    AuditEvent,
    IngestResult,
    Poll,
    PollKey,
    PollResponse,
    PollResponseKey,
    StorageError,
)
from ingestor.tests.conftest import PROJECT_DIR, at
from ingestor.worker import Handler


@pytest.fixture
def ids(device_id):
    """A Gateway, two nodes and a poll_id base no other test uses."""
    return {"gw": f"gw-{device_id}", "a": f"{device_id}a", "b": f"{device_id}b",
            "pid": random.randrange(10_000, 4_000_000_000)}


def poll(gw, pid, sec=0.0, interval=20.0, **kw) -> Poll:
    return Poll(gateway_id=gw, poll_id=pid, sent_ts=at(sec), interval_s=interval, received_at=at(sec + 0.1), **kw)


def answer(dev, pid, sec, delay_s=2.0, **kw) -> PollResponse:
    kw.setdefault("rssi", -98)
    kw.setdefault("snr", 4.25)
    return PollResponse(device_id=dev, poll_id=pid, timestamp=at(sec + delay_s), received_at=at(sec + delay_s + 0.1),
                        gw_received_at=at(sec + delay_s), response_delay_ms=int(delay_s * 1000), **kw)


# =================================================================================================
# Repository (both back ends)
# =================================================================================================

def test_poll_and_answer_round_trip(repo, ids):
    repo.save(IngestResult(poll=poll(ids["gw"], ids["pid"], extra_data={"fw": "1.2"})))
    (p,) = repo.polls(gateway_id=ids["gw"])
    assert (p.poll_id, p.sent_ts, p.interval_s, p.extra_data, p.id is not None) == (ids["pid"], at(0), 20.0, {"fw": "1.2"}, True)
    a = answer(ids["a"], ids["pid"], 0, node_rssi=-96, node_snr=5.5, percentage=99, name="Node A", poll_ref=p.id)
    repo.save(IngestResult(poll_response=a))
    (got,) = repo.poll_responses(device_id=ids["a"])
    assert replace(got, id=None) == a and got.id is not None
    assert got.gw_received_at.tzinfo is not None


def test_a_replayed_poll_or_answer_is_stored_once(repo, ids):
    p = poll(ids["gw"], ids["pid"])
    repo.save(IngestResult(poll=p))
    assert repo.is_poll_replay(PollKey(ids["gw"], ids["pid"], at(0)))
    repo.save(IngestResult(poll=replace(p, received_at=at(50))))     # retained, re-delivered after a restart
    assert len(repo.polls(gateway_id=ids["gw"])) == 1
    a = answer(ids["a"], ids["pid"], 0)
    repo.save(IngestResult(poll_response=a))
    repo.save(IngestResult(poll_response=replace(a, received_at=at(60))))
    assert repo.is_poll_response_replay(PollResponseKey(ids["a"], ids["pid"], at(2)))
    assert len(repo.poll_responses(device_id=ids["a"])) == 1


def test_match_is_the_latest_poll_whose_window_holds_the_answer(repo, ids):
    gw, pid = ids["gw"], ids["pid"]
    for n in range(4):                                       # polls pid..pid+3, every 20 s
        repo.save(IngestResult(poll=poll(gw, pid + n, 20 * n)))
    assert repo.match_poll(pid + 1, at(20 + 15)).sent_ts == at(20)
    assert repo.match_poll(pid + 1, at(20 + 39.9)).sent_ts == at(20)   # up to 2 x interval_s
    assert repo.match_poll(pid + 1, at(20 + 40)) is None
    assert repo.match_poll(pid + 1, at(19.9)) is None                  # before the poll was sent
    assert repo.match_poll(pid + 9, at(25)) is None                    # no such poll


def test_after_a_gateway_restart_an_answer_matches_the_new_run(repo, ids):
    gw, pid = ids["gw"], ids["pid"]
    for n in range(3):                                       # first run
        repo.save(IngestResult(poll=poll(gw, pid + n, 20 * n)))
    repo.save(IngestResult(poll=poll(gw, pid, 200)))         # restart: poll_id back to the start
    new = repo.match_poll(pid, at(202))
    assert new.sent_ts == at(200)
    assert repo.match_poll(pid + 2, at(202)) is None         # the old run's poll is long closed


def test_storage_refuses_bad_poll_rows(repo, ids):
    with pytest.raises(StorageError):
        repo.save(IngestResult(poll=poll(ids["gw"], ids["pid"], interval=0)))
    with pytest.raises(StorageError):
        repo.save(IngestResult(poll_response=answer(ids["a"], ids["pid"], 0, node_rssi=5)))
    with pytest.raises(StorageError):                         # poll_ref must name a stored poll
        repo.save(IngestResult(poll_response=answer(ids["a"], ids["pid"], 0, poll_ref=2**40)))
    assert repo.polls(gateway_id=ids["gw"]) == [] and repo.poll_responses(device_id=ids["a"]) == []


# =================================================================================================
# Pipeline (memory)
# =================================================================================================

def ts(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def send_poll(handler, gw, pid, sec, interval=20):
    p = {"device_id": gw, "type": "poll", "timestamp": ts(at(sec)), "poll_id": pid, "sent_ts": ts(at(sec)),
         "interval_s": interval}
    return handler.process(f"solaris/gateway/{gw}/poll", json.dumps(p).encode(), at(sec + 0.1))


def send_answer(handler, dev, pid, sec, delay_s=2.0, **extra):
    p = {"device_id": dev, "type": "poll_response", "timestamp": ts(at(sec + delay_s)), "poll_id": pid,
         "gw_received_at": ts(at(sec + delay_s)), "response_delay_ms": int(delay_s * 1000), "rssi": -98,
         "snr": 4.25, **extra}
    return handler.process(f"solaris/nodes/{dev}/poll_response", json.dumps(p).encode(), at(sec + delay_s + 0.1))


@pytest.fixture
def handler(memory_repo):
    return Handler(memory_repo)


def test_answers_are_matched_and_extras_kept(handler, memory_repo, ids):
    send_poll(handler, ids["gw"], 7, 0)
    r = send_answer(handler, ids["a"], 7, 0, 10.187, name="Node 2", percentage=87, fw="x")
    (p,) = memory_repo.polls()
    assert r.poll_response.poll_ref == p.id
    (stored,) = memory_repo.poll_responses()
    assert (stored.name, stored.percentage, stored.response_delay_ms, stored.extra_data) == ("Node 2", 87.0, 10187, {"fw": "x"})
    assert memory_repo.audit_entries() == []
    for d in (ids["gw"], ids["a"]):                           # neither the Gateway nor the node is onboarded
        assert memory_repo.get_node_state(d) is None and memory_repo.records(device_id=d) == []


def test_an_unmatched_answer_is_kept_with_an_info_audit_once(handler, memory_repo, ids):
    r = send_answer(handler, ids["a"], 3, 0)                  # no poll 3 stored (e.g. the ingestor started late)
    assert r.poll_response.poll_ref is None
    assert len(memory_repo.poll_responses()) == 1
    (audit,) = memory_repo.audit_entries(event_type=AuditEvent.POLL_UNMATCHED)
    assert (audit.device_id, audit.severity.value, audit.details["poll_id"]) == (ids["a"], "info", 3)
    assert send_answer(handler, ids["a"], 3, 0) is None       # the retained answer again: nothing new
    assert len(memory_repo.audit_entries()) == 1


def test_retained_poll_and_answer_after_a_restart_add_nothing(handler, memory_repo, ids):
    send_poll(handler, ids["gw"], 1, 0)
    send_answer(handler, ids["a"], 1, 0)
    restarted = Handler(memory_repo)
    assert send_poll(restarted, ids["gw"], 1, 0) is None
    assert send_answer(restarted, ids["a"], 1, 0) is None
    assert len(memory_repo.polls()) == 1 and len(memory_repo.poll_responses()) == 1


def test_pipeline_on_both_back_ends_matches_audits_once_and_skips_replays(repo, ids):
    h = Handler(repo)
    pid = ids["pid"]
    assert send_poll(h, ids["gw"], pid, 0) is not None
    matched = send_answer(h, ids["a"], pid, 0).poll_response
    unmatched = send_answer(h, ids["b"], pid + 1, 0).poll_response   # no poll pid+1 stored
    assert matched.poll_ref == repo.polls(gateway_id=ids["gw"])[0].id and unmatched.poll_ref is None
    restarted = Handler(repo)                                  # retained messages re-delivered
    assert send_poll(restarted, ids["gw"], pid, 0) is None
    assert send_answer(restarted, ids["a"], pid, 0) is None
    assert send_answer(restarted, ids["b"], pid + 1, 0) is None
    assert len(repo.polls(gateway_id=ids["gw"])) == 1
    assert [r.poll_ref for r in repo.poll_responses(device_id=ids["a"])] == [matched.poll_ref]
    assert len(repo.audit_entries(device_id=ids["b"], event_type=AuditEvent.POLL_UNMATCHED)) == 1
    assert repo.audit_entries(device_id=ids["a"]) == [] and repo.get_node_state(ids["gw"]) is None


def test_an_invalid_poll_is_rejected_not_stored(handler, memory_repo, ids):
    bad = {"device_id": ids["gw"], "type": "poll", "timestamp": ts(at(0)), "poll_id": -1, "sent_ts": ts(at(0)),
           "interval_s": 20}
    handler.process(f"solaris/gateway/{ids['gw']}/poll", json.dumps(bad).encode(), at(1))
    assert memory_repo.polls() == []
    (rej,) = memory_repo.audit_entries(event_type=AuditEvent.MESSAGE_REJECTED)
    assert "poll_id" in [e["field"] for e in rej.details["errors"]]


# =================================================================================================
# Per-node results (analytics.polls) and the report
# =================================================================================================

def fill(handler, ids, rounds=6):
    """Node a answers every poll at 2 s; node b first answers poll 1 and misses polls 3 and 4."""
    for n in range(rounds):
        send_poll(handler, ids["gw"], n, 20 * n)
        send_answer(handler, ids["a"], n, 20 * n, 2.0, name="Node A", node_rssi=-96, node_snr=5.5)
        if n >= 1 and n not in (3, 4):
            send_answer(handler, ids["b"], n, 20 * n, 10.0 + n / 10)


def test_answered_and_missed_counted_from_the_first_answer(handler, memory_repo, ids):
    fill(handler, ids)
    s = poll_summary(memory_repo.polls(), memory_repo.poll_responses(), until=at(5 * 20 + 40))
    assert {k: s[ids["a"]][k] for k in ("name", "polls", "answered", "missed", "answer_rate")} == \
        {"name": "Node A", "polls": 6, "answered": 6, "missed": 0, "answer_rate": 1.0}
    assert (s[ids["b"]]["polls"], s[ids["b"]]["answered"], s[ids["b"]]["missed"]) == (5, 3, 2)
    assert (s[ids["a"]]["delay_ms_median"], s[ids["a"]]["node_rssi_median"], s[ids["b"]]["node_rssi_median"]) == \
        (2000, -96, None)
    assert s[ids["b"]]["delay_ms_max"] == 10500
    # the last poll (sent at 100 s) is open until 140 s (2 x interval_s): not counted before
    assert poll_summary(memory_repo.polls(), memory_repo.poll_responses(), until=at(139))[ids["a"]]["polls"] == 5


def test_each_gateway_is_counted_from_the_first_answer_to_it(handler, memory_repo, ids):
    gw2 = ids["gw"] + "x"
    for n in range(6):
        send_poll(handler, ids["gw"], n, 20 * n)
        send_poll(handler, gw2, 100 + n, 20 * n + 1)
        send_answer(handler, ids["a"], n, 20 * n)
        if n >= 4:                                            # in range of the second Gateway from poll 4 on
            send_answer(handler, ids["a"], 100 + n, 20 * n + 1, 5.0)
    s = poll_summary(memory_repo.polls(), memory_repo.poll_responses(), until=at(1000))[ids["a"]]
    assert (s["polls"], s["answered"], s["missed"]) == (6 + 2, 8, 0)


def test_answers_whose_poll_is_outside_the_window_are_counted_apart(handler, memory_repo, ids):
    fill(handler, ids)
    since = at(20 * 3 + 1)                                    # after poll 3 was received, before its answers
    polls = memory_repo.polls(since=since)
    answers = memory_repo.poll_responses(since=since)
    s = poll_summary(polls, answers, until=at(1000))[ids["a"]]
    assert (s["polls"], s["answered"], s["answers_poll_outside_window"], s["unmatched_answers"]) == (2, 2, 1, 0)
    assert s["delay_ms_median"] == 2000                       # every answer of the node, as the radio medians


def test_values_storage_cannot_hold_are_rejected(handler, memory_repo, ids):
    send_poll(handler, ids["gw"], 1, 0, interval=10**300)
    send_answer(handler, ids["a"], 1, 0, response_delay_ms=2**63)
    assert memory_repo.polls() == [] and memory_repo.poll_responses() == []
    fields = [e["field"] for a in memory_repo.audit_entries(event_type=AuditEvent.MESSAGE_REJECTED)
              for e in a.details["errors"]]
    assert fields == ["interval_s", "response_delay_ms"]


def run(repo, capsys, *argv):
    code = report.main(list(argv), repo=repo)
    return code, capsys.readouterr().out


def test_report_polls_summary_and_answers(handler, memory_repo, ids, capsys):
    fill(handler, ids)
    code, out = run(memory_repo, capsys, "polls", "--since", "2026-11-23T09:00Z", "--until", "2026-11-23T10:03Z",
                    "--format", "csv")
    assert code == 0
    rows = {r["device_id"]: r for r in csv.DictReader(io.StringIO(out))}
    assert (rows[ids["a"]]["answered"], rows[ids["b"]]["missed"], rows[ids["b"]]["answer_rate"]) == ("6", "2", "0.6")
    code, out = run(memory_repo, capsys, "polls", "--since", "2026-11-23T09:00Z", "--until", "2026-11-23T10:03Z",
                    "--answers", "--format", "csv", "--device", ids["b"])
    answers = list(csv.DictReader(io.StringIO(out)))
    assert len(answers) == 3 and {a["gateway_id"] for a in answers} == {ids["gw"]}
    assert answers[0]["poll_sent_ts"] == "2026-11-23T10:00:20Z" and answers[0]["response_delay_ms"] == "10100"


def test_export_writes_poll_csvs_and_a_polling_summary(handler, memory_repo, ids, tmp_path, capsys):
    fill(handler, ids)
    code, out = run(memory_repo, capsys, "export", "--since", "2026-11-23T09:00Z", "--until", "2026-11-23T10:03Z",
                    "--out", str(tmp_path))
    assert code == 0 and "Polls (v0.2 DRAFT): 6" in out
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["files"]["polls.csv"] == 6 and summary["files"]["poll_responses.csv"] == 6 + 3
    assert summary["polling"]["gateways"] == [ids["gw"]]
    assert summary["polling"]["nodes"][ids["b"]]["missed"] == 2
    assert ids["gw"] not in summary["nodes"]                 # the Gateway is not a node


# =================================================================================================
# Yair's poll_demo() (PR #54) fed through the ingestor
# =================================================================================================

def gateway_dir() -> Path | None:
    env = os.getenv("SOLARIS_GATEWAY_POLLING_DIR")
    for d in ([Path(env)] if env else []) + [PROJECT_DIR / "gateway"]:
        if (d / "polling.py").is_file() and (d / "tools" / "fake_nodes.py").is_file():
            return d
    return None


@pytest.mark.skipif(gateway_dir() is None, reason="needs PR #54 on main, or SOLARIS_GATEWAY_POLLING_DIR")
def test_his_demo_run_is_stored_one_row_per_message_and_replays_add_nothing(memory_repo):
    sys.path.insert(0, str(PROJECT_DIR / "simulator" / "tools"))
    import poll_feed
    fake_nodes, polling, _publish, _ = poll_feed.load_yair(gateway_dir())
    from clock import ManualClock                         # his, from the checkout
    clock = ManualClock()
    clock.sync(datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    nodes = fake_nodes.make_poll_nodes(150.0)             # seed 1: 48 answers, 12 lost (250 m+: none answer)
    poller = polling.Poller("gw-01", clock, names={n.device_id: n.name for n in nodes})
    sent: list = []
    counts = fake_nodes.poll_demo(nodes, poller, 20, clock.advance, sent.append, random.Random(1),
                                  log=lambda _s: None)
    assert counts["lost"] > 0, "pick a distance where some answers are lost"

    handler = Handler(memory_repo)

    def feed():
        for m in sent:
            when = m.payload.get("gw_received_at") or m.payload["sent_ts"]
            received = datetime.fromisoformat(when.replace("Z", "+00:00")) + timedelta(milliseconds=50)
            handler.process(m.topic, json.dumps(m.payload).encode(), received)

    feed()
    polls, answers = memory_repo.polls(), memory_repo.poll_responses()
    assert len(polls) == counts["polls"] == 20
    assert len(answers) == counts["answers"]
    assert all(a.poll_ref is not None for a in answers)
    assert memory_repo.audit_entries() == []
    s = poll_summary(polls, answers, until=polls[-1].sent_ts + timedelta(seconds=2 * polls[-1].interval_s))
    assert sum(v["answered"] for v in s.values()) == counts["answers"]
    assert sum(v["missed"] for v in s.values()) > 0
    feed()                                                 # every message again (retained, a restart)
    assert (len(memory_repo.polls()), len(memory_repo.poll_responses())) == (20, counts["answers"])
