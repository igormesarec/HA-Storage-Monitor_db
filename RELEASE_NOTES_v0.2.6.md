# Home Assistant Storage Monitor 0.2.6-beta.1

This beta replaces the custom integration's deprecated Supervisor token-over-
HTTP request with Home Assistant's supported Supervisor client. InfluxDB app
usage is now obtained through
`homeassistant.components.hassio.get_supervisor_client(hass)` and the typed
`await client.host.get_disk_usage(max_depth=2)` API.

The exact subtree rule is unchanged: only one matching
`a0d7b954_influxdb` child beneath `apps_data` or `addons_data`, with a genuine
non-negative integer `used_bytes`, is accepted. Missing Supervisor support,
timeouts, permission failures, malformed trees and missing or ambiguous app
nodes remain unavailable rather than zero. No token-based HTTP fallback is
retained.

The optional `hassio` initialization ordering allows Supervisor installations
to initialize that integration first without making it mandatory on Home
Assistant Core/Container. The six-elapsed-hour probe reservation and cooldown,
durable cached result and timestamp, interruption recovery, history database
schema, stale/unavailable behavior and growth evidence are unchanged.

`capability-probe.sh` is separate from the integration because Terminal & SSH
runs as an app. It now permits only the Supervisor socket transport and exits
without a request when that socket is unavailable; it never falls back to a
Supervisor token.

Offline tests cover typed responses, exact subtree isolation, ambiguous parent
or app identifiers, malformed responses, missing Supervisor, timeout and
permission failures, and the absence of the deprecated HTTP path. CI installs
and exercises the real `DiskUsage` model from both `aiohasupervisor 0.6.0` and
`0.11.0`.

`get_supervisor_client(hass)` has been available since Home Assistant Core
2024.10.0. The user's confirmed Core 2026.10.4 pins `aiohasupervisor 0.6.0`,
whose `HostClient.get_disk_usage(max_depth)` returns the same typed
`DiskUsage(id, used_bytes, children)` structure used by current Core 2026.12.0
and `aiohasupervisor 0.11.0`. In 2026.10.4, Home Assistant still owns and
selects its then-current authenticated Supervisor transport; Storage Monitor
does not read or retain that credential. The documented 2027.6 token-over-
network removal therefore does not require another Storage Monitor transport
change.

This remains a beta. After separate approval, install it through the existing
controlled HACS workflow and perform one controlled Home Assistant Core
restart; a config-entry reload cannot import replaced Python module code.
Preserve `.storage/ha_storage_monitor_history.sqlite3`. Confirm the InfluxDB
source either reports one exact app total or clearly reports unavailable, and
confirm no additional Supervisor scan occurs inside six elapsed hours. Do not
publish a stable release until this path is validated on live Home Assistant
OS.
