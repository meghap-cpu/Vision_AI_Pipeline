"""One-off: closes every open incident whose last event is older than --older-than-h hours, quietly (closed in the hub,
nothing sent to Kafka), with why: cleanup. For incidents left open before the hub could close orphans.
Run in the hub container: python -m app.close_backlog [--older-than-h 1] [--dry-run]"""
import argparse
import os
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from . import background

ap = argparse.ArgumentParser()
ap.add_argument("--older-than-h", type=float, default=1.0, help="only incidents quiet for this long (live ones stay)")
ap.add_argument("--dry-run", action="store_true", help="count, change nothing")
a = ap.parse_args()
before = datetime.now(timezone.utc) - timedelta(hours=a.older_than_h)
with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as c:
    n = background.close_open(c, "cleanup", before, publish=False)
    if a.dry_run:
        c.rollback()
    print(f"{'would close' if a.dry_run else 'closed'} {n} open incidents quiet since before {before:%Y-%m-%d %H:%M} UTC "
          "(not sent to Kafka)")
