#!/bin/sh
set -e

if [ -n "${DATABASE_URL:-}" ]; then
  echo "Waiting for PostgreSQL..."
  python -c "
import os, time, psycopg
dsn = os.environ['DATABASE_URL']
for attempt in range(30):
    try:
        with psycopg.connect(dsn, connect_timeout=2) as conn:
            conn.execute('SELECT 1')
        print('PostgreSQL is ready.')
        break
    except Exception as exc:
        if attempt == 29:
            raise SystemExit(f'PostgreSQL not reachable: {exc}')
        time.sleep(1)
"
fi

python manage.py migrate --noinput
python manage.py collectstatic --noinput

exec "$@"
