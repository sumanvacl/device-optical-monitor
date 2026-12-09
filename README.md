# Network Device Optical & Interface Monitoring System

A Python/SNMP monitoring application for optical transceiver readings and physical network interface status. This guide is written for support and NOC engineers who need to understand the data flow, operate the services, troubleshoot failures, or onboard another device.

## 1. What the system monitors

### Optical transceiver monitoring
- Discovers supported optical transceiver sensors and their threshold values.
- Polls sensor values at the configured interval (currently 60 seconds in the reviewed per-device collectors).
- Converts SNMP raw values into engineering units such as dBm.
- Stores sensor definitions and timestamped readings in SQLite.
- Classifies readings against the device-provided thresholds.
- Displays readings and status in the web dashboard.
- Sends email and Telegram notifications when configured alert states change.

### Physical interface monitoring
- Polls interface names, descriptions and operational status using SNMP.
- Stores one record per physical interface in a separate SQLite database.
- Tracks UP/DOWN transitions and sends notifications for genuine transitions.
- Runs independently of optical collection.

**Important:** Interface monitoring currently reads `ifOperStatus`; it does not collect administrative status (`ifAdminStatus`). The current physical-interface filter is Cisco-style `Ethernet<slot>/<port>`. Huawei and MikroTik interface naming (for example, `XGigabitEthernet...` or `ether1`) needs an appropriate vendor/interface-name parser before those ports will appear.

## 2. Monitored device inventory

The intended device names in this project documentation are:

1. Backbone-Core-1-Cisco-Nexus-3k
2. Backbone-Core-2-Cisco-Nexus-3k
3. Backbone-Core-3-Cisco-Nexus9K-100G
4. Backbone-Core-Huawei-100G
5. Core-Upstream-Cisco-Nexus-9k-100G
6. Panthapath-Core-Cisco-Nexus9K-100G
7. Backbone-Core-MikroTik-CRS-317

Device IP addresses, SNMP communities and production inventories are deployment-specific and must be kept outside the public repository.

**Configuration note:** A name appearing in this README does not by itself activate a device. The dashboard, optical discovery/collector processes, interface monitor, alert device mapping and service manager each have their own configuration. Keep their device IDs, display names, IP addresses and SNMP configuration paths consistent. Review the actual deployment configuration before assuming every listed device is fully enabled for every monitoring function.

## 3. How data moves through the system

### Optical data path

1. **SNMP configuration** — Net-SNMP reads the device credentials and options from that device's private `snmp.conf` directory.
2. **Discovery** — a device-specific script walks the supported sensor and threshold OIDs and writes a JSON inventory under `data/`.
3. **Collector** — a device-specific collector reads that inventory, polls sensor columns, converts raw values and writes readings to `data/optical.db`.
4. **Dashboard** — the web application reads the database and presents the selected device's latest readings and threshold states.
5. **Alert worker** — the email/Telegram worker reads fresh readings, resolves each sensor to a device through `data/device_inventory.db`, compares values with thresholds and notifies on state transitions.

The optical database contains:
- `sensors`: sensor identity, name, type/unit and threshold JSON.
- `readings`: timestamped raw and converted values plus sensor status.

Per-device collectors use a unique sensor-index prefix (for example, `backbone-core-1:`) so that identical SNMP sensor indexes on different devices do not collide.

### Interface data path

1. `monitoring/interface_monitor.py` loads its `DEVICES` dictionary.
2. For each device it runs SNMP walks for interface name, alias/description and operational status.
3. It filters physical ports, updates `data/interfaces.db`, and records each device's latest polling result.
4. The dashboard's interface API reads this database and displays the interface status summary.
5. On a previously known interface changing between UP and DOWN, the monitor attempts email and Telegram notifications.

The interface monitor uses a separate database (`interfaces.db`) and does not read or write `optical.db`.

## 4. Main repository files

| Path | Purpose |
|---|---|
| `collectors/collector_<device>.py` | Polls optical sensors and writes readings |
| `discovery/discover_<device>.py` | Discovers sensors and thresholds; creates device JSON inventory |
| `data/<device>-discovery.json` | Runtime discovery inventory (not committed) |
| `monitoring/interface_monitor.py` | Polls physical interface status for configured devices |
| `dashboard/dashboard.py` | Dashboard server, optical device list, tabs and API endpoints |
| `dashboard/templates/index.html` | Template file, if used by the deployed dashboard version |
| `alerts/email_alert_worker.py` | Evaluates optical thresholds and sends configured notifications |
| `alerts/send_initial_alerts.py` | Controlled initial-notification utility; review its safeguards before use |
| `requirements.txt` | Python dependency note |
| `.gitignore` | Excludes secrets and runtime data |

The reviewed dashboard source currently embeds its HTML in `dashboard/dashboard.py`; do not assume that editing `dashboard/templates/index.html` changes the live page unless the deployed code actually loads that template.

## 5. Add a new device — step by step

Adding a device is a coordinated configuration task. First decide which functions the device supports: optical monitoring, interface monitoring, dashboard display and alerts. A device can be added to one function without being fully enabled in the others.

### Step 1 — Confirm SNMP and vendor support

