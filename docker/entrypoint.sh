#!/bin/sh
# Wait until the app user can open its database, then start the register.
set -eu

python - <<'PY'
import os
import sys
import time

import pymysql

host = os.environ.get("MYSQL_HOST", "db")
port = int(os.environ.get("MYSQL_PORT", "3306"))
user = os.environ["MYSQL_USER"]
password = os.environ["MYSQL_PASSWORD"]
database = os.environ["MYSQL_DATABASE"]

for attempt in range(60):
    try:
        conn = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, connect_timeout=3)
        conn.close()
        break
    except Exception as exc:
        print(f"Waiting for MySQL ({attempt + 1}/60): {exc}", flush=True)
        time.sleep(2)
else:
    print("MySQL did not become ready.", flush=True)
    sys.exit(1)
PY

exec python app.py
