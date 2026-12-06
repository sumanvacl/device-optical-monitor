#!/opt/python38/bin/python3.8
import argparse
import json
import sqlite3
from datetime import datetime, timezone

import email_alert_worker as worker

EXPECTED = 14
ACTIVE = set(worker.ALERT_STATES)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()

    rows = worker.get_latest_sensors()
    state_db = sqlite3.connect(
        "file:" + str(worker.STATE_DB) + "?mode=ro", uri=True
    )
    state_db.row_factory = sqlite3.Row

    candidates = []
    try:
        for row in rows:
            if not worker.reading_is_fresh(row["timestamp"]):
                continue

            try:
                thresholds = json.loads(row["thresholds"] or "{}")
            except (ValueError, TypeError):
                thresholds = {}

            current = worker.classify(
                row["name"], row["value"], row["sensor_status"],
                thresholds, row["device_id"]
            )

            if current not in ACTIVE:
                continue

            saved = state_db.execute(
                "SELECT last_state, stale FROM alert_state "
                "WHERE sensor_index=?", (row["sensor_index"],)
            ).fetchone()

            if saved and saved["stale"] == 0 and saved["last_state"] == current:
                candidates.append((row, current))

    finally:
        state_db.close()

    print("Verified active conditions:", len(candidates))
    for row, state in candidates:
        print(
            state, "|", row["device_name"], "|", row["management_ip"],
            "|", row["name"], "|", row["value"], row["unit"] or "",
            "| sensor:", row["sensor_index"]
        )

    if len(candidates) != EXPECTED:
        raise SystemExit(
            "STOP: Expected exactly 14 matching active conditions. "
            "No notifications sent."
        )

    if not args.send:
        print("DRY RUN ONLY: no notifications sent; no database changes.")
        return

    con = sqlite3.connect(worker.STATE_DB, timeout=15)
    try:
        con.execute("""
            CREATE TABLE IF NOT EXISTS initial_notification_log (
                sensor_index TEXT PRIMARY KEY,
                alert_state TEXT NOT NULL,
                email_sent INTEGER NOT NULL DEFAULT 0,
                telegram_sent INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
        """)
        con.commit()

        for row, state in candidates:
            index = row["sensor_index"]
            now = datetime.now(timezone.utc).isoformat()

            con.execute("""
                INSERT OR IGNORE INTO initial_notification_log
                (sensor_index, alert_state, updated_at)
                VALUES (?, ?, ?)
            """, (index, state, now))
            con.commit()

            saved = con.execute("""
                SELECT alert_state, email_sent, telegram_sent
                FROM initial_notification_log WHERE sensor_index=?
            """, (index,)).fetchone()

            if saved[0] != state:
                print("SKIP STATE CHANGED:", index, saved[0], "->", state)
                continue

            if not saved[1]:
                try:
                    worker.send_email(row, "INITIAL", state)
                    con.execute("""
                        UPDATE initial_notification_log
                        SET email_sent=1, updated_at=?
                        WHERE sensor_index=?
                    """, (now, index))
                    con.commit()
                    print("EMAIL SENT:", row["device_name"], row["name"])
                except Exception as exc:
                    print("EMAIL ERROR:", index, str(exc))

            if not saved[2]:
                try:
                    worker.send_telegram(row, "INITIAL", state)
                    con.execute("""
                        UPDATE initial_notification_log
                        SET telegram_sent=1, updated_at=?
                        WHERE sensor_index=?
                    """, (now, index))
                    con.commit()
                    print("TELEGRAM SENT:", row["device_name"], row["name"])
                except Exception as exc:
                    print("TELEGRAM ERROR:", index, str(exc))

        print("===== DELIVERY SUMMARY =====")
        print("Email successful:", con.execute(
            "SELECT COUNT(*) FROM initial_notification_log WHERE email_sent=1"
        ).fetchone()[0])
        print("Telegram successful:", con.execute(
            "SELECT COUNT(*) FROM initial_notification_log WHERE telegram_sent=1"
        ).fetchone()[0])
    finally:
        con.close()

if __name__ == "__main__":
    main()
