"""SQLite storage. Everything lives in data/ next to this file."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DATA = Path(os.environ.get("DASHBOARD_DATA", Path(__file__).parent / "data"))
LIST_FIELDS = ("locations", "terms", "degrees")

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, board TEXT NOT NULL DEFAULT '',
  company TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL,
  locations TEXT NOT NULL, terms TEXT NOT NULL, degrees TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '', posted REAL NOT NULL, first_seen REAL NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  description TEXT NOT NULL DEFAULT '',
  desc_state TEXT NOT NULL DEFAULT '',   -- '' | ok | gone | unsupported | error | dup
  status TEXT NOT NULL DEFAULT ''        -- '' | saved | queued | applied | hidden
);
"""


@contextmanager
def db():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA / "dashboard.db", timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def get(key, default=None):
    with db() as con:
        row = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def put(key, value):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, json.dumps(value)))


def replace_listings(source, jobs, failed_boards=()):
    """Record a successful fetch of `source`: listings that vanished become inactive.

    Listings on boards that failed to load are left alone. Your status and any
    downloaded description survive.
    """
    now = time.time()
    with db() as con:
        rows = con.execute("SELECT id, board FROM jobs WHERE source=? AND active=1", (source,))
        stale = [(r["id"],) for r in rows.fetchall() if r["board"] not in failed_boards]
        con.executemany("UPDATE jobs SET active=0 WHERE id=?", stale)
        con.executemany(
            """INSERT INTO jobs (id,source,board,company,title,url,locations,terms,degrees,
                                 category,posted,first_seen,description,desc_state)
               VALUES (:id,:source,:board,:company,:title,:url,:locations,:terms,:degrees,
                       :category,:posted,:now,:description,:desc_state)
               ON CONFLICT(id) DO UPDATE SET source=excluded.source, board=excluded.board,
                 company=excluded.company, title=excluded.title, url=excluded.url,
                 locations=excluded.locations, terms=excluded.terms, degrees=excluded.degrees,
                 category=excluded.category, posted=excluded.posted, active=1""",
            [{**j, **{f: json.dumps(j[f]) for f in LIST_FIELDS}, "now": now} for j in jobs],
        )


def add_tracked(jobs):
    """Add postings known only from the job-search folder. Inactive: they aren't in any feed."""
    with db() as con:
        con.executemany(
            """INSERT OR IGNORE INTO jobs (id,source,board,company,title,url,locations,terms,degrees,
                                           category,posted,first_seen,active,description,desc_state)
               VALUES (:id,:source,:board,:company,:title,:url,:locations,:terms,:degrees,
                       :category,:posted,:now,0,:description,:desc_state)""",
            [{**j, **{f: json.dumps(j[f]) for f in LIST_FIELDS}, "now": time.time()} for j in jobs])


def rename(job_id, company, title):
    """Correct the names of a job you added by link."""
    with db() as con:
        con.execute("UPDATE jobs SET company=COALESCE(NULLIF(?, ''), company), title=COALESCE(NULLIF(?, ''), title) "
                    "WHERE id=? AND source='tracker'", (company, title, job_id))


def load_jobs():
    """Active listings, plus anything you saved, queued or applied to even if it has closed."""
    with db() as con:
        rows = con.execute(
            "SELECT * FROM jobs WHERE (active=1 AND desc_state<>'dup') "
            "OR status IN ('saved','queued','applied') OR (status='hidden' AND source='tracker')").fetchall()
    out = []
    for r in rows:
        j = dict(r)
        for f in LIST_FIELDS:
            j[f] = json.loads(j[f])
        out.append(j)
    return out


def set_descriptions(results):
    with db() as con:
        con.executemany("UPDATE jobs SET desc_state=?, description=? WHERE id=?",
                        [(state, text, jid) for jid, state, text in results])


def set_status(job_id, status):
    with db() as con:
        return con.execute("UPDATE jobs SET status=? WHERE id=?", (status, job_id)).rowcount > 0
