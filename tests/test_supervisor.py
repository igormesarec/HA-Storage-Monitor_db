"""Regressions for Home Assistant's typed Supervisor client integration."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
import sys
import types

from ha_storage_monitor.supervisor import get_influx_usage


SLUG = "a0d7b954_influxdb"
INTEGRATION = (Path(__file__).parents[1] / "custom_components" /
               "ha_storage_monitor")


@dataclass(frozen=True)
class DiskUsage:
    """Attribute-only equivalent of aiohasupervisor.models.host.DiskUsage."""

    id: str
    used_bytes: int
    children: list["DiskUsage"] | None = None


def _install_hassio_client(monkeypatch, factory):
    homeassistant = types.ModuleType("homeassistant")
    homeassistant.__path__ = []
    components = types.ModuleType("homeassistant.components")
    components.__path__ = []
    hassio = types.ModuleType("homeassistant.components.hassio")
    hassio.get_supervisor_client = factory
    homeassistant.components = components
    components.hassio = hassio
    monkeypatch.setitem(sys.modules, "homeassistant", homeassistant)
    monkeypatch.setitem(sys.modules, "homeassistant.components", components)
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", hassio)


def _client(result):
    class Host:
        calls = []

        async def get_disk_usage(self, *, max_depth):
            self.calls.append(max_depth)
            if isinstance(result, BaseException):
                raise result
            return result

    return types.SimpleNamespace(host=Host())


def test_typed_disk_usage_extracts_only_exact_influx_subtree(monkeypatch):
    tree = DiskUsage("default", 9000, [
        DiskUsage("apps_data", 8000, [
            DiskUsage("different_app", 6000),
            DiskUsage(SLUG, 2000),
        ]),
        DiskUsage("backup", 1000),
    ])
    client = _client(tree)
    hass = object()

    def factory(received_hass):
        assert received_hass is hass
        return client

    _install_hassio_client(monkeypatch, factory)
    usage = asyncio.run(get_influx_usage(hass, SLUG))

    assert usage.size == 2000
    assert usage.status == "ok"
    assert client.host.calls == [2]


def test_missing_supervisor_is_unavailable_without_http_fallback(monkeypatch):
    def missing(_hass):
        raise KeyError("SUPERVISOR")

    _install_hassio_client(monkeypatch, missing)
    usage = asyncio.run(get_influx_usage(object(), SLUG))

    assert usage.size is None
    assert usage.status == "unavailable"
    assert "KeyError" in usage.detail


def test_missing_supervisor_component_is_unavailable(monkeypatch):
    homeassistant = types.ModuleType("homeassistant")
    homeassistant.__path__ = []
    components = types.ModuleType("homeassistant.components")
    components.__path__ = []
    homeassistant.components = components
    monkeypatch.setitem(sys.modules, "homeassistant", homeassistant)
    monkeypatch.setitem(sys.modules, "homeassistant.components", components)
    monkeypatch.delitem(
        sys.modules, "homeassistant.components.hassio", raising=False)

    usage = asyncio.run(get_influx_usage(object(), SLUG))

    assert usage.size is None
    assert usage.status == "unavailable"
    assert "client is not available" in usage.detail


def test_supervisor_timeout_is_unavailable(monkeypatch):
    _install_hassio_client(
        monkeypatch, lambda _hass: _client(TimeoutError("slow")))
    usage = asyncio.run(get_influx_usage(object(), SLUG))

    assert usage.size is None
    assert usage.status == "unavailable"
    assert "timed out" in usage.detail


def test_supervisor_permission_failure_is_unavailable(monkeypatch):
    _install_hassio_client(
        monkeypatch, lambda _hass: _client(PermissionError("denied")))
    usage = asyncio.run(get_influx_usage(object(), SLUG))

    assert usage.size is None
    assert usage.status == "unavailable"
    assert "permission denied" in usage.detail


def test_malformed_typed_response_is_unavailable(monkeypatch):
    _install_hassio_client(monkeypatch, lambda _hass: _client(None))
    usage = asyncio.run(get_influx_usage(object(), SLUG))

    assert usage.size is None
    assert usage.status == "unavailable"
    assert "malformed" in usage.detail


def test_integration_source_has_no_deprecated_supervisor_http_path():
    supervisor = (INTEGRATION / "supervisor.py").read_text(encoding="utf-8")
    runtime = (INTEGRATION / "__init__.py").read_text(encoding="utf-8")
    capability_probe = (Path(__file__).parents[1] /
                        "capability-probe.sh").read_text(encoding="utf-8")

    for deprecated in (
            "SUPERVISOR_TOKEN", "HASSIO_TOKEN", "http://supervisor",
            "async_get_clientsession", "ClientTimeout"):
        assert deprecated not in supervisor
        assert deprecated not in runtime
        assert deprecated not in capability_probe
    assert "get_supervisor_client" in supervisor
    assert "get_disk_usage(max_depth=2)" in supervisor
