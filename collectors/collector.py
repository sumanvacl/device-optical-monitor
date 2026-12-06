#!/usr/bin/env python3

import json
import os
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/opt/nexus-optical-monitor")
DATA = ROOT / "data"
DB = DATA / "optical.db"
INVENTORY = DATA / "discovery.json"

DEVICE = "172.28.28.3"
POLL_INTERVAL = 60
SNMP_CONFIG = ROOT / "snmpconf"

VALUE_OID = "1.3.6.1.4.1.9.9.91.1.1.1.1"

def connect_db():
    con = sqlite3.connect(str(DB))
    con.execute("""
        CREATE TABLE IF NOT EXISTS sensors (
            sensor_index TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sensor_type TEXT,
            unit TEXT,
            thresholds TEXT
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sensor_index TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            raw_value INTEGER,
            value REAL,
            sensor_status TEXT,
            FOREIGN KEY(sensor_index) REFERENCES sensors(sensor_index)
        )
    """)
    con.execute("""
        CREATE INDEX IF NOT EXISTS idx_readings_sensor_time
        ON readings(sensor_index, timestamp)
    """)
    con.commit()
    return con

def load_inventory():
    with open(INVENTORY) as f:
        return json.load(f)

def initialize_sensors(con, inventory):
    for index, sensor in inventory.items():
        con.execute("""
            INSERT OR REPLACE INTO sensors
            (sensor_index, name, sensor_type, unit, thresholds)
            VALUES (?, ?, ?, ?, ?)
        """, (
            index,
            sensor["name"],
            sensor["type"],
            sensor["type"],
            json.dumps(sensor["thresholds"])
        ))
    con.commit()

def walk_column(col):
    oid = VALUE_OID + "." + str(col)

    env = os.environ.copy()
    env["SNMPCONFPATH"] = str(SNMP_CONFIG)

    cmd = [
        "snmpbulkwalk",
        "-v2c",
        "-t", "5",
        "-r", "1",
        "-Cr5",
        "-On",
        DEVICE,
        oid
    ]

    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        env=env,
        timeout=120
    )

    if result.returncode != 0 or "Timeout:" in result.stdout:
        raise RuntimeError(
            "SNMP column %d failed: %s %s" %
            (col, result.stdout.strip(), result.stderr.strip())
        )

    values = {}

    for line in result.stdout.splitlines():
        match = re.match(
            r"\.?[\d.]+\.(\d+)\s*=\s*(?:INTEGER|Gauge32|Counter32):\s*(-?\d+)",
            line.strip()
        )
        if match:
            values[match.group(1)] = int(match.group(2))

    if not values:
        raise RuntimeError("No sensor values returned for column %d" % col)

    return values

def convert(raw, scale, precision):
    exponents = {
        1: -24, 2: -21, 3: -18, 4: -15,
        5: -12, 6: -9, 7: -6, 8: -3,
        9: 0, 10: 3, 11: 6, 12: 9,
        13: 12, 14: 15, 15: 18, 16: 21, 17: 24
    }
    if scale not in exponents:
        return None
    return raw * (10 ** (exponents[scale] - precision))

def poll(con, inventory):
    columns = {}
    for col in range(1, 6):
        columns[col] = walk_column(col)

    now = datetime.now(timezone.utc).isoformat()

    count = 0
    for index, sensor in inventory.items():
        raw = columns[4].get(index)
        scale = columns[2].get(index)
        precision = columns[3].get(index)
        status = columns[5].get(index)

        if raw is None or scale is None or precision is None:
            continue

        value = convert(raw, scale, precision)

        con.execute("""
            INSERT INTO readings
            (sensor_index, timestamp, raw_value, value, sensor_status)
            VALUES (?, ?, ?, ?, ?)
        """, (
            index, now, raw, value, str(status)
        ))
        count += 1

    con.commit()
    print(
        "%s | polled %d sensors" %
        (now, count),
        flush=True
    )

def main():
    DATA.mkdir(parents=True, exist_ok=True)

    if not INVENTORY.exists():
        raise SystemExit("Discovery inventory missing: " + str(INVENTORY))

    inventory = load_inventory()
    con = connect_db()
    initialize_sensors(con, inventory)

    print("Nexus optical collector starting", flush=True)
    print("Device:", DEVICE, flush=True)
    print("Sensors:", len(inventory), flush=True)
    print("Interval:", POLL_INTERVAL, "seconds", flush=True)

    while True:
        started = time.time()
        try:
            poll(con, inventory)
        except Exception as exc:
            print(
                datetime.now(timezone.utc).isoformat(),
                "POLL ERROR:",
                str(exc),
                flush=True
            )

        elapsed = time.time() - started
        time.sleep(max(1, POLL_INTERVAL - elapsed))

if __name__ == "__main__":
    main()
