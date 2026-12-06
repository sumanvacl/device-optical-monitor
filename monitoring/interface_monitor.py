#!/usr/bin/env python3
# Independent physical-interface monitor.
# Does not read or write optical.db and does not modify optical collectors.

import os
import re
import sys
import time
import sqlite3
import logging
import subprocess
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
import json
import urllib.parse
import urllib.request

BASE_DIR = "/opt/nexus-optical-monitor"
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "interfaces.db")
POLL_INTERVAL = 60

DEVICES = {
    "backbone-core-1": {
        "ip": "172.28.28.1",
        "snmpconf": os.path.join(BASE_DIR, "snmpconf-backbone-core-1"),
    },
    "backbone-core-2": {
        "ip": "172.28.28.2",
        "snmpconf": os.path.join(BASE_DIR, "snmpconf"),
    },
    "backbone-core-3-100g": {
        "ip": "172.28.28.3",
        "snmpconf": os.path.join(BASE_DIR, "snmpconf"),
    },
    "backbone-felicity-1": {
        "ip": "172.28.28.100",
        "snmpconf": os.path.join(BASE_DIR, "snmpconf-backbone-felicity-1"),
    },
    "core-upstream": {
        "ip": "10.59.35.254",
        "snmpconf": os.path.join(BASE_DIR, "snmpconf-backbone-felicity-1"),
    },
    "panthapath-nx9k-100g": {
        "ip": "172.28.28.21",
        "snmpconf": os.path.join(BASE_DIR, "snmpconf-panthapath-nx9k"),
    },
}

OID_IFNAME = "1.3.6.1.2.1.31.1.1.1.1"
OID_IFALIAS = "1.3.6.1.2.1.31.1.1.1.18"
OID_IFOPERSTATUS = "1.3.6.1.2.1.2.2.1.8"

# Only physical Ethernet ports; excludes mgmt, VLAN and port-channel interfaces.
PHYSICAL_IFACE = re.compile(r"^Ethernet[0-9]+/[0-9]+$")

