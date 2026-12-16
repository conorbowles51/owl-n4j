"""The run database. SCHEMA.md describes every table and column."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from . import SCHEMA_VERSION

DDL = """
CREATE TABLE IF NOT EXISTS run (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS stage (name TEXT, image_id INTEGER DEFAULT 0, version TEXT, started TEXT, finished TEXT,
  seconds REAL, counts TEXT, PRIMARY KEY (name, image_id));
CREATE TABLE IF NOT EXISTS image (image_id INTEGER PRIMARY KEY, path TEXT, name TEXT UNIQUE, format TEXT, size INTEGER,
  sha256 TEXT, md5 TEXT, stored_hashes TEXT, verified INTEGER, after_sha256 TEXT, after_ok INTEGER);
CREATE TABLE IF NOT EXISTS volume (image_id INTEGER, partition TEXT, start INTEGER, length INTEGER, description TEXT,
  fs_type TEXT, block_size INTEGER, files INTEGER, error TEXT, PRIMARY KEY (image_id, partition));
CREATE TABLE IF NOT EXISTS unallocated (image_id INTEGER, partition TEXT, seq INTEGER, byte_start INTEGER,
  byte_len INTEGER, PRIMARY KEY (image_id, partition, seq));
CREATE TABLE IF NOT EXISTS record (record_id TEXT PRIMARY KEY, kind TEXT NOT NULL, image_id INTEGER, image_hash TEXT,
  partition TEXT, fs_address TEXT, path TEXT, name TEXT, deleted INTEGER DEFAULT 0, parent TEXT, locator TEXT,
  depth INTEGER DEFAULT 0, sha256 TEXT, md5 TEXT, size INTEGER, true_type TEXT, ext_mismatch INTEGER DEFAULT 0,
  encrypted INTEGER DEFAULT 0, mtime TEXT, atime TEXT, ctime TEXT, crtime TEXT, taken_at TEXT, internal_at TEXT,
  lat REAL, lon REAL, device TEXT, times TEXT, disposition TEXT, reason_code TEXT, reason TEXT, duplicate_of TEXT,
  near_group TEXT, near_of TEXT, priority INTEGER, priority_reason TEXT, route TEXT, error TEXT,
  alias TEXT, expanded INTEGER DEFAULT 0, width INTEGER, height INTEGER, duration_ms INTEGER, phash TEXT);
CREATE INDEX IF NOT EXISTS record_sha ON record(sha256);
CREATE INDEX IF NOT EXISTS record_disposition ON record(disposition, priority);
CREATE INDEX IF NOT EXISTS record_parent ON record(parent);
CREATE INDEX IF NOT EXISTS record_path ON record(image_id, partition, path);
CREATE TABLE IF NOT EXISTS extract (sha256 TEXT, kind TEXT, text TEXT, language TEXT, extractor TEXT,
  extractor_version TEXT, pages TEXT, error TEXT, PRIMARY KEY (sha256, kind));
CREATE TABLE IF NOT EXISTS entry (entry_id TEXT PRIMARY KEY, record_id TEXT, container_id TEXT, seq INTEGER, kind TEXT,
  sent_at TEXT, sent_raw TEXT, sender TEXT, recipients TEXT, thread TEXT, text TEXT, url TEXT, deleted INTEGER DEFAULT 0,
  locator TEXT, attachment_id TEXT, attachment_name TEXT);
CREATE INDEX IF NOT EXISTS entry_record ON entry(record_id, seq);
CREATE INDEX IF NOT EXISTS entry_container ON entry(container_id);
CREATE TABLE IF NOT EXISTS hit (record_id TEXT, term TEXT, kind TEXT, count INTEGER, sample TEXT, "offset" INTEGER,
  where_found TEXT, PRIMARY KEY (record_id, term, where_found));
CREATE TABLE IF NOT EXISTS brief (brief_id TEXT PRIMARY KEY, text TEXT, structured TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS reading (reading_id TEXT PRIMARY KEY, sha256 TEXT, record_id TEXT, route TEXT, kind TEXT,
  content TEXT, data TEXT, keyframes TEXT, segments TEXT, language TEXT, model TEXT, model_digest TEXT,
  prompt_version TEXT, settings TEXT, stage_version TEXT, started TEXT, finished TEXT, error TEXT,
  UNIQUE (sha256, kind, model_digest, prompt_version, stage_version));
CREATE INDEX IF NOT EXISTS reading_record ON reading(record_id);
CREATE TABLE IF NOT EXISTS ranking (brief_id TEXT, record_id TEXT, position INTEGER, grp TEXT, score REAL, reason TEXT,
  quote TEXT, frame_ms INTEGER, model TEXT, model_digest TEXT, prompt_version TEXT, settings TEXT, stage_version TEXT,
  created TEXT, data TEXT, error TEXT, PRIMARY KEY (brief_id, record_id));
CREATE VIEW IF NOT EXISTS model_queue AS SELECT * FROM record WHERE disposition = 'queued';
"""


def connect(path: Path | str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=120)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(DDL)
    have = con.execute("SELECT value FROM run WHERE key='schema_version'").fetchone()
    if have is None:
        con.execute("INSERT INTO run VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        con.commit()
    elif int(have[0]) != SCHEMA_VERSION:
        raise SystemExit(f"This run was made with database version {have[0]}; this tool writes version {SCHEMA_VERSION}. "
                         "Start a new run folder.")
    return con


def put(con, table: str, row: dict, replace: bool = False) -> None:
    cols = ", ".join(f'"{c}"' for c in row)
    marks = ", ".join("?" * len(row))
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    con.execute(f"{verb} INTO {table} ({cols}) VALUES ({marks})",
                [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in row.values()])


def update(con, record_id: str, **cols) -> None:
    sets = ", ".join(f"{c} = ?" for c in cols)
    vals = [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in cols.values()]
    con.execute(f"UPDATE record SET {sets} WHERE record_id = ?", [*vals, record_id])


def get(con, key: str, default=None):
    row = con.execute("SELECT value FROM run WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put_run(con, key: str, value) -> None:
    con.execute("INSERT OR REPLACE INTO run VALUES (?, ?)", (key, json.dumps(value, ensure_ascii=False)))


def given_name(r) -> str:
    """The name a person knows: a phone backup or the Recycle Bin renames files, and ``alias`` holds the first name."""
    return re.split(r"[/\\]", r["alias"])[-1] if r["alias"] else r["name"]
