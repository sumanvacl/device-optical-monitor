# Network Device Optical & Interface Monitoring System

A Python-based network monitoring application for optical transceiver sensors and physical network interface status across multiple network devices.

## Features

### Optical Monitoring
- Device-specific optical data collectors.
- Device discovery scripts.
- Optical sensor data collection and processing.
- Threshold-based monitoring and classification.
- Web dashboard.
- Email alert workers.

### Interface Monitoring
- SNMP-based physical interface polling.
- Interface name and description collection.
- Operational status monitoring.
- SQLite-based interface information storage.
- Separate interface monitoring process.

The current implementation collects `ifOperStatus`. Administrative status (`ifAdminStatus`) is not currently implemented.

### Dashboard
- Python HTTP server.
- Embedded HTML, CSS and JavaScript.
- Seven monitored network devices.
- JSON-based dashboard endpoints.
- Default listening address: `127.0.0.1:8088`.

## Monitored Devices

- Backbone-Core-1-Cisco-Nexus-3k
- Backbone-Core-2-Cisco-Nexus-3k
- Backbone-Core-3-Cisco-Nexus9K-100G
- Backbone-Core-Huawei-100G
- Core-Upstream-Cisco-Nexus-9k-100G
- Panthapath-Core-Cisco-Nexus9K-100G
- Backbone-Core-MikroTik-CRS-317

Device IP addresses and SNMP credentials are deployment-specific and excluded from this repository.

## Technology

- Python 3.8 or later
- Linux
- Net-SNMP command-line utilities
- SQLite
- Python standard library
- HTML, CSS and JavaScript
- SNMP

No third-party pip dependencies have been identified in the reviewed source files.

## Repository Structure

- `alerts/` — email alert workers
- `collectors/` — optical data collectors
- `dashboard/` — web dashboard
- `discovery/` — device discovery scripts
- `monitoring/` — interface monitoring

## Deployment Requirements

The current production deployment uses:

`/opt/nexus-optical-monitor`

Some source files contain absolute paths referring to this directory. Review these paths before deploying elsewhere.

Requirements:

1. Linux environment.
2. Python 3.8 or later.
3. Net-SNMP command-line utilities.
4. SNMP connectivity to monitored devices.
5. Device-specific SNMP configuration.
6. Runtime data directories and discovery inventory files.
7. Appropriate filesystem permissions.

## SNMP Configuration

Collectors and discovery scripts expect device-specific directories containing `snmp.conf`.

These files may contain SNMP community strings. Never commit production SNMP configuration files to GitHub.

## Telegram Configuration

Alert workers reference:

`/etc/nexus-optical-monitor/telegram.conf`

Keep Telegram bot tokens and other credentials outside the repository.

## Runtime Data

SQLite databases and discovery inventory files are deployment-specific runtime data. Do not commit them.

## Dashboard Access

The dashboard listens on `127.0.0.1:8088`.

Use a secured access method such as an SSH tunnel or authenticated reverse proxy. Do not expose the dashboard publicly without appropriate security controls.

## Security

Never commit:

- SNMP community strings.
- Telegram bot tokens.
- Email credentials.
- Private keys or certificates.
- `.htpasswd` files.
- Production infrastructure inventories.
- Runtime databases.
- Logs and backups.

Review all files before committing or publishing.

## Validation

At the time of repository preparation:

- 16 Python source files were compared against production.
- All 16 corresponding files were identical.
- All 16 Python files passed a syntax check.

These checks do not replace testing in the actual deployment environment.

## Project Status

This repository contains the reviewed source code for the existing optical and interface monitoring deployment.

Production credentials, SNMP configuration, runtime databases, discovery inventories, logs and service configuration are intentionally excluded.
