#!/usr/bin/env python3
import re
import json
import ast
from pathlib import Path
from decimal import Decimal

TMP = Path("/tmp")
OUT = Path("/opt/nexus-optical-monitor/data/discovery.json")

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
SENSOR_STATUSES = {1: "ok", 2: "unavailable", 3: "nonoperational"}

def read_snmp_file(path):
    result = {}
    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if not line or "=" not in line:
                continue

            oid, value = line.split("=", 1)
            oid = oid.strip().lstrip(".")
            value = value.strip()

            result[oid] = value
    return result

def numeric_value(raw):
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
    return raw.split(":", 1)[-1].strip()

def load_sensor_column(col):
    path = TMP / ("nexus_sensor_col%d.snmp" % col)
    records = read_snmp_file(path)
    result = {}

    for oid, raw in records.items():
        index = oid.rsplit(".", 1)[-1]
        result[index] = numeric_value(raw)

    return result

def convert(raw, scale, precision):
    exponent = SCALE_EXPONENTS.get(scale)
    if exponent is None:
        return None

    value = Decimal(raw) * (Decimal(10) ** (exponent - precision))
    return float(value)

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
    # Read sensor values and metadata.
    sensor_cols = {
        col: load_sensor_column(col)
        for col in range(1, 6)
    }

    # Read ENTITY-MIB names.
    name_records = read_snmp_file(TMP / "nexus_sensor_names.snmp")
    names = {}

    for oid, raw in name_records.items():
        index = oid.rsplit(".", 1)[-1]
        names[index] = string_value(raw)

    # Read threshold table.
    threshold_records = read_snmp_file(TMP / "nexus_thresholds.snmp")
    thresholds = {}

    for oid, raw in threshold_records.items():
        parts = oid.split(".")
        if len(parts) < 2:
            continue

        col = int(parts[-3])
        sensor_index = parts[-2]
        threshold_index = parts[-1]

        if col not in (2, 3, 4, 5, 6):
            continue

        thresholds.setdefault(sensor_index, {})
        thresholds[sensor_index].setdefault(threshold_index, {})
        thresholds[sensor_index][threshold_index][col] = numeric_value(raw)

    sensors = {}

    for index, raw_value in sensor_cols[4].items():
        sensor_type = sensor_cols[1].get(index)
        scale = sensor_cols[2].get(index)
        precision = sensor_cols[3].get(index)
        status = sensor_cols[5].get(index)

        name = names.get(index, "Unknown entity")

        if "Transceiver" not in name or "Sensor" not in name:
            continue

        sensor = {
            "index": index,
            "name": name,
            "type_id": sensor_type,
            "type": TYPE_NAMES.get(sensor_type, "unknown"),
            "scale": scale,
            "precision": precision,
            "raw_value": raw_value,
            "value": convert(raw_value, scale, precision)
                     if scale is not None and precision is not None
                     else None,
            "status_id": status,
            "status": SENSOR_STATUSES.get(status, "unknown"),
            "thresholds": {}
        }

        for tid, fields in thresholds.get(index, {}).items():
            severity = fields.get(2)
            relation = fields.get(3)
            threshold_raw = fields.get(4)

            if threshold_raw is None:
                continue

            label = threshold_label(severity, relation)
            threshold_value = convert(
                threshold_raw, scale, precision
            ) if scale is not None and precision is not None else None

            sensor["thresholds"][label] = {
                "threshold_index": tid,
                "severity_id": severity,
                "severity": SEVERITIES.get(severity, "unknown"),
                "relation_id": relation,
                "relation": RELATIONS.get(relation, "unknown"),
                "raw_value": threshold_raw,
                "value": threshold_value,
                "evaluation_id": fields.get(5),
                "notification_id": fields.get(6)
            }

        sensors[index] = sensor

    OUT.parent.mkdir(parents=True, exist_ok=True)

    with open(OUT, "w") as f:
        json.dump(sensors, f, indent=2)

    # Summary
    type_counts = {}
    incomplete = []

    for sensor in sensors.values():
        kind = sensor["type"]
        type_counts[kind] = type_counts.get(kind, 0) + 1

        if len(sensor["thresholds"]) != 4:
            incomplete.append(sensor["name"])

    print("\nNEXUS OPTICAL SENSOR DISCOVERY")
    print("--------------------------------")
    print("Transceiver sensor count:", len(sensors))
    print("Sensor types:")

    for kind, count in sorted(type_counts.items()):
        print("  %-12s %d" % (kind, count))

    print("Sensors without four threshold entries:", len(incomplete))

    if incomplete:
        for name in incomplete[:15]:
            print("  INCOMPLETE:", name)

    print("\nFirst 25 transceiver sensors:")

    for sensor in list(sensors.values())[:25]:
        print(
            "%-55s %-10s value=%s status=%s thresholds=%d" % (
                sensor["name"],
                sensor["type"],
                sensor["value"],
                sensor["status"],
                len(sensor["thresholds"])
            )
        )

    print("\nJSON inventory:", OUT)

if __name__ == "__main__":
    main()
