#!/usr/bin/env python3
import os
import re
import ast
import json
import subprocess
import tempfile
from pathlib import Path

DEVICE = "172.28.28.2"
DEVICE_NAME = "Backbone-Core-2"

ROOT = Path("/opt/nexus-optical-monitor")
SNMP_CONFIG = ROOT / "snmpconf"
OUTPUT = ROOT / "data" / "backbone-core-2-discovery.json"

VALUE_ROOT = "1.3.6.1.4.1.9.9.91.1.1.1.1"
NAME_ROOT = "1.3.6.1.2.1.47.1.1.1.1.2"

TYPE_NAMES = {
    1: "other", 2: "unknown", 3: "voltsAC",
    4: "voltsDC", 5: "amperes", 6: "watts",
    7: "hertz", 8: "celsius", 9: "percentRH",
    10: "rpm", 11: "cmm", 12: "truthvalue",
    13: "specialEnum", 14: "dBm", 15: "dB",
    16: "meters"
}

SCALE_EXPONENTS = {
    1: -24, 2: -21, 3: -18, 4: -15,
    5: -12, 6: -9, 7: -6, 8: -3,
    9: 0, 10: 3, 11: 6, 12: 9,
    13: 12, 14: 15, 15: 18, 16: 21, 17: 24
}

STATUSES = {1: "ok", 2: "unavailable", 3: "nonoperational"}


def walk(oid):
    env = os.environ.copy()
    env["SNMPCONFPATH"] = str(SNMP_CONFIG)

    command = [
        "snmpbulkwalk", "-v2c", "-t", "5", "-r", "1",
        "-Cr10", "-On", DEVICE, oid
    ]

    result = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, env=env, timeout=180
    )

    if result.returncode != 0:
        raise RuntimeError(
            "SNMP walk failed for %s: %s" %
            (oid, result.stderr.strip() or result.stdout.strip())
        )

    records = {}
    for line in result.stdout.splitlines():
        if " = " not in line:
            continue

        full_oid, raw = line.split(" = ", 1)
        full_oid = full_oid.strip().lstrip(".")

        if full_oid.startswith(oid + "."):
            suffix = full_oid[len(oid) + 1:]
            if suffix.isdigit():
                records[suffix] = raw.strip()

    return records


def number(raw):
    match = re.search(r":\s*(-?\d+)\s*$", raw)
    if not match:
        raise ValueError("Not an integer SNMP value: " + raw)
    return int(match.group(1))


def string_value(raw):
    match = re.search(r':\s*("(?:[^"\\]|\\.)*")', raw)
    if match:
        try:
            return ast.literal_eval(match.group(1))
        except Exception:
            pass
    return raw.split(":", 1)[-1].strip().strip('"')


def convert(raw, scale, precision):
    exponent = SCALE_EXPONENTS.get(scale)
    if exponent is None:
        return None
    return raw * (10.0 ** (exponent - precision))


def main():
    if not SNMP_CONFIG.is_dir():
        raise RuntimeError("SNMP config directory missing")

    if not (SNMP_CONFIG / "snmp.conf").is_file():
        raise RuntimeError("snmp.conf missing")

    print("Discovering", DEVICE_NAME, DEVICE)

    names_raw = walk(NAME_ROOT)
    names = {
        index: string_value(raw)
        for index, raw in names_raw.items()
    }

    columns = {}
    for col in range(1, 6):
        print("Reading sensor value column", col)
        raw_records = walk(VALUE_ROOT + "." + str(col))
        columns[col] = {}

        for index, raw in raw_records.items():
            try:
                columns[col][index] = number(raw)
            except ValueError:
                continue

    sensors = {}

    for index, raw_value in columns[4].items():
        name = names.get(index, "")

        if "Transceiver" not in name or "Sensor" not in name:
            continue

        required = [
            columns[1].get(index),
            columns[2].get(index),
            columns[3].get(index),
            raw_value,
            columns[5].get(index)
        ]

        if any(value is None for value in required):
            raise RuntimeError(
                "Incomplete optical sensor data for index " + index
            )

        sensor_type, scale, precision, raw_value, status = required

        value = convert(raw_value, scale, precision)
        if value is None:
            raise RuntimeError("Unknown scale for sensor " + index)

        sensors[index] = {
            "index": index,
            "device": DEVICE_NAME,
            "device_ip": DEVICE,
            "name": name,
            "type_id": sensor_type,
            "type": TYPE_NAMES.get(sensor_type, "unknown"),
            "scale": scale,
            "precision": precision,
            "raw_value": raw_value,
            "value": value,
            "status_id": status,
            "status": STATUSES.get(status, "unknown"),
            "thresholds": {}
        }

    if len(sensors) != 135:
        raise RuntimeError(
            "Expected 135 optical sensors, found %d. "
            "Existing inventory was not changed." % len(sensors)
        )

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_name = tempfile.mkstemp(
        prefix="backbone-core-2-", suffix=".json",
        dir=str(OUTPUT.parent)
    )

    try:
        with os.fdopen(fd, "w") as f:
            json.dump(sensors, f, indent=2)
            f.write("\n")

        os.chmod(temp_name, 0o600)
        os.replace(temp_name, str(OUTPUT))
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

    type_counts = {}
    for sensor in sensors.values():
        kind = sensor["type"]
        type_counts[kind] = type_counts.get(kind, 0) + 1

    print("\nDISCOVERY COMPLETE")
    print("Device:", DEVICE_NAME, DEVICE)
    print("Optical sensors:", len(sensors))
    print("Sensor types:")
    for kind, count in sorted(type_counts.items()):
        print("  %-12s %d" % (kind, count))
    print("Thresholds: not provided by this device")
    print("Inventory:", OUTPUT)


if __name__ == "__main__":
    main()
