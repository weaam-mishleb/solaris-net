"""The server override (docker/docker-compose.server.yml, SCRUM-68) and its example env file.

Plain file checks, no Docker needed. Run from project/:
    python -m pytest -q docker/tests/test_server_compose.py

Docker bypasses ufw, so the override itself must keep every port off the internet: each published
port is bound to HQ_BIND_IP (the server's Tailscale IP) or 127.0.0.1, PostgreSQL publishes none.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

PROJECT = Path(__file__).resolve().parents[2]
DOCKER = PROJECT / "docker"
SECRET_KEY = re.compile(r"PASSWORD|TOKEN|SECRET|KEY", re.I)


class _ComposeLoader(yaml.SafeLoader):
    """Compose's `!override` / `!reset` tags, kept as (tag, value) so the test can see them."""


def _tagged(tag):
    def build(loader, node):
        value = (loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode)
                 else loader.construct_mapping(node) if isinstance(node, yaml.MappingNode)
                 else loader.construct_scalar(node))
        return (tag, value)
    return build


for _tag in ("!override", "!reset"):
    _ComposeLoader.add_constructor(_tag, _tagged(_tag))


def load(name: str) -> dict:
    return yaml.load((DOCKER / name).read_text(encoding="utf-8"), Loader=_ComposeLoader)


@pytest.fixture(scope="module")
def base() -> dict:
    return load("docker-compose.yml")


@pytest.fixture(scope="module")
def server() -> dict:
    return load("docker-compose.server.yml")


def env_example() -> dict[str, str]:
    out = {}
    for line in (DOCKER / ".env.server.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k] = v
    return out


def test_every_service_restarts_and_rotates_its_logs(base, server):
    assert set(server["services"]) == set(base["services"])
    for name, svc in server["services"].items():
        assert svc["restart"] == "unless-stopped", name
        opts = svc["logging"]["options"]
        assert svc["logging"]["driver"] == "json-file" and opts["max-size"] and opts["max-file"], name


def test_every_published_port_is_replaced_and_bound_to_tailscale_or_loopback(base, server):
    for name, svc in base["services"].items():
        if "ports" not in svc:
            continue
        tag, ports = server["services"][name]["ports"]   # a plain list would add to the base's ports
        assert tag in ("!override", "!reset"), name
        for p in ports:
            assert p.startswith(("${HQ_BIND_IP", "127.0.0.1:")), (name, p)


def test_postgres_publishes_no_port(server):
    assert server["services"]["postgres"]["ports"] == ("!reset", [])


def test_ha_is_reached_only_through_tailscale_serve(server):
    assert server["services"]["homeassistant"]["ports"] == ("!override", ["127.0.0.1:${HA_PORT:-8123}:8123"])


def test_the_network_subnet_is_fixed_for_the_trusted_proxy(server):
    ipam = server["networks"]["solaris-net"]["ipam"]["config"][0]
    assert ipam == {"subnet": "${HQ_DOCKER_SUBNET:-172.31.0.0/24}", "gateway": "${HQ_DOCKER_GATEWAY:-172.31.0.1}"}
    assert env_example()["HQ_DOCKER_GATEWAY"] == "172.31.0.1"


def test_the_example_env_has_every_variable_and_only_placeholders():
    env = env_example()
    used = set(re.findall(r"\$\{(\w+)", (DOCKER / "docker-compose.server.yml").read_text(encoding="utf-8")))
    assert used <= set(env), used - set(env)
    for k, v in env.items():
        if SECRET_KEY.search(k):
            assert v == "CHANGE_ME", k
    assert env["SOLARIS_CONSOLE_PROFILE"] == "field-test"


def test_the_example_has_one_comment_line_per_variable():
    lines = (DOCKER / ".env.server.example").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line and not line.startswith("#"):
            assert lines[i - 1].startswith("# ") and not lines[i - 1].startswith("# ---"), line


def test_server_env_copies_are_git_ignored_and_the_example_is_not():
    project = (PROJECT / ".gitignore").read_text(encoding="utf-8").splitlines()
    docker = (DOCKER / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in project and ".env.*" in project and ".env" in docker
    assert "!.env.server.example" in docker


def test_the_server_env_always_includes_the_override():
    env = env_example()
    assert env["COMPOSE_FILE"] == "docker-compose.yml:docker-compose.server.yml"
    assert env["COMPOSE_PATH_SEPARATOR"] == ":"


def test_shell_scripts_are_lf_in_the_repo_and_forced_lf_by_gitattributes():
    attrs = (PROJECT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "*.sh text eol=lf" in attrs
    scripts = sorted(PROJECT.glob("docker/scripts/*.sh")) + [PROJECT / "ingestor" / "entrypoint.sh"]
    assert len(scripts) >= 2
    for sh in scripts:
        data = sh.read_bytes()
        assert data.startswith(b"#!/bin/sh\n") and b"\r" not in data, sh
