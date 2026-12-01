#!/bin/sh
set -e
echo "Waiting for database..."
python - <<'PY'
import time, sqlalchemy as sa, os
e = sa.create_engine(os.environ["DATABASE_URL"])
for i in range(60):
    try:
        e.connect().close(); break
    except Exception:
        time.sleep(1)
PY
python -m app.seed
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
