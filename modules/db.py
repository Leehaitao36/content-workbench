"""
SQLite 数据层 — 一个文件搞定所有数据存储
表：topics, contents, metrics, interactions
"""
import sqlite3
import json
from datetime import datetime
from pathlib import Path


DB_PATH = Path(__file__).parent.parent / "data" / "content.db"


def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS topics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT,
        keyword TEXT,
        title TEXT,
        angle TEXT,
        platform TEXT,
        content_type TEXT,
        status TEXT DEFAULT 'pending',
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );

    CREATE TABLE IF NOT EXISTS contents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        topic_id INTEGER,
        title TEXT,
        body TEXT,
        tags TEXT,
        media_paths TEXT,
        media_type TEXT DEFAULT 'image',
        platform TEXT,
        status TEXT DEFAULT 'draft',
        publish_url TEXT,
        published_at TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime')),
        FOREIGN KEY (topic_id) REFERENCES topics(id)
    );

    CREATE TABLE IF NOT EXISTS metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content_id INTEGER,
        views INTEGER DEFAULT 0,
        likes INTEGER DEFAULT 0,
        comments INTEGER DEFAULT 0,
        shares INTEGER DEFAULT 0,
        collects INTEGER DEFAULT 0,
        collected_at TEXT DEFAULT (datetime('now','localtime')),
        FOREIGN KEY (content_id) REFERENCES contents(id)
    );

    CREATE TABLE IF NOT EXISTS interactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content_id INTEGER,
        platform TEXT,
        type TEXT,
        user_name TEXT,
        user_id TEXT,
        text TEXT,
        ai_reply TEXT,
        reply_status TEXT DEFAULT 'pending',
        replied_at TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime')),
        FOREIGN KEY (content_id) REFERENCES contents(id)
    );

    CREATE TABLE IF NOT EXISTS publish_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content_id INTEGER,
        platform TEXT,
        action TEXT,
        result TEXT,
        detail TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    """)
    conn.commit()
    conn.close()


def insert_topic(source, keyword, title, angle, platform, content_type):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO topics (source, keyword, title, angle, platform, content_type) VALUES (?,?,?,?,?,?)",
        (source, keyword, title, angle, platform, content_type)
    )
    conn.commit()
    tid = cur.lastrowid
    conn.close()
    return tid


def get_pending_topics():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM topics WHERE status='pending' ORDER BY created_at").fetchall()
    conn.close()
    return rows


def update_topic_status(tid, status):
    conn = get_conn()
    conn.execute("UPDATE topics SET status=? WHERE id=?", (status, tid))
    conn.commit()
    conn.close()


def insert_content(topic_id, title, body, tags, media_paths, media_type, platform):
    conn = get_conn()
    cur = conn.execute(
        """INSERT INTO contents
           (topic_id, title, body, tags, media_paths, media_type, platform, status)
           VALUES (?,?,?,?,?,?,?,?)""",
        (topic_id, title, body, tags, json.dumps(media_paths, ensure_ascii=False),
         media_type, platform, "draft")
    )
    conn.commit()
    cid = cur.lastrowid
    conn.close()
    return cid


def get_contents_to_publish():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM contents WHERE status='draft' ORDER BY created_at").fetchall()
    conn.close()
    return rows


def update_content_status(cid, status, publish_url=None):
    conn = get_conn()
    if publish_url:
        conn.execute(
            "UPDATE contents SET status=?, publish_url=?, published_at=datetime('now','localtime') WHERE id=?",
            (status, publish_url, cid)
        )
    else:
        conn.execute("UPDATE contents SET status=? WHERE id=?", (status, cid))
    conn.commit()
    conn.close()


def get_published_contents():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM contents WHERE status='published' ORDER BY published_at DESC").fetchall()
    conn.close()
    return rows


def insert_metric(content_id, views, likes, comments, shares, collects):
    conn = get_conn()
    conn.execute(
        """INSERT INTO metrics (content_id, views, likes, comments, shares, collects)
           VALUES (?,?,?,?,?,?)""",
        (content_id, views, likes, comments, shares, collects)
    )
    conn.commit()
    conn.close()


def insert_interaction(content_id, platform, itype, user_name, user_id, text):
    conn = get_conn()
    conn.execute(
        """INSERT INTO interactions (content_id, platform, type, user_name, user_id, text)
           VALUES (?,?,?,?,?,?)""",
        (content_id, platform, itype, user_name, user_id, text)
    )
    conn.commit()
    conn.close()


def get_pending_replies():
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM interactions WHERE reply_status='pending' ORDER BY created_at"
    ).fetchall()
    conn.close()
    return rows


def update_reply(interaction_id, ai_reply, status="approved"):
    conn = get_conn()
    conn.execute(
        "UPDATE interactions SET ai_reply=?, reply_status=?, replied_at=datetime('now','localtime') WHERE id=?",
        (ai_reply, status, interaction_id)
    )
    conn.commit()
    conn.close()


def log_publish(content_id, platform, action, result, detail=""):
    conn = get_conn()
    conn.execute(
        "INSERT INTO publish_log (content_id, platform, action, result, detail) VALUES (?,?,?,?,?)",
        (content_id, platform, action, result, detail)
    )
    conn.commit()
    conn.close()


def get_today_published_count(platform):
    conn = get_conn()
    row = conn.execute(
        "SELECT COUNT(*) as c FROM contents WHERE status='published' AND platform=? AND date(published_at)=date('now','localtime')",
        (platform,)
    ).fetchone()
    conn.close()
    return row["c"] if row else 0
