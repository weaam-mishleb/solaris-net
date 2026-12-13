"""HA side of the polling demo (contract v0.2 DRAFT, PR #53; SCRUM-58): Online/Offline by
unanswered polls.

Two kinds of checks, without a running HA:
  * the package YAML: triggers, recorder, ACL;
  * the real templates, rendered with Jinja2 (HA's template engine) and small stand-ins for HA's
    helpers: the poll-state machine, the v0.2 checks against every contract example, and the
    offline sweep skipping polled nodes. These skip when jinja2 is not installed
    (`pip install -r ha/requirements.txt`).
"""

from __future__ import annotations

import ast
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

try:
    import jinja2
except ImportError:  # the rendering tests below skip; the structure tests still run
    jinja2 = None

PROJECT = Path(__file__).resolve().parents[2]
TEXT = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")
EXAMPLES = PROJECT / "contracts" / "examples" / "v0.2"
needs_jinja = pytest.mark.skipif(jinja2 is None, reason="jinja2 not installed (pip install -r ha/requirements.txt)")


class HALoader(yaml.SafeLoader):
    pass


HALoader.add_multi_constructor("!", lambda loader, suffix, node: None)
PKG = yaml.load(TEXT, Loader=HALoader)


def automation(aid: str) -> dict:
    return next(a for a in PKG["automation"] if a.get("id") == aid)


def poll_sensor() -> tuple[dict, list]:
    for block in PKG["template"]:
        for s in block.get("sensor", []):
            if s.get("unique_id") == "solaris_poll_state":
                return s, block["triggers"]
    raise AssertionError("sensor.solaris_poll_state not found")


# --- package structure (no jinja2 needed) ---------------------------------------------------------

def test_poll_ingest_takes_both_v02_topics():
    ingest = automation("solaris_poll_ingest")
    assert [(t["topic"], t["id"]) for t in ingest["triggers"]] == [
        ("solaris/gateway/+/poll", "poll"), ("solaris/nodes/+/poll_response", "answer")]
    assert ingest["mode"] == "queued"


def test_poll_state_has_one_writer_and_follows_node_removal():
    _, triggers = poll_sensor()
    assert sorted(t["event_type"] for t in triggers) == [
        "solaris_node_removed", "solaris_poll_answer", "solaris_poll_seen"]
    fired = re.findall(r"- event: (solaris_poll_\w+)", TEXT)
    assert sorted(fired) == ["solaris_poll_answer", "solaris_poll_seen"]   # only solaris_poll_ingest
    assert "sensor.solaris_poll_state" in PKG["recorder"]["exclude"]["entities"]


def test_polling_demo_panel_for_everyone_at_poll_demo():
    panel = {p["name"]: p for p in PKG["panel_custom"]}["solaris-poll-demo"]
    assert (panel["url_path"], panel["require_admin"]) == ("poll-demo", False)
    assert panel["module_url"] == "/local/solaris/poll-demo.js?v=3"     # raise ?v= on every change of the module


def test_polling_demo_panel_only_reads_the_poll_sensor():
    src = (PROJECT / "ha" / "www" / "solaris" / "poll-demo.js").read_text(encoding="utf-8")
    assert "const SENSOR = 'sensor.solaris_poll_state';" in src
    assert re.findall(r"h\.states\[(\w+)\]", src) == ["SENSOR"]
    for writes in ("callService", "callWS", "callApi", "sendMessage", "localStorage"):
        assert writes not in src
    assert re.findall(r"fetch\(([^,)]+)", src) == ["BASE + 'i18n.json'"]
    assert "customElements.define('solaris-poll-demo'" in src
    # a custom element's constructor may not set attributes: `this.lang = ...` sets the `lang`
    # attribute, and HA then fails to create the panel ("The result must not have attributes")
    ctor = src.split("constructor() {", 1)[1].split("\n  }\n", 1)[0]
    assert "this.lang" not in src and "setAttribute" not in ctor


@pytest.mark.parametrize("name", ["acl", "acl.proposed"])
def test_acl_lets_the_gateway_publish_and_ha_read_the_poll_topics(name):
    """v0.2 was approved (#53, 09.12): its lines are in the default `acl`, and the dev ACL keeps them."""
    acl = (PROJECT / "docker" / "mosquitto" / "config" / name).read_text(encoding="utf-8")
    publisher = acl.split("user publisher", 1)[1].split("\nuser ", 1)[0]
    assert "topic write solaris/gateway/+/poll" in publisher
    assert "topic write solaris/nodes/+/poll_response" in publisher
    ha = acl.split("user homeassistant", 1)[1].split("\nuser ", 1)[0]
    assert "topic read solaris/gateway/+/poll" in ha
    assert "topic read solaris/nodes/#" in ha                     # covers poll_response
    assert "solaris/gateway/+/status" not in acl.replace("# solaris/gateway/+/status", "")   # still reserved


