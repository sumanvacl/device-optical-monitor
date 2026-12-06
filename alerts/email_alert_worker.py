#!/opt/python38/bin/python3.8
import argparse
import json
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
from pathlib import Path

ROOT = Path("/opt/nexus-optical-monitor")
DB = ROOT / "data/optical.db"
STATE_DB = ROOT / "data/email_alert_state.db"
INVENTORY_DB = ROOT / "data/device_inventory.db"

SENDER = "alert@stargatecommunications.com"
RECIPIENT = "noc@stargatecommunications.com"

POLL_INTERVAL = 60
MAX_AGE_SECONDS = 180


ALERT_STATES = {
    "HIGH_WARNING": "WARNING",
    "LOW_WARNING": "WARNING",
    "HIGH_ALARM": "CRITICAL",
    "LOW_ALARM": "CRITICAL",
}


def classify(name, value, status, thresholds, device):
    if str(status).strip().lower() not in ("1", "ok"):
        return "SENSOR_UNAVAILABLE"

    if (device == "backbone-core-3-100g" and
            name == "Ethernet1/4 Lane 1 Transceiver Receive Power Sensor"):
        return "NOT_AVAILABLE"

    if value is None:
        return "NOT_AVAILABLE"

    checks = [
        ("high_alarm", "HIGH_ALARM", lambda v, x: v > x),
        ("low_alarm", "LOW_ALARM", lambda v, x: v < x),
        ("high_warning", "HIGH_WARNING", lambda v, x: v > x),
        ("low_warning", "LOW_WARNING", lambda v, x: v < x),
    ]

    for key, state, compare in checks:
        threshold = thresholds.get(key)
        if not threshold or threshold.get("notification_id") != 1:
            continue
        limit = threshold.get("value")
        if limit is not None and compare(value, limit):
            return state

    return "NORMAL"


def get_latest_sensors():
    con = sqlite3.connect(
        "file:" + str(DB) + "?mode=ro", uri=True, timeout=15
    )
    con.row_factory = sqlite3.Row

    try:
        inventory_uri = "file:" + str(INVENTORY_DB) + "?mode=ro"
        con.execute("ATTACH DATABASE ? AS inv", (inventory_uri,))

        return con.execute("""
            SELECT s.sensor_index, s.name, s.sensor_type, s.unit,
                   s.thresholds, r.value, r.sensor_status, r.timestamp,
                   d.device_id, d.device_name, d.vendor, d.model,
                   d.management_ip
            FROM sensors s
            JOIN readings r ON r.sensor_index = s.sensor_index
            JOIN inv.sensor_device_map m
              ON m.sensor_index = s.sensor_index
            JOIN inv.devices d
              ON d.device_id = m.device_id AND d.enabled = 1
            WHERE r.id = (
                SELECT MAX(id)
                FROM readings
                WHERE sensor_index = s.sensor_index
            )
            ORDER BY d.device_name, s.name
        """).fetchall()
    finally:
        con.close()



def reading_is_fresh(timestamp):
    try:
        ts = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        # Naive timestamps in optical.db are written in server local time.
        if ts.tzinfo is None:
            ts = ts.astimezone()
        ts = ts.astimezone(timezone.utc)
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        return 0 <= age <= MAX_AGE_SECONDS
    except (ValueError, TypeError, AttributeError, OverflowError):
        return False


def get_state_connection():
    con = sqlite3.connect(STATE_DB, timeout=15)
    con.execute("""
        CREATE TABLE IF NOT EXISTS alert_state (
            sensor_index TEXT PRIMARY KEY,
            last_state TEXT NOT NULL,
            stale INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
    """)
    con.commit()
    return con


def get_threshold_text(row, state):
    keys = {
        "HIGH_WARNING": "high_warning",
        "LOW_WARNING": "low_warning",
        "HIGH_ALARM": "high_alarm",
        "LOW_ALARM": "low_alarm",
    }
    try:
        thresholds = json.loads(row["thresholds"] or "{}")
        item = thresholds.get(keys.get(state, ""), {})
        value = item.get("value") if item else None
        if value is not None:
            return str(value) + " " + str(row["unit"] or "")
    except (ValueError, TypeError, AttributeError):
        pass
    return "Not available"


