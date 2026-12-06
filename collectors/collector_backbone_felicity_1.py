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
INVENTORY = DATA / "backbone-felicity-1-discovery.json"
SNMP_CONFIG = ROOT / "snmpconf-backbone-felicity-1"

DEVICE = "172.28.28.100"
DEVICE_NAME = "Backbone-Felicity-1"

VALUE_OID = "1.3.6.1.4.1.9.9.91.1.1.1.1"
POLL_INTERVAL = 60
PREFIX = "backbone-felicity-1:"

SCALE_EXPONENTS = {
    1: -24, 2: -21, 3: -18, 4: -15,
    5: -12, 6: -9, 7: -6, 8: -3,
    9: 0, 10: 3, 11: 6, 12: 9,
    13: 12, 14: 15, 15: 18, 16: 21, 17: 24
}

SENSOR_STATUSES = {
    1: "ok",
    2: "unavailable",
    3: "nonoperational"
}


def log(message):
    print("[%s] %s" % (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        message
    ), flush=True)


def load_inventory():
    if not INVENTORY.is_file():
        raise RuntimeError("Inventory file not found: %s" % INVENTORY)

    with open(INVENTORY, "r") as f:
        inventory = json.load(f)

    if not inventory:
        raise RuntimeError("Inventory is empty")

    for index, sensor in inventory.items():
        if not index.isdigit():
            raise RuntimeError("Invalid sensor index: %s" % index)
        if sensor.get("index") != index:
            raise RuntimeError("Inventory index mismatch: %s" % index)

    return inventory


def parse_integer(raw):
    match = re.search(r":\s*(-?\d+)\s*$", raw)
    if not match:
        raise ValueError("Not an integer SNMP response: %s" % raw)
    return int(match.group(1))


def walk_column(column):
    oid = VALUE_OID + "." + str(column)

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
        timeout=180
    )

    if result.returncode != 0:
        raise RuntimeError(
            "SNMP column %d failed: %s" %
            (column, result.stderr.strip() or result.stdout.strip())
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

        # Ignore malformed or unexpected OID suffixes.
        if not index.isdigit():
            continue

        try:
            values[index] = parse_integer(raw)
        except ValueError:
            continue

    return values


def collect_snmp(inventory):
    columns = {}

    for column in range(1, 6):
        log("Polling %s column %d" % (DEVICE_NAME, column))
        columns[column] = walk_column(column)

    records = []
    missing = 0

    for index, sensor in inventory.items():
        required = [
            columns[1].get(index),
            columns[2].get(index),
            columns[3].get(index),
            columns[4].get(index),
            columns[5].get(index)
        ]

        if any(value is None for value in required):
            missing += 1
            continue

        sensor_type, scale, precision, raw_value, status_id = required

        exponent = SCALE_EXPONENTS.get(scale)
        if exponent is None:
            missing += 1
            continue

        value = raw_value * (10.0 ** (exponent - precision))
        status = SENSOR_STATUSES.get(status_id, "unknown")

        records.append({
            "index": index,
            "sensor": sensor,
            "raw_value": raw_value,
            "value": value,
            "status": status
        })

    if not records:
        raise RuntimeError("No complete sensor readings received")

    log(
        "SNMP result: %d/%d sensors ready; %d incomplete" %
        (len(records), len(inventory), missing)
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
                    "Unexpected database schema for table %s" % table
                )

        log("Database schema verified (read-only check)")
    finally:
        connection.close()


def save_records(inventory, records):
    connection = sqlite3.connect(str(DB), timeout=30)

    try:
        connection.execute("PRAGMA busy_timeout=30000")

        timestamp = datetime.now().isoformat()
        sensor_inserted = 0
        reading_inserted = 0

        for record in records:
            index = record["index"]
            sensor = record["sensor"]
            db_index = PREFIX + index

            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO sensors
                (sensor_index, name, sensor_type, unit, thresholds)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    db_index,
                    sensor["name"],
                    sensor.get("type", "unknown"),
                    sensor.get("type", "unknown"),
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

            reading_inserted += 1

        connection.commit()

        log(
            "Database commit successful: %d new sensor definitions, "
            "%d readings" % (sensor_inserted, reading_inserted)
        )

    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(
        description="Independent Backbone-Felicity-1 optical sensor collector"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Test SNMP and inventory without database writes"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Collect and save one polling batch"
    )
    args = parser.parse_args()

    if not SNMP_CONFIG.is_dir():
        raise RuntimeError("SNMP configuration directory missing")

    if not (SNMP_CONFIG / "snmp.conf").is_file():
        raise RuntimeError("SNMP configuration file missing")

    inventory = load_inventory()
    log("%s: loaded %d inventory sensors" %
        (DEVICE_NAME, len(inventory)))

     

    if args.check:
        records = collect_snmp(inventory)
        log("CHECK COMPLETE: no database writes were performed")
        return

    check_database()

    if args.once:
        records = collect_snmp(inventory)
        save_records(inventory, records)
        log("ONE-TIME COLLECTION COMPLETE")
        return

    log("Starting continuous collection; interval=%d seconds" %
        POLL_INTERVAL)

    while True:
        started = time.time()

        try:
            records = collect_snmp(inventory)
            save_records(inventory, records)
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
