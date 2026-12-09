#!/usr/bin/env python3

import os
import sys
import re
import json
import time
import argparse
import sqlite3
import subprocess
from pathlib import Path
from datetime import datetime

ROOT = Path("/opt/nexus-optical-monitor")
DATA = ROOT / "data"
DB = DATA / "optical.db"
SNMP_CONFIG = ROOT / "snmpconf-backbone-core-crs-317-scl"

DEVICE = "172.28.29.10"
DEVICE_NAME = "Backbone-Core-CRS-317-SCL"

BASE_OID = "1.3.6.1.4.1.14988.1.1.19.1.1"
NAME_OID = BASE_OID + ".2"

POLL_INTERVAL = 60
PREFIX = "backbone-core-crs-317-scl:"

# column: (sensor label, sensor type, conversion divisor)
SENSOR_COLUMNS = {
    6: ("Temperature", "celsius", 1),
    7: ("Voltage", "voltsDC", 1000),
    8: ("TX Bias Current", "amperes", 1000),
    9: ("TX Optical Power", "dBm", 1000),
    10: ("RX Optical Power", "dBm", 1000)
}


def log(message):
    print("[%s] %s" % (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        message
    ), flush=True)


def snmp_walk(oid):
    env = os.environ.copy()
    env["SNMPCONFPATH"] = str(SNMP_CONFIG)

    command = [
        "snmpbulkwalk",
        "-v2c",
        "-t", "5",
        "-r", "1",
        "-Cr20",
        "-On",
        DEVICE,
        oid
    ]

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        env=env,
        timeout=60
    )

    if result.returncode != 0:
        raise RuntimeError(
            "SNMP walk failed for %s: %s" %
            (oid, result.stderr.strip() or result.stdout.strip())
        )

    values = {}

    for line in result.stdout.splitlines():
        if " = " not in line:
            continue

        full_oid, raw = line.split(" = ", 1)
        full_oid = full_oid.strip().lstrip(".")
        prefix = oid + "."

        if not full_oid.startswith(prefix):
            continue

        index = full_oid[len(prefix):]

        if not index.isdigit():
            continue

        values[index] = raw.strip()

    return values


def parse_integer(raw):
    match = re.search(r":\s*(-?\d+)\s*$", raw)

    if not match:
        raise ValueError("Invalid numeric SNMP value: %s" % raw)

    return int(match.group(1))


def parse_name(raw):
    if ":" not in raw:
        return raw.strip().strip('"')

    value = raw.split(":", 1)[1].strip()
    return value.strip('"')


def discover_interfaces():
    log("Discovering MikroTik optical interfaces")

    raw_names = snmp_walk(NAME_OID)
    interfaces = {}

    for index, raw_name in raw_names.items():
        name = parse_name(raw_name)

        if name.startswith("sfp-sfpplus"):
            interfaces[index] = name

    if not interfaces:
        raise RuntimeError("No MikroTik optical interfaces discovered")

    log("Discovered %d optical interfaces" % len(interfaces))

    for index, name in sorted(
        interfaces.items(), key=lambda item: int(item[0])
    ):
        log("Optical index %s: %s" % (index, name))

    return interfaces


def collect_snmp(interfaces):
    records = []
    missing = 0

    for column, definition in SENSOR_COLUMNS.items():
        log("Polling %s optical column %d" % (DEVICE_NAME, column))

        raw_values = snmp_walk(BASE_OID + "." + str(column))

        label, sensor_type, divisor = definition

        for index, interface in interfaces.items():
            raw = raw_values.get(index)

            if raw is None:
                missing += 1
                continue

            try:
                raw_value = parse_integer(raw)
            except ValueError:
                missing += 1
                continue

            value = float(raw_value) / divisor

            records.append({
                "index": "%s:%d" % (index, column),
                "sensor": {
                    "name": "%s %s Sensor" % (interface, label),
                    "type": sensor_type,
                    "thresholds": {}
                },
                "raw_value": raw_value,
                "value": value,
                "status": "ok"
            })

    if not records:
        raise RuntimeError("No optical sensor readings received")

    log(
        "Collection result: %d readings; %d missing" %
        (len(records), missing)
    )

    return records


def check_database():
    if not DB.is_file():
        raise RuntimeError("Database not found: %s" % DB)

    connection = sqlite3.connect(
        "file:" + str(DB) + "?mode=ro",
        uri=True,
        timeout=10
    )

    try:
        for table, required in (
            ("sensors", ("sensor_index", "name", "sensor_type",
                         "unit", "thresholds")),
            ("readings", ("sensor_index", "timestamp", "raw_value",
                          "value", "sensor_status"))
        ):
            rows = connection.execute(
                "PRAGMA table_info(%s)" % table
            ).fetchall()

            actual = set(row[1] for row in rows)

            if not set(required).issubset(actual):
                raise RuntimeError(
                    "Unexpected database schema: %s" % table
                )

        log("Database schema verified")

    finally:
        connection.close()


def save_records(records):
    connection = sqlite3.connect(str(DB), timeout=30)

    try:
        connection.execute("PRAGMA busy_timeout=30000")

        timestamp = datetime.now().isoformat()
        sensor_inserted = 0

        for record in records:
            sensor = record["sensor"]
            db_index = PREFIX + record["index"]

            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO sensors
                (sensor_index, name, sensor_type, unit, thresholds)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    db_index,
                    sensor["name"],
                    sensor["type"],
                    sensor["type"],
                    json.dumps(sensor.get("thresholds", {}))
                )
            )

            sensor_inserted += cursor.rowcount

            connection.execute(
                """
                INSERT INTO readings
                (sensor_index, timestamp, raw_value, value, sensor_status)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    db_index,
                    timestamp,
                    record["raw_value"],
                    record["value"],
                    record["status"]
                )
            )

        connection.commit()

        log(
            "Database commit successful: %d new sensors, %d readings" %
            (sensor_inserted, len(records))
        )

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(
        description="MikroTik CRS317 optical sensor collector"
    )

    parser.add_argument(
        "--check",
        action="store_true",
        help="Test SNMP without database writes"
    )

    parser.add_argument(
        "--once",
        action="store_true",
        help="Collect one batch and save it"
    )

    args = parser.parse_args()

    if not SNMP_CONFIG.is_dir():
        raise RuntimeError("SNMP configuration directory missing")

    if not (SNMP_CONFIG / "snmp.conf").is_file():
        raise RuntimeError("SNMP configuration file missing")

    check_database()
    interfaces = discover_interfaces()

    if args.check:
        records = collect_snmp(interfaces)
        log("CHECK COMPLETE: no database writes performed")
        return

    if args.once:
        records = collect_snmp(interfaces)
        save_records(records)
        log("ONE-TIME COLLECTION COMPLETE")
        return

    log("Starting collection; interval=%d seconds" % POLL_INTERVAL)

    while True:
        started = time.time()

        try:
            interfaces = discover_interfaces()
            records = collect_snmp(interfaces)
            save_records(records)

        except Exception as error:
            log("POLL ERROR: %s" % error)

        elapsed = time.time() - started
        time.sleep(max(1, POLL_INTERVAL - elapsed))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Stopped by operator")
        sys.exit(0)
    except Exception as error:
        log("FATAL ERROR: %s" % error)
        sys.exit(1)