def format_dhaka_time(timestamp):
    try:
        dt = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return dt.astimezone(
            timezone(timedelta(hours=6))
        ).strftime("%Y-%m-%d %H:%M:%S %z")
    except (ValueError, TypeError, AttributeError, OverflowError):
        return str(timestamp)


def event_details(row, old_state, new_state):
    severity = ALERT_STATES.get(new_state, "RECOVERY")
    threshold_state = new_state if new_state in ALERT_STATES else old_state
    return severity, get_threshold_text(row, threshold_state), format_dhaka_time(
        row["timestamp"]
    )


def send_email(row, old_state, new_state):
    severity, threshold, reading_time = event_details(
        row, old_state, new_state
    )

    msg = EmailMessage()
    msg["From"] = "Device Monitor <" + SENDER + ">"
    msg["To"] = RECIPIENT
    msg["Subject"] = severity + " optical alert: " + str(row["device_name"])

    msg.set_content(
        "OPTICAL SENSOR NOTIFICATION\n"
        "===========================\n\n"
        "Device: " + str(row["device_name"]) + "\n"
        "Device ID: " + str(row["device_id"]) + "\n"
        "Vendor: " + str(row["vendor"]) + "\n"
        "Model: " + str(row["model"]) + "\n"
        "Device IP: " + str(row["management_ip"]) + "\n"
        "Sensor / Interface: " + str(row["name"]) + "\n"
        "Sensor Type: " + str(row["sensor_type"] or "Not available") + "\n"
        "Description: Not provided by the optical sensor database\n"
        "Severity: " + severity + "\n"
        "Previous State: " + str(old_state) + "\n"
        "Current State: " + str(new_state) + "\n"
        "Measured Value: " + str(row["value"]) + " "
            + str(row["unit"] or "") + "\n"
        "Threshold: " + threshold + "\n"
        "Sensor Index: " + str(row["sensor_index"]) + "\n"
        "Reading Time (Dhaka): " + reading_time + "\n\n"
        "Stargate Nexus Optical Monitor\n"
    )

    result = subprocess.run(
        ["/usr/sbin/sendmail", "-f", SENDER, RECIPIENT],
        input=msg.as_string(),
        text=True,
        capture_output=True,
        timeout=30
    )
    if result.returncode != 0:
        raise RuntimeError(
            "sendmail failed: " + (result.stderr or str(result.returncode))
        )


def send_telegram(row, old_state, new_state):
    config = Path("/etc/nexus-optical-monitor/telegram.conf")
    settings = {}

    with config.open() as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                settings[key.strip()] = value.strip().strip('"').strip("'")

    token = settings.get("TELEGRAM_BOT_TOKEN")
    chat_id = settings.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Telegram token or Chat ID missing")

    severity, threshold, reading_time = event_details(
        row, old_state, new_state
    )
    emoji = "\U0001F7E2" if severity == "RECOVERY" else "\U0001F534"

    message = (
        emoji + " OPTICAL SENSOR " + severity + "\n\n"
        "Device: " + str(row["device_name"]) + "\n"
        "Device IP: " + str(row["management_ip"]) + "\n"
        "Sensor / Interface: " + str(row["name"]) + "\n"
        "Sensor Type: " + str(row["sensor_type"] or "Not available") + "\n"
        "Description: Not provided by optical sensor database\n"
        "Severity: " + severity + "\n"
        "Previous State: " + str(old_state) + "\n"
        "Current State: " + str(new_state) + "\n"
        "Measured Value: " + str(row["value"]) + " "
            + str(row["unit"] or "") + "\n"
        "Threshold: " + threshold + "\n"
        "Reading Time (Dhaka): " + reading_time + "\n\n"
        "Stargate Nexus Optical Monitor"
    )

    url = "https://api.telegram.org/bot{}/sendMessage".format(token)
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message
    }).encode("utf-8")

    request = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram API returned an unsuccessful response")


