"""Supervisor read-only capability probe for the protected InfluxDB app."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiohasupervisor.models.host import DiskUsage
    from homeassistant.core import HomeAssistant


@dataclass(frozen=True)
class SupervisorUsage:
    """One exact, verified Supervisor disk-usage result."""

    size: int | None
    status: str
    detail: str


def extract_addon_usage(disk_usage: DiskUsage, slug: str) -> SupervisorUsage:
    """Return one exact app subtree from a typed Supervisor disk-usage tree."""
    try:
        children = disk_usage.children
    except AttributeError:
        return SupervisorUsage(
            None, "unavailable", "Supervisor disk-usage response malformed")
    if not isinstance(children, list):
        return SupervisorUsage(
            None, "unavailable",
            "Supervisor disk children missing or malformed")
    try:
        addon_groups = [
            node for node in children
            if node.id in ("addons_data", "apps_data")
        ]
    except AttributeError:
        return SupervisorUsage(
            None, "unavailable", "Supervisor disk child malformed")
    if not addon_groups:
        return SupervisorUsage(
            None, "unavailable",
            "apps_data/addons_data breakdown missing; depth/permissions may be insufficient")
    if len(addon_groups) != 1:
        return SupervisorUsage(
            None, "unavailable",
            "Supervisor app-data breakdown is ambiguous")
    addons = addon_groups[0]
    try:
        addon_children = addons.children
    except AttributeError:
        return SupervisorUsage(
            None, "unavailable",
            "Per-add-on disk breakdown missing or malformed")
    if not isinstance(addon_children, list):
        return SupervisorUsage(
            None, "unavailable",
            "Per-add-on disk breakdown missing or malformed")
    try:
        matching = [
            node for node in addon_children
            if str(node.id).split("/")[-1] == slug
        ]
    except AttributeError:
        return SupervisorUsage(
            None, "unavailable", "Per-add-on disk child malformed")
    if len(matching) != 1:
        return SupervisorUsage(
            None, "unavailable",
            f"Exact add-on {slug} not present in Supervisor breakdown")
    try:
        value = matching[0].used_bytes
    except AttributeError:
        return SupervisorUsage(
            None, "unavailable", "No numeric used_bytes for add-on")
    if type(value) is not int or value < 0:
        return SupervisorUsage(
            None, "unavailable", "No numeric used_bytes for add-on")
    return SupervisorUsage(
        value, "ok",
        "Supervisor apps_data per-app total; not engine-only")


async def get_influx_usage(
        hass: HomeAssistant, slug: str) -> SupervisorUsage:
    """Read exact app usage through Home Assistant's supported client.

    The Home Assistant client selects the supported Supervisor transport. This
    integration deliberately has no token-over-HTTP fallback.
    """
    try:
        from homeassistant.components.hassio import get_supervisor_client
    except (ImportError, ModuleNotFoundError):
        return SupervisorUsage(
            None, "unavailable",
            "Home Assistant Supervisor client is not available")

    try:
        client = get_supervisor_client(hass)
        disk_usage = await client.host.get_disk_usage(max_depth=2)
    except TimeoutError:
        return SupervisorUsage(
            None, "unavailable", "Supervisor disk-usage probe timed out")
    except PermissionError:
        return SupervisorUsage(
            None, "unavailable", "Supervisor disk-usage permission denied")
    except Exception as err:  # no Supervisor, API denial, transport, bad response
        return SupervisorUsage(
            None, "unavailable",
            f"Supervisor disk-usage probe failed: {type(err).__name__}")
    return extract_addon_usage(disk_usage, slug)