# --- the real templates, rendered -----------------------------------------------------------------

NOW = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
if jinja2 is not None:
    ENV = jinja2.Environment()
    ENV.tests["match"] = lambda value, pattern: isinstance(value, str) and re.match(pattern, value) is not None


def render(template: str, **ctx):
    return ENV.from_string(template).render(**ctx).strip()


class PollState:
    """sensor.solaris_poll_state, driven by the same events solaris_poll_ingest fires."""

    def __init__(self):
        self.sensor, _ = poll_sensor()
        self.attrs: dict = {}
        self.state = 0

    def fire(self, trigger_id: str, **data):
        ctx = {"this": SimpleNamespace(attributes=self.attrs),
               "trigger": SimpleNamespace(id=trigger_id, event=SimpleNamespace(data=data))}
        new = {k: ast.literal_eval(render(t, **ctx)) for k, t in self.sensor["attributes"].items()}
        self.state = int(render(self.sensor["state"], **ctx))
        self.attrs = new
        return self

    def poll(self, poll_id, gateway="gw-01", sec=0, threshold=3):
        return self.fire("poll", gateway_id=gateway, poll_id=poll_id, interval_s=20, threshold=threshold,
                         sent_ts=f"T{sec}", rx=(NOW + timedelta(seconds=sec)).isoformat())

    def answer(self, device_id, poll_id, delay_ms=2100, sec=0):
        return self.fire("answer", device_id=device_id, poll_id=poll_id,
                         rx=(NOW + timedelta(seconds=sec)).isoformat(),
                         answer={"poll_id": poll_id, "response_delay_ms": delay_ms, "rssi": -98, "snr": 4.25})

    def node(self, device_id) -> dict:
        return self.attrs["nodes"][device_id]


@needs_jinja
def test_a_node_that_answers_every_poll_stays_online():
    s = PollState()
    for pid in range(1, 6):
        s.poll(pid).answer("n1", pid)
    assert s.node("n1")["missed"] == 0 and s.node("n1")["offline"] is False
    assert s.state == 1


@needs_jinja
def test_offline_after_three_polls_in_a_row_without_an_answer_and_back_on_the_next_answer():
    s = PollState()
    s.poll(1).answer("n1", 1).answer("n2", 1)
    s.poll(2).answer("n1", 2)                 # n2 silent from now on
    s.poll(3).answer("n1", 3)
    assert (s.node("n2")["missed"], s.node("n2")["offline"]) == (1, False)   # missed poll 2
    s.poll(4).answer("n1", 4)
    assert (s.node("n2")["missed"], s.node("n2")["offline"]) == (2, False)
    s.poll(5)
    assert (s.node("n2")["missed"], s.node("n2")["offline"]) == (3, True)    # 3 x 20 s
    assert s.node("n1")["offline"] is False
    s.answer("n2", 5)
    assert (s.node("n2")["missed"], s.node("n2")["offline"]) == (0, False)


@needs_jinja
def test_the_threshold_comes_from_the_event():
    s = PollState()
    s.poll(1).answer("n1", 1)
    s.poll(2, threshold=1).poll(3, threshold=1)
    assert s.node("n1")["offline"] is True and s.node("n1")["missed"] == 1


@needs_jinja
def test_a_retained_poll_seen_again_changes_nothing():
    s = PollState()
    s.poll(1).answer("n1", 1).poll(2)
    before = json.dumps(s.attrs, sort_keys=True)
    s.poll(2, sec=300)                         # HA restarted: the broker re-sends the retained poll
    assert json.dumps(s.attrs, sort_keys=True) == before


@needs_jinja
def test_a_gateway_restart_starts_the_counts_again():
    s = PollState()
    s.poll(40).answer("n1", 40).poll(41).poll(42)
    assert s.node("n1")["missed"] == 1         # missed 41; 42's answer can still come
    s.poll(0)                                  # Gateway restarted: poll_id went backwards
    assert s.node("n1")["missed"] == 0 and s.node("n1")["last_poll_id"] is None
    s.answer("n1", 0).poll(1)
    assert s.node("n1")["missed"] == 0 and s.node("n1")["offline"] is False