def notify_channels(row, old_state, new_state):
    # A failure in one channel must never prevent the other channel.
    try:
        send_email(row, old_state, new_state)
        print("EMAIL SENT:", row["device_name"], row["name"], flush=True)
    except Exception as exc:
        print("EMAIL ERROR:", str(exc), flush=True)

    try:
        send_telegram(row, old_state, new_state)
        print("TELEGRAM SENT:", row["device_name"], row["name"], flush=True)
    except Exception as exc:
        print("TELEGRAM ERROR:", str(exc), flush=True)



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check", action="store_true",
        help="Read-only classification test; sends no email"
    )
    args = parser.parse_args()

    rows = get_latest_sensors()
    now = datetime.now(timezone.utc).isoformat()

    counts = {}
    fresh_count = 0
    stale_count = 0
    classified = []

    for row in rows:
        if not reading_is_fresh(row["timestamp"]):
            stale_count += 1
            continue

        fresh_count += 1
        try:
            thresholds = json.loads(row["thresholds"] or "{}")
        except (ValueError, TypeError):
            thresholds = {}

        state = classify(
            row["name"], row["value"], row["sensor_status"],
            thresholds, row["device_id"]
        )
        counts[state] = counts.get(state, 0) + 1
        classified.append((row, state))

    print("Devices monitored:", len(set(row["device_id"] for row in rows)))
    print("Sensors found:", len(rows))
    print("Fresh readings:", fresh_count)
    print("Stale readings:", stale_count)
    print("Classification:", counts)

    for row, state in classified:
        if state in ALERT_STATES:
            print(
                "ALERT:", state, "|", row["name"],
                "| value:", row["value"], row["unit"] or ""
            )

    if args.check:
        print("CHECK MODE: no state changes; no notifications sent.")
        return

    state_con = get_state_connection()

    try:
        for row, current in classified:
            if current in ("SENSOR_UNAVAILABLE", "NOT_AVAILABLE"):
                continue

            index = row["sensor_index"]
            previous = state_con.execute(
                "SELECT last_state, stale FROM alert_state "
                "WHERE sensor_index = ?", (index,)
            ).fetchone()

            if previous is None:
                state_con.execute("""
                    INSERT INTO alert_state
                    (sensor_index, last_state, stale, updated_at)
                    VALUES (?, ?, 0, ?)
                """, (index, current, now))
                state_con.commit()
                print("BASELINE:", index, current)
                continue

            old_state, was_stale = previous

            if was_stale:
                state_con.execute("""
                    UPDATE alert_state
                    SET last_state=?, stale=0, updated_at=?
                    WHERE sensor_index=?
                """, (current, now, index))
                state_con.commit()
                print("RE-BASELINE AFTER STALE:", index, current)
                continue

            if current == old_state:
                continue

                  # Send one recovery email when an alarm episode ends.
            if old_state in ALERT_STATES and current == "NORMAL":
                notify_channels(row, old_state, current)
                print("RECOVERY NOTIFICATION:", row["name"])

            # Send only the first email when entering an alarm episode.
            elif old_state not in ALERT_STATES and current in ALERT_STATES:
                notify_channels(row, old_state, current)
                print(ALERT_STATES[current], "NOTIFICATION:", row["name"])

            # Alarm-to-alarm transitions do not generate duplicate emails.
            elif old_state in ALERT_STATES and current in ALERT_STATES:
                print(
                    "ALARM ACTIVE - EMAIL SKIPPED:",
                    row["name"], old_state, "->", current
                )

            state_con.execute("""
                UPDATE alert_state
                SET last_state=?, stale=0, updated_at=?
                WHERE sensor_index=?
            """, (current, now, index))
            state_con.commit()

        # Mark stale sensors without treating stale data as recovery.
        fresh_indices = {row["sensor_index"] for row, state in classified}
        all_indices = {row["sensor_index"] for row in rows}

        for index in all_indices - fresh_indices:
            state_con.execute(
                "UPDATE alert_state SET stale=1 WHERE sensor_index=?",
                (index,)
            )
        state_con.commit()

    finally:
        state_con.close()


if __name__ == "__main__":
    import sys

    if "--check" in sys.argv:
        main()
    else:
        while True:
            started = time.time()
            try:
                main()
            except Exception as exc:
                print(
                    datetime.now(timezone.utc).isoformat(),
                    "WORKER ERROR:", str(exc),
                    flush=True
                )

            time.sleep(max(1, POLL_INTERVAL - (time.time() - started)))
