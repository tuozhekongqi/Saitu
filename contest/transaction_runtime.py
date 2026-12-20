"""Small SQLite transaction boundary included in generated shared-state applications."""

SOURCE = '''"""One store per app. A rejected mutation never changes the saved document."""
import json
import os
import sqlite3
import tempfile


def transact(handler, *, write=False, filename=None):
    """handler(state_dict) -> (http_status, json_object). Reads are never persisted."""
    path = filename or os.environ.get("SAITU_APP_DB") or os.path.join(tempfile.gettempdir(), "app-__STORE_ID__.sqlite3")
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            db.execute("CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'").fetchone()
        row = db.execute("SELECT value FROM documents WHERE id=1").fetchone() if exists else None
        state = json.loads(row[0]) if row else {}
        status, result = handler(state)
        if type(status) is not int or not 100 <= status <= 599 or not isinstance(result, dict):
            raise ValueError("invalid handler response")
        json.dumps(result, allow_nan=False)
        if write and 200 <= status < 300:
            data = json.dumps(state, ensure_ascii=False, allow_nan=False)
            db.execute("INSERT OR REPLACE INTO documents(id, value) VALUES (1, ?)", (data,))
            db.commit()
        else:
            db.rollback()
        return status, result
    finally:
        db.close()
'''