@needs_jinja
def test_answers_that_came_in_while_ha_missed_polls_still_count():
    s = PollState()
    s.poll(1).answer("n1", 1)
    s.answer("n1", 4)                          # HA did not see polls 2-4, but saw the answer to 4
    s.poll(5)
    assert s.node("n1")["missed"] == 0


@needs_jinja
def test_the_timeline_keeps_15_polls_and_puts_each_answer_on_its_poll():
    s = PollState()
    for pid in range(1, 21):
        s.poll(pid).answer("n1", pid, delay_ms=2000 + pid)
    s.answer("n2", 19, delay_ms=15100)        # late answer to an older poll
    polls = s.attrs["polls"]
    assert [q["poll_id"] for q in polls] == list(range(6, 21))
    assert polls[-1]["answers"]["n1"]["delay_ms"] == 2020
    assert polls[-2]["answers"] == {"n1": {"delay_ms": 2019, "rssi": -98, "snr": 4.25},
                                    "n2": {"delay_ms": 15100, "rssi": -98, "snr": 4.25}}


@needs_jinja
def test_removing_a_node_drops_it():
    s = PollState()
    s.poll(1).answer("n1", 1).answer("n2", 1)
    s.fire("removed", device_id="n2")
    assert list(s.attrs["nodes"]) == ["n1"] and s.state == 1


@needs_jinja
@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*/*.json")), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_ha_checks_agree_with_the_contract_examples(path):
    fx = json.loads(path.read_text(encoding="utf-8"))
    topic = fx["topic"]
    triggered = re.fullmatch(r"solaris/gateway/[^/]+/poll|solaris/nodes/[^/]+/poll_response", topic)
    if not triggered:
        pytest.skip("HA does not subscribe to this topic")
    if fx.get("expect_error") == "retain":
        pytest.skip("HA cannot see the retain flag of a delivered message")
    ingest = automation("solaris_poll_ingest")
    parts = topic.split("/")
    result = render(ingest["variables"]["valid"], p=fx["payload"], topic_id=parts[2], mtype=parts[3])
    assert result == str(path.parent.name == "valid"), fx.get("description")


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


@needs_jinja
def test_every_template_of_the_poll_automation_and_sensor_compiles():
    env = jinja2.Environment()
    env.tests["match"] = ENV.tests["match"]
    env.filters["timestamp_custom"] = lambda v, fmt: v               # HA filter, compile check only
    parts = [automation("solaris_poll_ingest"), automation("solaris_offline_sweep"), poll_sensor()[0]]
    templates = [s for p in parts for s in _strings(p) if "{{" in s or "{%" in s]
    assert len(templates) > 30
    for t in templates:
        env.parse(t)
        env.from_string(t)                                            # unknown filters fail here


def sweep_offline(registry: dict, poll_gateways: dict, poll_nodes: dict) -> list:
    v = automation("solaris_offline_sweep")["variables"]
    attrs = {("sensor.solaris_node_registry", "nodes"): registry,
             ("sensor.solaris_poll_state", "gateways"): poll_gateways,
             ("sensor.solaris_poll_state", "nodes"): poll_nodes}
    ctx = {"state_attr": lambda e, a: attrs.get((e, a)), "now": lambda: NOW,
           "as_datetime": datetime.fromisoformat, "missed": 3.0, "interval_s": 30.0}
    ctx["polled"] = ast.literal_eval(render(v["polled"], **ctx))
    return ast.literal_eval(render(v["newly_offline"], **ctx))


@needs_jinja
def test_sweep_leaves_polled_nodes_to_the_poll_rule_while_polling_runs():
    old = (NOW - timedelta(seconds=200)).isoformat()
    registry = {"n1": {"offline": False, "last_rx": old}, "n2": {"offline": False, "last_rx": old}}
    nodes = {"n1": {"missed": 0, "offline": False}}
    polling = {"gw-01": {"rx": (NOW - timedelta(seconds=10)).isoformat(), "interval_s": 20}}
    assert sweep_offline(registry, polling, nodes) == ["n2"]          # n1 answers polls
    stopped = {"gw-01": {"rx": (NOW - timedelta(seconds=60)).isoformat(), "interval_s": 20}}
    assert sweep_offline(registry, stopped, nodes) == ["n1", "n2"]    # polling stopped: time rule
    assert sweep_offline(registry, {}, {}) == ["n1", "n2"]            # no polling at all: unchanged