Collect the device's:
- Display name and unique lowercase device ID (use hyphens).
- Management IP address.
- Vendor and model.
- SNMP version, community/credentials and access restrictions.
- Optical sensor OIDs and threshold support, if optical monitoring is required.
- Interface-name format and standard interface OIDs, if interface monitoring is required.

From the monitoring server, test basic reachability and SNMP access using the correct private configuration directory. Example (replace values; do not put a real community string in a command or commit it):

```bash
snmpget -v2c -t 3 -r 1 -On -c '<COMMUNITY>' <DEVICE_IP> 1.3.6.1.2.1.1.1.0
```

Prefer the protected Net-SNMP configuration directory used by the application rather than exposing credentials in shell history. A successful system-description query confirms basic SNMP access only; it does not prove that optical sensor OIDs are supported.

**Vendor compatibility gate:** The current optical discovery/collector examples use Cisco ENTITY-SENSOR-MIB OIDs. Do not copy them unchanged for a vendor that exposes optical diagnostics through different MIBs. First identify and test the correct vendor OIDs, units, scaling and thresholds. Likewise, update the interface-name filter for non-Cisco naming conventions before expecting those interfaces to be collected.

### Step 2 — Create a private SNMP configuration directory

Create a separate directory for the new device under the application root, for example:

```bash
mkdir -p /opt/nexus-optical-monitor/snmpconf-<device-id>
chmod 700 /opt/nexus-optical-monitor/snmpconf-<device-id>
vi /opt/nexus-optical-monitor/snmpconf-<device-id>/snmp.conf
chmod 600 /opt/nexus-optical-monitor/snmpconf-<device-id>/snmp.conf
```

Use the Net-SNMP configuration syntax already used by the working device directories. Keep this file private and out of Git.

### Step 3 — Create the optical discovery script (if optical monitoring is supported)

1. Copy the closest compatible script from `discovery/`.
2. Rename it to `discover_<device-id>.py`.
3. Update the device IP, display name, SNMP configuration path and output JSON path.
4. Confirm the OIDs, sensor filtering, type mapping, scaling and threshold parsing are valid for this vendor/model.
5. Ensure the output file is unique, for example `/opt/nexus-optical-monitor/data/<device-id>-discovery.json`.
6. Run discovery and inspect the JSON. Confirm that sensor indexes, names, types, units, values and thresholds are correct.

Do not overwrite another device's inventory. Back up any existing inventory before replacing it.

### Step 4 — Create the optical collector (if optical monitoring is supported)

1. Copy the closest compatible file from `collectors/`.
2. Rename it to `collector_<device-id>.py`.
3. Set `DEVICE`, `DEVICE_NAME`, `SNMP_CONFIG`, `INVENTORY`, `POLL_INTERVAL` and a unique `PREFIX`.
4. Verify the OID layout and raw-value conversion against the device's MIB documentation and live SNMP output.
5. Confirm the collector writes to the shared `data/optical.db` schema and that the sensor prefix is unique.

The reviewed per-device collectors support:
- `--check`: poll SNMP and validate inventory without writing readings.
- `--once`: collect and save one batch, then exit.
- No argument: continuous polling.

Example:

```bash
/opt/nexus-optical-monitor/venv/bin/python \
  /opt/nexus-optical-monitor/collectors/collector_<device-id>.py --check

/opt/nexus-optical-monitor/venv/bin/python \
  /opt/nexus-optical-monitor/collectors/collector_<device-id>.py --once
```

Only start the continuous collector after both tests succeed.

### Step 5 — Register the device in the dashboard

In `dashboard/dashboard.py`:
1. Add a unique entry to the `DEVICES` dictionary: device ID, display name, management IP, sensor-index prefix and SNMP configuration path.
2. Add a matching device tab/button in the embedded HTML.
3. Ensure the tab passes the exact device ID used in `DEVICES`.
4. Check any default selected-device value and API defaults.
5. Confirm the dashboard's database query can match the new sensor prefix.

If the page is embedded in the Python file, make the UI change there. Update a separate template only if the running application actually loads it.

### Step 6 — Register interface monitoring (if required)

In `monitoring/interface_monitor.py`, add the new device to the `DEVICES` dictionary with:
- A unique key/device ID.
- Management IP.
- Its private `snmpconf` directory.

Then confirm that the interface OIDs are supported and the `PHYSICAL_IFACE` expression matches the device's actual physical port names. If not, extend the parser/filter carefully so it includes the intended physical ports and excludes VLAN, management and logical interfaces. The current implementation polls `ifName`, `ifAlias` and `ifOperStatus`.

Run a one-cycle test:

```bash
/opt/nexus-optical-monitor/venv/bin/python \
  /opt/nexus-optical-monitor/monitoring/interface_monitor.py --once
```

Check the log and `data/interfaces.db` for the new device's poll status and expected physical interfaces.

### Step 7 — Register alert metadata (if optical alerts are required)

The optical alert worker joins `optical.db` to `data/device_inventory.db` through `sensor_device_map` and `devices`. Add the new device metadata and map every prefixed sensor index to the correct device ID using the deployment's established database-maintenance procedure.