STATUS_NAMES = {
    1: "UP",
    2: "DOWN",
    3: "TESTING",
    4: "UNKNOWN",
    5: "DORMANT",
    6: "NOT_PRESENT",
    7: "LOWER_LAYER_DOWN",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


# Reuse the established optical-alert email delivery settings.
MAIL_SENDER = "alert@stargatecommunications.com"
MAIL_RECIPIENT = "noc@stargatecommunications.com"


def send_interface_email(device, ip, interface_name, description,
                         old_status, new_status, event_time):
    dhaka_tz = timezone(timedelta(hours=6))
    event_datetime = datetime.fromtimestamp(
        event_time, tz=dhaka_tz
    ).strftime("%Y-%m-%d %H:%M:%S %z")

    if new_status == "DOWN":
        subject = "INTERFACE DOWN: {} {}".format(device, interface_name)
        event_type = "INTERFACE DOWN ALERT"
    else:
        subject = "INTERFACE RECOVERY: {} {}".format(
            device, interface_name
        )
        event_type = "INTERFACE RECOVERY"

    msg = EmailMessage()
    msg["From"] = "Device Monitor <{}>".format(MAIL_SENDER)
    msg["To"] = MAIL_RECIPIENT
    msg["Subject"] = subject

    msg.set_content(
        "{}\\n".format(event_type) +
        "==============================\\n\\n" +
        "Device: {}\\n".format(device) +
        "Device IP: {}\\n".format(ip) +
        "Interface: {}\\n".format(interface_name) +
        "Description: {}\\n".format(description or "Not configured") +
        "Previous Operational State: {}\\n".format(old_status) +
        "Current Operational State: {}\\n".format(new_status) +
        "Event Time (Dhaka): {}\\n\\n".format(event_datetime) +
        "This is an automated interface monitoring notification.\\n"
    )

    result = subprocess.run(
        ["/usr/sbin/sendmail", "-f", MAIL_SENDER, MAIL_RECIPIENT],
        input=msg.as_string(),
        text=True,
        capture_output=True,
        timeout=30
    )

    if result.returncode != 0:
        raise RuntimeError(
            "Interface alert email failed: " +
            (result.stderr or str(result.returncode))
        )

    logging.info(
        "Interface email sent: %s %s %s -> %s",
        device, interface_name, old_status, new_status
    )



TELEGRAM_CONFIG = "/etc/nexus-optical-monitor/telegram.conf"


def send_telegram_message(device, ip, interface_name, description,
                          old_status, new_status, event_time):
    settings = {}
    with open(TELEGRAM_CONFIG) as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                settings[key.strip()] = value.strip().strip('"').strip("'")

    token = settings.get("TELEGRAM_BOT_TOKEN")
    chat_id = settings.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Telegram token or Chat ID missing")

    dhaka = timezone(timedelta(hours=6))
    event_time_text = datetime.fromtimestamp(
        event_time, tz=dhaka
    ).strftime("%Y-%m-%d %H:%M:%S %z")

    event_type = "INTERFACE DOWN ALERT" if new_status == "DOWN" else "INTERFACE RECOVERY"
    emoji = "\U0001F534" if new_status == "DOWN" else "\U0001F7E2"

    message = (
        "{} {}\n\n".format(emoji, event_type) +
        "Device: {}\n".format(device) +
        "Device IP: {}\n".format(ip) +
        "Interface: {}\n".format(interface_name) +
        "Description: {}\n".format(description or "Not configured") +
        "Previous Status: {}\n".format(old_status) +
        "Current Status: {}\n".format(new_status) +
        "Event Time (Dhaka): {}\n".format(event_time_text) +
        "\nStargate Nexus Interface Monitor"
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
        raise RuntimeError("Telegram API: {}".format(result.get("description")))

    logging.info("Interface Telegram alert sent: %s %s %s -> %s",
                 device, interface_name, old_status, new_status)


def send_interface_notifications(device, ip, interface_name, description,
                                  old_status, new_status, event_time):
    try:
        send_interface_email(device, ip, interface_name, description,
                             old_status, new_status, event_time)
    except Exception as exc:
        logging.error("Interface email notification failed: %s", exc)

    try:
        send_telegram_message(device, ip, interface_name, description,
                              old_status, new_status, event_time)
    except Exception as exc:
        logging.error("Interface Telegram notification failed: %s", exc)


def connect_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS interfaces (
            device TEXT NOT NULL,
            ip TEXT NOT NULL,
            if_index INTEGER NOT NULL,
            interface_name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            oper_status TEXT NOT NULL,
            state_since REAL NOT NULL,
            last_seen REAL NOT NULL,
            transceiver_type TEXT NOT NULL DEFAULT 'Unknown',
            transceiver_vendor TEXT NOT NULL DEFAULT 'Unknown',
            transceiver_model TEXT NOT NULL DEFAULT 'Unknown',
            PRIMARY KEY (device, if_index)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS device_poll_status (
            device TEXT PRIMARY KEY,
            ip TEXT NOT NULL,
            poll_status TEXT NOT NULL,
            last_success REAL,
            last_attempt REAL,
            error TEXT NOT NULL DEFAULT ''
        )
    """)
    conn.commit()
    return conn


def snmp_walk(device, oid):
    env = os.environ.copy()
    env["SNMPCONFPATH"] = device["snmpconf"]

    cmd = [
        "snmpwalk", "-v2c", "-t", "3", "-r", "1", "-On",
        device["ip"], oid
    ]

    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        env=env,
        timeout=12
    )

    if result.returncode != 0:
        message = (result.stderr or result.stdout or
                   "snmpwalk returned exit code {}".format(result.returncode))
        raise RuntimeError(message.strip())

    values = {}
    for line in result.stdout.splitlines():
        # Expected form: .OID.IFINDEX = TYPE: value
        match = re.match(r"^\.(?:[0-9.]+)\.(\d+)\s*=\s*(.*)$", line.strip())
        if not match:
            continue

        if_index = int(match.group(1))
        raw_value = match.group(2).strip()

        if raw_value.startswith("STRING:"):
            value = raw_value[len("STRING:"):].strip().strip('"')
        elif raw_value.startswith("INTEGER:"):
            value = raw_value[len("INTEGER:"):].strip()
        else:
            value = raw_value

        values[if_index] = value

    if not values:
        raise RuntimeError("SNMP walk returned no parseable values for OID {}".format(oid))

    return values



def save_poll_status(conn, name, ip, status, attempted,
                     success=None, error=""):
    old = conn.execute(
        "SELECT device FROM device_poll_status WHERE device=?", (name,)
    ).fetchone()

    if old:
        conn.execute("""
            UPDATE device_poll_status
            SET ip=?, poll_status=?, last_success=?,
                last_attempt=?, error=?
            WHERE device=?
        """, (ip, status, success, attempted, error, name))
    else:
        conn.execute("""
            INSERT INTO device_poll_status
            (device, ip, poll_status, last_success, last_attempt, error)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (name, ip, status, success, attempted, error))


def poll_device(conn, name, config):
    now = time.time()
    ip = config["ip"]

    save_poll_status(conn, name, ip, "POLLING", now)
    conn.commit()

    try:
        names = snmp_walk(config, OID_IFNAME)
        aliases = snmp_walk(config, OID_IFALIAS)
        statuses = snmp_walk(config, OID_IFOPERSTATUS)

        physical = []
        for if_index, interface_name in names.items():
            interface_name = interface_name.strip()
            if not PHYSICAL_IFACE.match(interface_name):
                continue

            raw_status = statuses.get(if_index)
            if raw_status is None:
                continue

            status_match = re.search(r"\((\d+)\)", raw_status)
            if not status_match:
                status_match = re.match(r"\s*(\d+)", raw_status)
            if not status_match:
                continue

            status_name = STATUS_NAMES.get(
                int(status_match.group(1)), "UNKNOWN"
            )
            description = aliases.get(if_index, "").strip()
            if description in ('""', "''"):
                description = ""

            physical.append(
                (if_index, interface_name, description, status_name)
            )

        if not physical:
            raise RuntimeError(
                "No physical Ethernet interface status rows found"
            )

        for if_index, interface_name, description, status_name in physical:
            old = conn.execute("""
                SELECT oper_status, state_since
                FROM interfaces WHERE device=? AND if_index=?
            """, (name, if_index)).fetchone()

            if old is None or old["oper_status"] != status_name:
                state_since = now

                # Notify only genuine UP/DOWN transitions.
                # Do not alert on the initial database population.
                if old is not None:
                    old_status = old["oper_status"]

                    if (old_status, status_name) in (
                        ("UP", "DOWN"),
                        ("DOWN", "UP"),
                    ):
                        send_interface_notifications(
                            name, ip, interface_name, description,
                            old_status, status_name, now
                        )
            else:
                state_since = old["state_since"]

            cur = conn.execute("""
                UPDATE interfaces
                SET ip=?, interface_name=?, description=?,
                    oper_status=?, state_since=?, last_seen=?
                WHERE device=? AND if_index=?
            """, (
                ip, interface_name, description, status_name,
                state_since, now, name, if_index
            ))

            if cur.rowcount == 0:
                conn.execute("""
                    INSERT INTO interfaces (
                        device, ip, if_index, interface_name, description,
                        oper_status, state_since, last_seen,
                        transceiver_type, transceiver_vendor, transceiver_model
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Unknown', 'Unknown', 'Unknown')
                """, (
                    name, ip, if_index, interface_name, description,
                    status_name, state_since, now
                ))

        save_poll_status(conn, name, ip, "OK", now, success=now)
        conn.commit()

        up_count = sum(1 for row in physical if row[3] == "UP")
        down_count = sum(1 for row in physical if row[3] == "DOWN")
        logging.info(
            "%s (%s): %d physical ports; UP=%d DOWN=%d",
            name, ip, len(physical), up_count, down_count
        )

    except Exception as exc:
        conn.rollback()
        error = str(exc)[:1000]
        save_poll_status(conn, name, ip, "ERROR", now, error=error)
        conn.commit()
        logging.error(
            "%s (%s): poll failed; keeping last-known interface states: %s",
            name, ip, error
        )

def main():
    once = "--once" in sys.argv
    conn = connect_db()

    logging.info("Interface monitor starting; database: %s", DB_PATH)
    logging.info("Configured devices: %d; poll interval: %d seconds",
                 len(DEVICES), POLL_INTERVAL)

    try:
        while True:
            cycle_start = time.time()

            for name, config in DEVICES.items():
                poll_device(conn, name, config)

            if once:
                break

            elapsed = time.time() - cycle_start
            time.sleep(max(1, POLL_INTERVAL - elapsed))

    except KeyboardInterrupt:
        logging.info("Interface monitor stopped by operator")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
