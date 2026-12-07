"""Contract checks against Home Assistant's pinned Supervisor client models."""
from __future__ import annotations

import pytest

from ha_storage_monitor.supervisor import extract_addon_usage


aiohasupervisor = pytest.importorskip("aiohasupervisor")
from aiohasupervisor.models.host import DiskUsage  # noqa: E402


SLUG = "a0d7b954_influxdb"


def test_installed_aiohasupervisor_disk_usage_contract():
    """Exercise the real immutable model supplied by Home Assistant Core."""
    tree = DiskUsage(
        id="default",
        used_bytes=10_000,
        children=[
            DiskUsage(
                id="apps_data",
                used_bytes=8_000,
                children=[
                    DiskUsage(id="different_app", used_bytes=6_000),
                    DiskUsage(id=SLUG, used_bytes=2_000),
                ],
            ),
            DiskUsage(id="backup", used_bytes=2_000),
        ],
    )

    result = extract_addon_usage(tree, SLUG)

    assert result.status == "ok"
    assert result.size == 2_000


def test_installed_aiohasupervisor_model_fails_closed_on_ambiguity():
    tree = DiskUsage(
        id="default",
        used_bytes=4_000,
        children=[
            DiskUsage(
                id="apps_data", used_bytes=2_000,
                children=[DiskUsage(id=SLUG, used_bytes=2_000)]),
            DiskUsage(
                id="addons_data", used_bytes=2_000,
                children=[DiskUsage(id=SLUG, used_bytes=2_000)]),
        ],
    )

    result = extract_addon_usage(tree, SLUG)

    assert result.status == "unavailable"
    assert result.size is None