Confirm:
- The device is enabled.
- Vendor, model, display name and management IP are correct.
- Every new sensor index maps to exactly the intended device.
- Threshold data is present and valid.
- Email/Telegram configuration is already available and protected.

Run the worker in read-only check mode first:

```bash
/opt/nexus-optical-monitor/venv/bin/python \
  /opt/nexus-optical-monitor/alerts/email_alert_worker.py --check
```

Do not edit the alert worker's global classification rules for a device-specific exception without reviewing the impact on all monitored devices.

### Step 8 — Add/start the device's process and verify

If optical collection is managed by systemd, create a separate service unit for the new collector by following an existing working unit. Use the correct virtual-environment interpreter, script path, working directory, restart policy and log destination. The service unit files are deployment-specific and are not included in this repository.

Reload systemd and start the new service using the actual unit name. Then verify:
- Discovery completed and the JSON inventory is non-empty.
- Collector `--check` succeeds.
- Collector `--once` writes readings for the new prefixed sensor indexes.
- Continuous collector logs show successful polling.
- Dashboard tab shows the correct device and fresh readings.
- Interface monitor reports a successful poll and the expected physical ports.
- Alert worker sees the device and sensors; use check mode before enabling notifications.

### Step 9 — Document and commit

Update the monitored-device list in this README and any operator inventory. Review the diff to ensure no SNMP credentials, private IP inventory that should remain confidential, databases, logs or tokens are staged.

```bash
git status
git diff
git add README.md collectors/ discovery/ dashboard/ monitoring/
git commit -m "Add <device-name> monitoring"
git push origin main
```

Only add files that are intended for the public repository. Never add private `snmp.conf` files, runtime JSON inventories, SQLite databases, credentials or service secrets.

## 6. Normal operation and troubleshooting

### Useful checks

```bash
# Check application files and repository changes
git status

# Test SNMP system description (replace target and credentials safely)
snmpget -v2c -t 3 -r 1 -On <DEVICE_IP> 1.3.6.1.2.1.1.1.0

# Inspect runtime data files
ls -lh /opt/nexus-optical-monitor/data/

# Inspect available service names before using systemctl
systemctl list-units --type=service | grep -i -E 'nexus|optical|interface'

# Follow a known service's log (replace with the real unit name)
journalctl -u <service-name> -f
```

### Common symptoms

| Symptom | First checks |
|---|---|
| SNMP timeout | IP routing, ACL/firewall, SNMP version/community, device SNMP agent and correct config directory |
| Discovery returns no sensors | Vendor OIDs, sensor naming/filter, optical module support and SNMP walk output |
| Collector reports missing inventory | Discovery output path and collector `INVENTORY` path must match |
| Readings collide or appear under the wrong device | Unique sensor `PREFIX`, device ID and alert sensor mapping |
| Device tab is missing | Dashboard `DEVICES` entry, HTML tab and matching device ID |
| Interface list is empty | Interface OIDs, interface-name filter and device-specific port naming |
| Interface poll shows ERROR | SNMP credentials, OID access, parser output and `interfaces.db` permissions |
| Dashboard shows stale data | Collector process, last successful poll, database path and dashboard logs |
| No optical alert | Fresh reading, threshold notification settings, sensor-to-device mapping, worker state and notification configuration |

A failed interface poll preserves the last-known interface states; check the device poll status and error log rather than assuming the displayed state is current.

## 7. Deployment and security

The current production deployment path is:

`/opt/nexus-optical-monitor`

The reviewed code uses Python 3.8 or later and Net-SNMP command-line utilities (`snmpwalk`, `snmpbulkwalk`, `snmpget`). SQLite and the remaining application components use the Python standard library. See `requirements.txt`.

Key runtime paths:
- Optical database: `/opt/nexus-optical-monitor/data/optical.db`
- Interface database: `/opt/nexus-optical-monitor/data/interfaces.db`
- Alert device mapping database: `/opt/nexus-optical-monitor/data/device_inventory.db`
- Telegram configuration: `/etc/nexus-optical-monitor/telegram.conf`
- Dashboard bind address: `127.0.0.1:8088`

Access the dashboard through an SSH tunnel or an authenticated reverse proxy. Do not expose it directly to the public internet.

Never commit:
- SNMP configuration files or community strings.
- Telegram bot tokens, email credentials or other secrets.
- Private keys/certificates.
- Production discovery inventories or infrastructure data.
- SQLite databases, logs, backups or temporary files.

Back up the relevant databases and device inventory before making production changes. Make one device change at a time and retain a rollback copy of every modified configuration file.

## 8. Current implementation limitations

- The optical OID/parser examples are Cisco ENTITY-SENSOR-MIB oriented; other vendors need validated vendor-specific support.
- Physical interface selection currently matches Cisco-style `Ethernet<slot>/<port>` names only.
- Administrative interface status is not currently polled.
- Dashboard HTML is embedded in `dashboard/dashboard.py` in the reviewed source.
- Production service unit files, private SNMP configuration and runtime database setup are deployment-specific and are not included in this public repository.

This README describes the reviewed repository implementation. Always compare it with the running production files and service configuration before applying a change.
