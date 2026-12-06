#!/usr/bin/env python3
import os
import re
import ast
import json
import subprocess
import tempfile
from pathlib import Path
from decimal import Decimal

DEVICE = "172.28.28.1"
DEVICE_NAME = "Backbone-Core-1"

ROOT = Path("/opt/nexus-optical-monitor")
SNMP_CONFIG = ROOT / "snmpconf-backbone-core-1"
OUTPUT = ROOT / "data" / "backbone-core-1-discovery.json"

VALUE_ROOT = "1.3.6.1.4.1.9.9.91.1.1.1.1"
NAME_ROOT = "1.3.6.1.2.1.47.1.1.1.1.2"
THRESHOLD_ROOT = "1.3.6.1.2.1.99.1.1.1.1"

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

SEVERITIES = {10: "minor", 20: "major"}
RELATIONS = {1: "lessThan", 3: "greaterThan"}
STATUSES = {1: "ok", 2: "unavailable", 3: "nonoperational"}

def walk(oid):
    env = os.environ.copy()
    env["SNMPCONFPATH"] = str(SNMP_CONFIG)

    cmd = [
        "snmpbulkwalk", "-v2c", "-t", "5", "-r", "1",
        "-Cr5", "-On", DEVICE, oid
    ]

    result = subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, env=env, timeout=180
    )

    if result.returncode != 0 and not result.stdout.strip():
        raise RuntimeError(
            "SNMP walk failed for OID %s: %s" %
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
    return float(Decimal(raw) * (Decimal(10) ** (exponent - precision)))

def threshold_label(severity, relation):
    if severity == 20 and relation == 3:
        return "high_alarm"
    if severity == 10 and relation == 3:
        return "high_warning"
    if severity == 20 and relation == 1:
        return "low_alarm"
    if severity == 10 and relation == 1:
        return "low_warning"
    return "unknown"

def main():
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

    print("Reading sensor thresholds")
    threshold_raw = walk(THRESHOLD_ROOT)
    thresholds = {}

    for suffix, raw in threshold_raw.items():
        parts = suffix.split(".")
        if len(parts) != 3:
            continue
        try:
            col, sensor_index, threshold_index = (
                int(parts[0]), parts[1], parts[2]
            )
            if col not in (2, 3, 4, 5, 6):
                continue
            value = number(raw)
        except (ValueError, IndexError):
            continue

        thresholds.setdefault(sensor_index, {})
        thresholds[sensor_index].setdefault(threshold_index, {})
        thresholds[sensor_index][threshold_index][col] = value

    sensors = {}

    for index, raw_value in columns[4].items():
        name = names.get(index, "Unknown entity")

        if "Transceiver" not in name or "Sensor" not in name:
            continue

        sensor_type = columns[1].get(index)
        scale = columns[2].get(index)
        precision = columns[3].get(index)
        status = columns[5].get(index)

        sensor_thresholds = {}

        for tid, fields in thresholds.get(index, {}).items():
            severity = fields.get(2)
            relation = fields.get(3)
            threshold_value_raw = fields.get(4)

            if threshold_value_raw is None:
                continue

            label = threshold_label(severity, relation)
            sensor_thresholds[label] = {
                "threshold_index": tid,
                "severity_id": severity,
                "severity": SEVERITIES.get(severity, "unknown"),
                "relation_id": relation,
                "relation": RELATIONS.get(relation, "unknown"),
                "raw_value": threshold_value_raw,
                "value": (
                    convert(threshold_value_raw, scale, precision)
                    if scale is not None and precision is not None
                    else None
                ),
                "evaluation_id": fields.get(5),
                "notification_id": fields.get(6)
            }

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
            "value": (
                convert(raw_value, scale, precision)
                if scale is not None and precision is not None
                else None
            ),
            "status_id": status,
            "status": STATUSES.get(status, "unknown"),
            "thresholds": sensor_thresholds
        }

    if not sensors:
        raise RuntimeError(
            "No transceiver sensors discovered. Existing inventory was not touched."
        )

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix="backbone-core-1-", suffix=".json",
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
    incomplete = 0
    for sensor in sensors.values():
        kind = sensor["type"]
        type_counts[kind] = type_counts.get(kind, 0) + 1
        if len(sensor["thresholds"]) != 4:
            incomplete += 1

    print("\nDISCOVERY COMPLETE")
    print("Device:", DEVICE_NAME, DEVICE)
    print("Transceiver sensors:", len(sensors))
    print("Sensor types:")
    for kind, count in sorted(type_counts.items()):
        print("  %-12s %d" % (kind, count))
    print("Sensors without four threshold entries:", incomplete)
    print("New inventory:", OUTPUT)

if __name__ == "__main__":
    main()
