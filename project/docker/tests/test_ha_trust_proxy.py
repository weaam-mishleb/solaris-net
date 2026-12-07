"""docker/scripts/ha_trust_proxy.py: the HTTP settings it sends to HA (SCRUM-68). No HA needed.

Run from project/:
    python -m pytest -q docker/tests/test_ha_trust_proxy.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ha_trust_proxy.py"
_spec = importlib.util.spec_from_file_location("ha_trust_proxy", SCRIPT)
htp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(htp)

# HA 2026.11's stored default (http/config "stable" on a fresh install)
STABLE = {
    "server_port": 8123,
    "cors_allowed_origins": ["https://cast.home-assistant.io"],
    "login_attempts_threshold": -1,
    "ip_ban_enabled": True,
    "ssl_profile": "intermediate_v6",
    "use_x_frame_options": True,
    "created_at": "2026-11-21T17:26:54+00:00",
    "error": None,
    "error_message": None,
}


def test_trust_sets_exactly_one_address_and_keeps_every_other_setting():
    conf = htp.proxy_config(STABLE, "172.31.0.1")
    assert conf["use_x_forwarded_for"] is True
    assert conf["trusted_proxies"] == ["172.31.0.1/32"]
    assert {k: v for k, v in conf.items() if k not in ("use_x_forwarded_for", "trusted_proxies")} == {
        k: v for k, v in STABLE.items() if k not in htp.META}


@pytest.mark.parametrize("not_one_address", ["172.31.0.0/24", "172.31.0.1/32", "tailscale", ""])
def test_a_range_or_a_name_is_refused(not_one_address):
    with pytest.raises(ValueError):
        htp.proxy_config(STABLE, not_one_address)


def test_off_removes_the_proxy_settings():
    trusted = {**STABLE, "use_x_forwarded_for": True, "trusted_proxies": ["172.31.0.1/32"]}
    conf = htp.proxy_config(trusted, None)
    assert "use_x_forwarded_for" not in conf and "trusted_proxies" not in conf


def test_metadata_is_never_sent_back():
    assert not set(htp.META) & set(htp.proxy_config(STABLE, "172.31.0.1"))


def test_an_ipv6_address_is_trusted_as_a_single_host():
    assert htp.proxy_config(STABLE, "fd7a:115c:a1e0::1")["trusted_proxies"] == ["fd7a:115c:a1e0::1/128"]
