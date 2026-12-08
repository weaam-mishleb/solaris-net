"""HA side of BLE tag locations (contract v0.1 section 3.5, PR #24; specs/005 US0, FR-046).

Checks the package YAML without a running HA: contract validation (incl. timestamp_source, rssi,
seq_num, via), tracker attributes, newest-sighting guard when an older sighting arrives with
retain=false, and removal.
"""

from __future__ import annotations

from pathlib import Path

import yaml

PROJECT = Path(__file__).resolve().parents[2]
TEXT = (PROJECT / "ha" / "packages" / "solaris.yaml").read_text(encoding="utf-8")


class HALoader(yaml.SafeLoader):
    pass


HALoader.add_multi_constructor("!", lambda loader, suffix, node: None)
PKG = yaml.load(TEXT, Loader=HALoader)


def automation(aid: str) -> dict:
    return next(a for a in PKG["automation"] if a.get("id") == aid)


def test_tag_ingest_validates_contract_fields_including_timestamp_source():
    ingest = automation("solaris_tag_ingest")
    assert [t.get("topic") for t in ingest["triggers"]] == ["solaris/tags/+/location"]
    valid = ingest["variables"]["valid"]
    for rule in ("^[0-9a-f]{8}$", "p.get('type') == 'location'", "-127 <= rs <= 0",
                 "0 <= sq <= 4294967295", "1 <= via | count <= 8", "ts_src in ['node', 'gateway']"):
        assert rule in valid, rule


def test_tag_tracker_carries_timestamp_source_and_keeps_newest_sighting():
    # the config is built in one script (SCRUM-50: also used after a rename)
    start = TEXT.index("  solaris_publish_tag_discovery:")
    end = TEXT.index("  solaris_publish_discovery:", start)
    section = TEXT[start:end]
    assert '"timestamp_source": value_json.get("timestamp_source", "node")' in section
    assert 'as_datetime(value_json.timestamp) < as_datetime(this.attributes.get("timestamp"))' in section
    assert "'unique_id': 'solaris_tag_' ~ tid" in section
    assert "'identifiers': ['solaris_tag:' ~ tid]" in section


def test_remove_tag_clears_discovery_and_registry():
    remove = PKG["script"]["solaris_remove_tag"]
    topics = [s["data"]["topic"] for s in remove["sequence"] if s.get("action") == "mqtt.publish"]
    assert topics == ["homeassistant/device_tracker/solaris_tag_{{ tag_id }}/tag/config"]
