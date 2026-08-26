"""
工作台扩展数据库 v3.0 — 新增对标账号/私信/扫码授权/聚合统计
"""
import sqlite3
import json
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "content.db"
UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_workbench_db():
    conn = get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content_id INTEGER,
        shot_number INTEGER,
        description TEXT,
        duration TEXT,
        shoot_method TEXT,
        file_path TEXT,
        upload_method TEXT DEFAULT 'real',
        status TEXT DEFAULT 'missing',
        created_at TEXT DEFAULT (datetime('now','localtime')),
        FOREIGN KEY (content_id) REFERENCES contents(id)
    );
    CREATE TABLE IF NOT EXISTS knowledge_entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT,
        title TEXT,
        content TEXT,
        source TEXT,
        metadata TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS hot_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT,
        platform TEXT,
        account TEXT,
        title TEXT,
        metrics TEXT,
        multiplier REAL DEFAULT 1.0,
        deconstructed INTEGER DEFAULT 0,
        content_id INTEGER,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS production_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        log_date TEXT,
        candidates_generated INTEGER DEFAULT 0,
        candidates_approved INTEGER DEFAULT 0,
        candidates_published INTEGER DEFAULT 0,
        knowledge_entries_added INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS settings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT UNIQUE,
        value TEXT,
        updated_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT NOT NULL,
        account_name TEXT NOT NULL,
        nickname TEXT,
        status TEXT DEFAULT 'active',
        session_dir TEXT,
        notes TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS content_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content_id INTEGER NOT NULL,
        account_id INTEGER NOT NULL,
        scheduled_time TEXT NOT NULL,
        status TEXT DEFAULT 'pending',
        published_at TEXT,
        publish_url TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime')),
        FOREIGN KEY (content_id) REFERENCES contents(id),
        FOREIGN KEY (account_id) REFERENCES accounts(id)
    );
    CREATE TABLE IF NOT EXISTS material_library (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        file_path TEXT NOT NULL,
        file_type TEXT,
        platform TEXT,
        duration TEXT,
        description TEXT,
        tags TEXT,
        file_size INTEGER,
        thumbnail TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS competitor_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT NOT NULL,
        account_name TEXT NOT NULL,
        nickname TEXT,
        tracking_since TEXT DEFAULT (datetime('now','localtime')),
        notes TEXT
    );
    CREATE TABLE IF NOT EXISTS direct_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT,
        sender_name TEXT,
        content TEXT,
        ai_reply TEXT,
        reply_status TEXT DEFAULT 'pending',
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS qr_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT NOT NULL,
        account_name TEXT,
        nickname TEXT,
        token TEXT NOT NULL UNIQUE,
        status TEXT DEFAULT 'pending',
        created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    """)

    columns = [r[1] for r in conn.execute("PRAGMA table_info(contents)").fetchall()]
    new_cols = {
        "script_text": "TEXT",
        "material_needs": "TEXT",
        "material_status": "TEXT DEFAULT 'pending'",
        "scheduled_time": "TEXT",
        "compliance_passed": "INTEGER DEFAULT 0",
        "review_status": "TEXT DEFAULT 'pending'",
        "ai_score": "INTEGER DEFAULT 0",
        "video_path": "TEXT",
        "deconstruct_enabled": "INTEGER DEFAULT 0",
    }
    for col, col_type in new_cols.items():
        if col not in columns:
            conn.execute(f"ALTER TABLE contents ADD COLUMN {col} {col_type}")

    default_settings = {
        "daily_candidates": "4",
        "production_time": "08:00",
        "publish_mode": "review",
        "material_threshold": "60",
    }
    for k, v in default_settings.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?,?)",
            (k, v),
        )

    conn.commit()
    conn.close()


# ========== Settings ==========
def get_setting(key, default=None):
    conn = get_conn()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def update_setting(key, value):
    conn = get_conn()
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?,?,datetime('now','localtime')) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now','localtime')",
        (key, value),
    )
    conn.commit()
    conn.close()


def get_all_settings():
    conn = get_conn()
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    conn.close()
    return {r["key"]: r["value"] for r in rows}


# ========== Materials (per content) ==========
def insert_material(content_id, shot_number, description, duration, shoot_method):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO materials (content_id, shot_number, description, duration, shoot_method) "
        "VALUES (?,?,?,?,?)",
        (content_id, shot_number, description, duration, shoot_method),
    )
    conn.commit()
    mid = cur.lastrowid
    conn.close()
    return mid


def update_material(mid, file_path, upload_method="real"):
    conn = get_conn()
    conn.execute(
        "UPDATE materials SET file_path=?, upload_method=?, status='ready' WHERE id=?",
        (file_path, upload_method, mid),
    )
    conn.commit()
    conn.close()


def get_materials(content_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM materials WHERE content_id=? ORDER BY shot_number", (content_id,)
    ).fetchall()
    conn.close()
    return rows


def update_material_status(content_id):
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) as c FROM materials WHERE content_id=?", (content_id,)).fetchone()
    ready = conn.execute("SELECT COUNT(*) as c FROM materials WHERE content_id=? AND status='ready'", (content_id,)).fetchone()
    t = total["c"] if total else 0
    r = ready["c"] if ready else 0
    status = "ready" if t > 0 and r == t else ("partial" if r > 0 else "missing")
    conn.execute("UPDATE contents SET material_status=? WHERE id=?", (status, content_id))
    conn.commit()
    conn.close()
    return {"total": t, "ready": r, "status": status}


def delete_materials_for_content(content_id):
    conn = get_conn()
    conn.execute("DELETE FROM materials WHERE content_id=?", (content_id,))
    conn.commit()
    conn.close()


# ========== Knowledge ==========
def insert_knowledge(category, title, content, source="", metadata=None):
    conn = get_conn()
    conn.execute(
        "INSERT INTO knowledge_entries (category, title, content, source, metadata) "
        "VALUES (?,?,?,?,?)",
        (category, title, content, source, json.dumps(metadata or {}, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def get_knowledge_entries(category=None):
    conn = get_conn()
    if category:
        rows = conn.execute("SELECT * FROM knowledge_entries WHERE category=? ORDER BY created_at DESC", (category,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM knowledge_entries ORDER BY created_at DESC").fetchall()
    conn.close()
    return rows


# ========== Hot Alerts ==========
def insert_hot_alert(alert_type, platform, account, title, metrics, multiplier, content_id=None):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO hot_alerts (type, platform, account, title, metrics, multiplier, content_id) "
        "VALUES (?,?,?,?,?,?,?)",
        (alert_type, platform, account, title, json.dumps(metrics, ensure_ascii=False), multiplier, content_id),
    )
    conn.commit()
    aid = cur.lastrowid
    conn.close()
    return aid


def get_hot_alerts(limit=50):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM hot_alerts ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return rows


def get_hot_alert(aid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM hot_alerts WHERE id=?", (aid,)).fetchone()
    conn.close()
    return row


def mark_hot_alert_deconstructed(aid):
    conn = get_conn()
    conn.execute("UPDATE hot_alerts SET deconstructed=1 WHERE id=?", (aid,))
    conn.commit()
    conn.close()


# ========== Accounts ==========
def insert_account(platform, account_name, nickname="", session_dir="", notes=""):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO accounts (platform, account_name, nickname, status, session_dir, notes) "
        "VALUES (?,?,?, 'active', ?, ?)",
        (platform, account_name, nickname, session_dir, notes),
    )
    conn.commit()
    aid = cur.lastrowid
    conn.close()
    return aid


def get_accounts(platform=None):
    conn = get_conn()
    if platform:
        rows = conn.execute("SELECT * FROM accounts WHERE platform=? ORDER BY created_at DESC", (platform,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM accounts ORDER BY created_at DESC").fetchall()
    conn.close()
    return rows


def get_account(aid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM accounts WHERE id=?", (aid,)).fetchone()
    conn.close()
    return row


def unbind_account(aid):
    conn = get_conn()
    conn.execute("UPDATE accounts SET status='unbound' WHERE id=?", (aid,))
    conn.commit()
    conn.close()


def rebind_account(aid):
    conn = get_conn()
    conn.execute("UPDATE accounts SET status='active' WHERE id=?", (aid,))
    conn.commit()
    conn.close()


def delete_account(aid):
    conn = get_conn()
    conn.execute("DELETE FROM accounts WHERE id=?", (aid,))
    conn.execute("DELETE FROM content_schedules WHERE account_id=?", (aid,))
    conn.commit()
    conn.close()


# ========== Content Schedules ==========
def insert_schedule(content_id, account_id, scheduled_time):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO content_schedules (content_id, account_id, scheduled_time, status) VALUES (?,?,?, 'pending')",
        (content_id, account_id, scheduled_time),
    )
    conn.commit()
    sid = cur.lastrowid
    conn.close()
    return sid


def get_schedules(content_id=None):
    conn = get_conn()
    if content_id:
        rows = conn.execute(
            "SELECT cs.*, a.platform, a.account_name, a.nickname, c.title as content_title "
            "FROM content_schedules cs JOIN accounts a ON cs.account_id=a.id "
            "JOIN contents c ON cs.content_id=c.id WHERE cs.content_id=? ORDER BY cs.scheduled_time", (content_id,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT cs.*, a.platform, a.account_name, a.nickname, c.title as content_title "
            "FROM content_schedules cs JOIN accounts a ON cs.account_id=a.id "
            "JOIN contents c ON cs.content_id=c.id ORDER BY cs.scheduled_time DESC"
        ).fetchall()
    conn.close()
    return rows


def update_schedule_status(sid, status, publish_url=None):
    conn = get_conn()
    if publish_url:
        conn.execute("UPDATE content_schedules SET status=?, published_at=datetime('now','localtime'), publish_url=? WHERE id=?", (status, publish_url, sid))
    else:
        conn.execute("UPDATE content_schedules SET status=? WHERE id=?", (status, sid))
    conn.commit()
    conn.close()


def delete_schedule(sid):
    conn = get_conn()
    conn.execute("DELETE FROM content_schedules WHERE id=?", (sid,))
    conn.commit()
    conn.close()


# ========== Material Library ==========
def insert_library_material(name, file_path, file_type, platform="", duration="", description="", tags="", file_size=0, thumbnail=""):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO material_library (name, file_path, file_type, platform, duration, description, tags, file_size, thumbnail) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (name, file_path, file_type, platform, duration, description, tags, file_size, thumbnail),
    )
    conn.commit()
    mid = cur.lastrowid
    conn.close()
    return mid


def get_library_materials(file_type=None, platform=None):
    conn = get_conn()
    q = "SELECT * FROM material_library"
    conditions, params = [], []
    if file_type:
        conditions.append("file_type=?")
        params.append(file_type)
    if platform:
        conditions.append("(platform=? OR platform='通用')")
        params.append(platform)
    if conditions:
        q += " WHERE " + " AND ".join(conditions)
    q += " ORDER BY created_at DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return rows


def get_library_material(mid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM material_library WHERE id=?", (mid,)).fetchone()
    conn.close()
    return row


def delete_library_material(mid):
    row = get_library_material(mid)
    if row and row["file_path"]:
        p = Path(row["file_path"])
        if p.exists():
            p.unlink()
    conn = get_conn()
    conn.execute("DELETE FROM material_library WHERE id=?", (mid,))
    conn.commit()
    conn.close()


def assign_material_to_content(lib_mid, content_id, material_id=None):
    lib_mat = get_library_material(lib_mid)
    if not lib_mat:
        return False
    conn = get_conn()
    if material_id:
        conn.execute("UPDATE materials SET file_path=?, upload_method='library', status='ready' WHERE id=?", (lib_mat["file_path"], material_id))
    conn.commit()
    conn.close()
    update_material_status(content_id)
    return True


# ========== Competitor Accounts ==========
def insert_competitor(platform, account_name, nickname="", notes=""):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO competitor_accounts (platform, account_name, nickname, notes) VALUES (?,?,?,?)",
        (platform, account_name, nickname, notes),
    )
    conn.commit()
    cid = cur.lastrowid
    conn.close()
    return cid


def get_competitors():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM competitor_accounts ORDER BY tracking_since DESC").fetchall()
    conn.close()
    return rows


def delete_competitor(cid):
    conn = get_conn()
    conn.execute("DELETE FROM competitor_accounts WHERE id=?", (cid,))
    conn.commit()
    conn.close()


# ========== Direct Messages ==========
def get_direct_messages(status="pending"):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM direct_messages WHERE reply_status=? ORDER BY created_at DESC", (status,)).fetchall()
    conn.close()
    return rows


def update_dm_reply(dmid, reply, status="replied"):
    conn = get_conn()
    conn.execute("UPDATE direct_messages SET ai_reply=?, reply_status=? WHERE id=?", (reply, status, dmid))
    conn.commit()
    conn.close()


def get_pending_dm_count():
    conn = get_conn()
    row = conn.execute("SELECT COUNT(*) as c FROM direct_messages WHERE reply_status='pending'").fetchone()
    conn.close()
    return row["c"] if row else 0


# ========== QR Sessions ==========
def insert_qr_session(platform, account_name, nickname, token):
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO qr_sessions (platform, account_name, nickname, token, status) VALUES (?,?,?,?, 'pending')",
        (platform, account_name, nickname, token),
    )
    conn.commit()
    sid = cur.lastrowid
    conn.close()
    return sid


def get_qr_session(sid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM qr_sessions WHERE id=?", (sid,)).fetchone()
    conn.close()
    return row


def get_qr_session_by_token(token):
    conn = get_conn()
    row = conn.execute("SELECT * FROM qr_sessions WHERE token=?", (token,)).fetchone()
    conn.close()
    return row


def update_qr_session_status(sid, status):
    conn = get_conn()
    conn.execute("UPDATE qr_sessions SET status=? WHERE id=?", (status, sid))
    conn.commit()
    conn.close()


# ========== Content Detail + Deconstruct ==========
def get_content_detail(cid):
    conn = get_conn()
    content = conn.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not content:
        conn.close()
        return None
    d = dict(content)
    mats = conn.execute("SELECT * FROM materials WHERE content_id=? ORDER BY shot_number", (cid,)).fetchall()
    d["materials"] = [dict(m) for m in mats]
    schedules = conn.execute(
        "SELECT cs.*, a.platform, a.account_name, a.nickname FROM content_schedules cs "
        "JOIN accounts a ON cs.account_id=a.id WHERE cs.content_id=?", (cid,)
    ).fetchall()
    d["schedules"] = [dict(s) for s in schedules]
    conn.close()
    return d


def get_all_contents():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM contents ORDER BY created_at DESC").fetchall()
    conn.close()
    return rows


def toggle_deconstruct(cid):
    conn = get_conn()
    row = conn.execute("SELECT deconstruct_enabled FROM contents WHERE id=?", (cid,)).fetchone()
    new_val = 0 if (row and row["deconstruct_enabled"]) else 1
    conn.execute("UPDATE contents SET deconstruct_enabled=? WHERE id=?", (new_val, cid))
    conn.commit()
    conn.close()
    return new_val


# ========== Dashboard / Stats ==========
def get_dashboard_stats():
    conn = get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    candidates = conn.execute("SELECT COUNT(*) as c FROM contents WHERE review_status='pending'").fetchone()
    approved = conn.execute("SELECT COUNT(*) as c FROM contents WHERE review_status='approved'").fetchone()
    published = conn.execute("SELECT COUNT(*) as c FROM contents WHERE status='published'").fetchone()
    pending_comments = conn.execute("SELECT COUNT(*) as c FROM interactions WHERE reply_status='pending'").fetchone()
    hot_alerts = conn.execute("SELECT COUNT(*) as c FROM hot_alerts WHERE deconstructed=0").fetchone()
    material_pending = conn.execute("SELECT COUNT(*) as c FROM contents WHERE material_status='partial' OR material_status='missing'").fetchone()
    kb_count = conn.execute("SELECT COUNT(*) as c FROM knowledge_entries").fetchone()
    total_views = conn.execute("SELECT COALESCE(SUM(views),0) as s FROM metrics").fetchone()
    total_interactions = conn.execute("SELECT COALESCE(SUM(likes)+SUM(comments)+SUM(shares),0) as s FROM metrics").fetchone()
    pending_dms = conn.execute("SELECT COUNT(*) as c FROM direct_messages WHERE reply_status='pending'").fetchone()
    lib_count = conn.execute("SELECT COUNT(*) as c FROM material_library").fetchone()
    account_count = conn.execute("SELECT COUNT(*) as c FROM accounts WHERE status='active'").fetchone()
    conn.close()
    return {
        "candidates": candidates["c"] if candidates else 0,
        "approved": approved["c"] if approved else 0,
        "published": published["c"] if published else 0,
        "pending_comments": pending_comments["c"] if pending_comments else 0,
        "hot_alerts": hot_alerts["c"] if hot_alerts else 0,
        "material_pending": material_pending["c"] if material_pending else 0,
        "kb_entries": kb_count["c"] if kb_count else 0,
        "total_views": total_views["s"] if total_views else 0,
        "total_interactions": total_interactions["s"] if total_interactions else 0,
        "pending_dms": pending_dms["c"] if pending_dms else 0,
        "library_count": lib_count["c"] if lib_count else 0,
        "account_count": account_count["c"] if account_count else 0,
    }


def get_total_stats():
    conn = get_conn()
    total_views = conn.execute("SELECT COALESCE(SUM(views),0) as s FROM metrics").fetchone()
    total_likes = conn.execute("SELECT COALESCE(SUM(likes),0) as s FROM metrics").fetchone()
    total_comments = conn.execute("SELECT COALESCE(SUM(comments),0) as s FROM metrics").fetchone()
    total_shares = conn.execute("SELECT COALESCE(SUM(shares),0) as s FROM metrics").fetchone()
    content_count = conn.execute("SELECT COUNT(*) as c FROM contents WHERE status='published'").fetchone()
    conn.close()
    return {
        "views": total_views["s"] if total_views else 0,
        "likes": total_likes["s"] if total_likes else 0,
        "comments": total_comments["s"] if total_comments else 0,
        "shares": total_shares["s"] if total_shares else 0,
        "content_count": content_count["c"] if content_count else 0,
    }


def get_review_queue():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM contents WHERE review_status='pending' ORDER BY created_at DESC").fetchall()
    result = []
    for row in rows:
        d = dict(row)
        mats = get_materials(d["id"])
        d["materials"] = [dict(m) for m in mats]
        result.append(d)
    conn.close()
    return result


def update_review_status(cid, status):
    conn = get_conn()
    conn.execute("UPDATE contents SET review_status=? WHERE id=?", (status, cid))
    conn.commit()
    conn.close()


def get_publish_queue():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM contents WHERE review_status='approved' AND status != 'published' ORDER BY scheduled_time, created_at").fetchall()
    conn.close()
    return rows


def get_today_topics():
    conn = get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    rows = conn.execute("SELECT * FROM topics WHERE date(created_at)=? ORDER BY created_at DESC", (today,)).fetchall()
    conn.close()
    return rows


def get_recent_metrics():
    conn = get_conn()
    rows = conn.execute("SELECT m.*, c.title, c.platform, c.deconstruct_enabled FROM metrics m JOIN contents c ON m.content_id = c.id ORDER BY m.collected_at DESC LIMIT 20").fetchall()
    conn.close()
    return rows


def get_recent_comments():
    conn = get_conn()
    rows = conn.execute("SELECT i.*, c.title, c.platform FROM interactions i JOIN contents c ON i.content_id = c.id WHERE i.reply_status='pending' ORDER BY i.created_at DESC LIMIT 20").fetchall()
    conn.close()
    return rows


def get_calendar_data(year, month):
    conn = get_conn()
    rows = conn.execute("SELECT id, title, platform, status, scheduled_time, published_at FROM contents WHERE review_status='approved' ORDER BY created_at").fetchall()
    conn.close()
    return rows


def log_production(date_str, candidates=0, approved=0, published=0, kb_added=0):
    conn = get_conn()
    conn.execute("INSERT INTO production_log (log_date, candidates_generated, candidates_approved, candidates_published, knowledge_entries_added) VALUES (?,?,?,?,?)", (date_str, candidates, approved, published, kb_added))
    conn.commit()
    conn.close()


def get_flywheel_status():
    conn = get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    log = conn.execute("SELECT * FROM production_log WHERE log_date=? ORDER BY created_at DESC LIMIT 1", (today,)).fetchone()
    kb_today = conn.execute("SELECT COUNT(*) as c FROM knowledge_entries WHERE date(created_at)=?", (today,)).fetchone()
    kb_total = conn.execute("SELECT COUNT(*) as c FROM knowledge_entries").fetchone()
    conn.close()
    return {"today_log": dict(log) if log else None, "kb_today": kb_today["c"] if kb_today else 0, "kb_total": kb_total["c"] if kb_total else 0}
