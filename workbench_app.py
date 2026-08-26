"""
自媒体运营工作台 — Flask 后端 v3.0
新增：爆款跟踪+对标账号 / QR扫码绑定 / 私信管理 / IMA&Obsidian同步 / 运营总统计 / 单条拆解
"""
import sys
import os
import json
import uuid
import io
import time
import asyncio
import requests as http_requests
from pathlib import Path
from datetime import datetime
from flask import Flask, render_template, jsonify, request, send_file, Response, session, redirect, url_for
from functools import wraps

sys.path.insert(0, str(Path(__file__).parent))

from modules import db as base_db
from modules import ai_client
from workbench_db import (
    init_workbench_db, get_conn, get_setting, update_setting,
    get_all_settings, insert_material, update_material, get_materials,
    delete_materials_for_content, update_material_status,
    insert_knowledge, get_knowledge_entries,
    insert_hot_alert, get_hot_alerts, get_hot_alert, mark_hot_alert_deconstructed,
    get_dashboard_stats, get_total_stats, get_review_queue, update_review_status,
    get_publish_queue, get_today_topics, get_recent_metrics,
    get_recent_comments, get_calendar_data, log_production,
    get_flywheel_status,
    insert_account, get_accounts, get_account, unbind_account, rebind_account, delete_account,
    insert_schedule, get_schedules, update_schedule_status, delete_schedule,
    insert_library_material, get_library_materials, get_library_material,
    delete_library_material, assign_material_to_content,
    get_content_detail, get_all_contents, toggle_deconstruct,
    insert_competitor, get_competitors, delete_competitor,
    get_direct_messages, update_dm_reply, get_pending_dm_count,
    insert_qr_session, get_qr_session, update_qr_session_status,
)

try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False

app = Flask(__name__, template_folder="templates", static_folder="static")

# ===== 登录认证配置 =====
import hashlib
app.secret_key = os.environ.get("SECRET_KEY", os.urandom(32).hex())
# 默认管理员账号（可通过环境变量或设置页面修改）
DEFAULT_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
DEFAULT_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

def _hash_password(pwd):
    return hashlib.sha256(pwd.encode()).hexdigest()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user' not in session:
            if request.path.startswith('/api/'):
                return jsonify({"ok": False, "error": "未登录"}), 401
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated_function

# 全局登录验证（白名单：登录页、登录API、静态资源）
PUBLIC_PATHS = ['/login', '/api/login', '/api/auth/check', '/api/verify-reset-code', '/api/reset-password', '/api/forgot/send-code', '/api/forgot/reset-by-email', '/api/emergency-reset', '/static/']

@app.before_request
def check_auth():
    # 白名单路径直接放行
    for p in PUBLIC_PATHS:
        if request.path.startswith(p):
            return None
    # 登录验证
    if 'user' not in session:
        if request.path.startswith('/api/'):
            return jsonify({"ok": False, "error": "未登录", "code": 401}), 401
        return redirect(url_for('login_page'))
    return None

@app.route("/login")
def login_page():
    if 'user' in session:
        return redirect(url_for('index'))
    return render_template("login.html")

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.json or {}
    username = data.get("username", "")
    password = data.get("password", "")
    # 从settings读取账号密码（如果有设置的话）
    try:
        conn = get_conn()
        saved_user = conn.execute("SELECT value FROM settings WHERE key='admin_username'").fetchone()
        saved_pwd = conn.execute("SELECT value FROM settings WHERE key='admin_password'").fetchone()
        conn.close()
        u = saved_user['value'] if saved_user else DEFAULT_USERNAME
        p = saved_pwd['value'] if saved_pwd else _hash_password(DEFAULT_PASSWORD)
    except:
        u = DEFAULT_USERNAME
        p = _hash_password(DEFAULT_PASSWORD)
    if username == u and _hash_password(password) == p:
        session['user'] = username
        session.permanent = True
        return jsonify({"ok": True, "username": username})
    return jsonify({"ok": False, "error": "用户名或密码错误"}), 401


@app.route("/api/emergency-reset", methods=["POST"])
def api_emergency_reset():
    """紧急密码重置端点（临时，部署后移除）"""
    data = request.json or {}
    reset_key = data.get("key", "")
    if reset_key != "RESET_2026_SHUNCHI":
        return jsonify({"ok": False, "error": "无效的重置密钥"}), 403
    try:
        conn = get_conn()
        conn.execute("DELETE FROM settings WHERE key='admin_password'")
        conn.execute("DELETE FROM settings WHERE key='admin_username'")
        conn.commit()
        conn.close()
        return jsonify({"ok": True, "message": f"密码已重置为默认值 {DEFAULT_USERNAME} / {DEFAULT_PASSWORD}"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})

@app.route("/api/auth/check")
def api_auth_check():
    if 'user' in session:
        return jsonify({"ok": True, "username": session['user']})
    return jsonify({"ok": False}), 401

# 密码重置码（服务启动时生成，存在文件中）
import secrets
DATA_DIR = BASE_DIR / "data" if 'BASE_DIR' in dir() else Path(__file__).parent / "data"
RESET_CODE_FILE = DATA_DIR / "reset_code.txt"

def _get_reset_code():
    """获取当前重置码，如果不存在则生成"""
    try:
        if RESET_CODE_FILE.exists():
            return RESET_CODE_FILE.read_text().strip()
    except:
        pass
    code = secrets.token_urlsafe(12)
    try:
        RESET_CODE_FILE.parent.mkdir(parents=True, exist_ok=True)
        RESET_CODE_FILE.write_text(code)
    except:
        pass
    return code

@app.route("/api/verify-reset-code", methods=["POST"])
def api_verify_reset_code():
    """验证重置码（无需登录）"""
    data = request.json or {}
    code = (data.get("code") or "").strip()
    if not code:
        return jsonify({"ok": False, "error": "请输入重置码"}), 400
    valid_code = _get_reset_code()
    if code == valid_code:
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "重置码无效"}), 400

@app.route("/api/reset-password", methods=["POST"])
def api_reset_password():
    """通过重置码重置密码（无需登录）"""
    data = request.json or {}
    code = (data.get("code") or "").strip()
    new_pwd = data.get("new_password", "")
    if not code:
        return jsonify({"ok": False, "error": "重置码不能为空"}), 400
    if not new_pwd or len(new_pwd) < 6:
        return jsonify({"ok": False, "error": "密码至少6位"}), 400
    valid_code = _get_reset_code()
    if code != valid_code:
        return jsonify({"ok": False, "error": "重置码无效"}), 400
    # 更新密码
    new_hash = _hash_password(new_pwd)
    update_setting("admin_password", new_hash)
    # 重置后生成新的重置码（一次性）
    new_code = secrets.token_urlsafe(12)
    try:
        RESET_CODE_FILE.write_text(new_code)
    except:
        pass
    return jsonify({"ok": True})

# ========================

BASE_DIR = Path(__file__).parent
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

OBSIDIAN_VAULT = Path(r"C:\Users\10369\Documents\Obsidian Vault")

# IMA API config
IMA_CLIENT_ID = os.environ.get("IMA_CLIENT_ID", "your-ima-client-id")
IMA_API_KEY = os.environ.get("IMA_API_KEY", "your-ima-api-key")
IMA_BASE_URL = "https://ima.qq.com/openapi"
IMA_HEADERS = {
    "Content-Type": "application/json",
    "ima-openapi-clientid": IMA_CLIENT_ID,
    "ima-openapi-apikey": IMA_API_KEY,
}


@app.before_request
def ensure_db():
    base_db.init_db()
    init_workbench_db()


# ========== 页面 ==========
@app.route("/")
def index():
    return render_template("workbench.html")


# ========== 仪表盘 ==========
@app.route("/api/dashboard")
def api_dashboard():
    stats = get_dashboard_stats()
    fw = get_flywheel_status()
    return jsonify({"stats": stats, "flywheel": fw})


# ========== 内容创作 — 选题 ==========
@app.route("/api/topics")
def api_topics():
    rows = get_today_topics()
    return jsonify([dict(r) for r in rows])


@app.route("/api/topics/generate", methods=["POST"])
def api_generate_topics():
    try:
        cfg = ai_client.load_config()
        persona = cfg["content_strategy"]["persona"]
        keywords = cfg["content_strategy"]["keywords"]
        count = int(get_setting("daily_candidates", "10"))
        kb_entries = get_knowledge_entries()
        kb_context = "\n\n".join([f"## [{e['category']}] {e['title']}\n{e['content']}" for e in kb_entries])
        system = f"你是包装印刷行业的短视频内容策划专家。\n你必须严格遵循以下知识库内容来生成选题，不得脱离知识库定义的内容框架和方向。\n\n=== 知识库内容 ===\n{kb_context}\n\n=== 账号人设 ===\n{persona}"
        user = f"关键词池：{', '.join(keywords)}\n\n请严格基于知识库中的内容框架、爆款公式和可复用策略，生成{count}个选题。要求：\n1. 选题方向必须与知识库定义的内容栏目一致（产品展示/行业避坑/工厂实力/节日营销）\n2. 标题公式必须参考知识库中的爆款公式\n3. 分镜结构必须遵循知识库中的6镜头制\n4. 每个选题包含title, angle, content_type, platform, chapter_outline\n5. 内容类型限：产品展示/行业避坑/工厂实力/节日营销\n返回JSON数组。"
        topics = ai_client.chat_json(system, user)
        result = []
        for t in topics:
            tid = base_db.insert_topic(
                source="ai_auto", keyword=",".join(keywords[:3]),
                title=t.get("title", ""), angle=t.get("angle", ""),
                platform=t.get("platform", "douyin"), content_type=t.get("content_type", "产品展示"),
            )
            result.append({"id": tid, **t})
        return jsonify({"ok": True, "topics": result})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/topics/<int:tid>/confirm", methods=["POST"])
def api_confirm_topic(tid):
    try:
        conn = get_conn()
        topic = conn.execute("SELECT * FROM topics WHERE id=?", (tid,)).fetchone()
        conn.close()
        if not topic:
            return jsonify({"ok": False, "error": "选题不存在"}), 404
        cfg = ai_client.load_config()
        persona = cfg["content_strategy"]["persona"]
        tone = cfg["content_strategy"]["tone"]
        kb_entries = get_knowledge_entries()
        kb_context = "\n\n".join([f"## [{e['category']}] {e['title']}\n{e['content']}" for e in kb_entries])
        script = ai_client.generate_script_with_kb(topic["title"], topic["angle"], topic["content_type"], topic["platform"], persona, tone, kb_context)
        cid = base_db.insert_content(
            topic_id=tid, title=script.get("title", topic["title"]),
            body=script.get("body", ""), tags=json.dumps(script.get("tags", []), ensure_ascii=False),
            media_paths=script.get("image_prompts", []),
            media_type="image" if topic["platform"] == "xiaohongshu" else "video",
            platform=topic["platform"],
        )
        conn = get_conn()
        conn.execute("UPDATE contents SET script_text=? WHERE id=?", (script.get("body", ""), cid))
        conn.commit()
        conn.close()
        needs = generate_material_needs(script.get("body", ""), script.get("title", ""), topic["platform"])
        for i, need in enumerate(needs, 1):
            insert_material(cid, i, need["description"], need["duration"], need["method"])
        base_db.update_topic_status(tid, "scripted")
        update_review_status(cid, "pending")
        return jsonify({"ok": True, "content_id": cid, "script": script, "material_needs": needs})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/topics/replicate", methods=["POST"])
def api_replicate():
    data = request.json or {}
    title = data.get("title", "")
    platform = data.get("platform", "douyin")
    account = data.get("account", "")
    if not title:
        return jsonify({"ok": False, "error": "请提供对标标题"}), 400
    try:
        cfg = ai_client.load_config()
        persona = cfg["content_strategy"]["persona"]
        tone = cfg["content_strategy"]["tone"]
        deconstruct = replicate_and_deconstruct(title, persona)
        tid = base_db.insert_topic(source="replicate", keyword=account, title=deconstruct["new_title"], angle=deconstruct["angle"], platform=platform, content_type="深度分析")
        script = ai_client.generate_script(deconstruct["new_title"], deconstruct["angle"], "深度分析", platform, persona, tone)
        cid = base_db.insert_content(topic_id=tid, title=script.get("title", deconstruct["new_title"]), body=script.get("body", ""), tags=json.dumps(script.get("tags", []), ensure_ascii=False), media_paths=script.get("image_prompts", []), media_type="image" if platform == "xiaohongshu" else "video", platform=platform)
        conn = get_conn()
        conn.execute("UPDATE contents SET script_text=? WHERE id=?", (script.get("body", ""), cid))
        conn.commit()
        conn.close()
        needs = generate_material_needs(script.get("body", ""), script.get("title", ""), platform)
        for i, need in enumerate(needs, 1):
            insert_material(cid, i, need["description"], need["duration"], need["method"])
        base_db.update_topic_status(tid, "scripted")
        update_review_status(cid, "pending")
        insert_knowledge("competitor", f"跟拍：{title}", deconstruct.get("framework", ""), source=account)
        return jsonify({"ok": True, "content_id": cid, "deconstruction": deconstruct, "script": script, "material_needs": needs})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ========== 内容创作 — 审核+预览+重新生成 ==========
@app.route("/api/contents/review")
def api_review_queue():
    rows = get_review_queue()
    return jsonify([dict(r) for r in rows])


@app.route("/api/contents/<int:cid>/detail")
def api_content_detail(cid):
    detail = get_content_detail(cid)
    if not detail:
        return jsonify({"ok": False, "error": "内容不存在"}), 404
    return jsonify(detail)


@app.route("/api/contents/<int:cid>/regenerate", methods=["POST"])
def api_regenerate_content(cid):
    try:
        conn = get_conn()
        content = conn.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
        topic = None
        if content and content["topic_id"]:
            topic = conn.execute("SELECT * FROM topics WHERE id=?", (content["topic_id"],)).fetchone()
        conn.close()
        if not content:
            return jsonify({"ok": False, "error": "内容不存在"}), 404
        if not topic:
            return jsonify({"ok": False, "error": "关联选题不存在"}), 400
        cfg = ai_client.load_config()
        persona = cfg["content_strategy"]["persona"]
        tone = cfg["content_strategy"]["tone"]
        script = ai_client.generate_script(topic["title"], topic["angle"], topic["content_type"], topic["platform"], persona, tone)
        conn = get_conn()
        conn.execute("UPDATE contents SET title=?, body=?, tags=?, script_text=?, review_status='pending' WHERE id=?", (script.get("title", content["title"]), script.get("body", ""), json.dumps(script.get("tags", []), ensure_ascii=False), script.get("body", ""), cid))
        conn.commit()
        conn.close()
        delete_materials_for_content(cid)
        needs = generate_material_needs(script.get("body", ""), script.get("title", ""), topic["platform"])
        for i, need in enumerate(needs, 1):
            insert_material(cid, i, need["description"], need["duration"], need["method"])
        return jsonify({"ok": True, "content_id": cid, "script": script, "material_needs": needs})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/contents/batch-regenerate", methods=["POST"])
def api_batch_regenerate():
    data = request.json or {}
    cids = data.get("content_ids", [])
    if not cids:
        return jsonify({"ok": False, "error": "请选择要重新生成的内容"}), 400
    results = []
    for cid in cids:
        conn = get_conn()
        content = conn.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
        topic = None
        if content and content["topic_id"]:
            topic = conn.execute("SELECT * FROM topics WHERE id=?", (content["topic_id"],)).fetchone()
        conn.close()
        if not content or not topic:
            results.append({"content_id": cid, "ok": False, "error": "选题不存在"})
            continue
        try:
            cfg = ai_client.load_config()
            persona = cfg["content_strategy"]["persona"]
            tone = cfg["content_strategy"]["tone"]
            script = ai_client.generate_script(topic["title"], topic["angle"], topic["content_type"], topic["platform"], persona, tone)
            conn = get_conn()
            conn.execute("UPDATE contents SET title=?, body=?, tags=?, script_text=?, review_status='pending' WHERE id=?", (script.get("title", ""), script.get("body", ""), json.dumps(script.get("tags", []), ensure_ascii=False), script.get("body", ""), cid))
            conn.commit()
            conn.close()
            delete_materials_for_content(cid)
            needs = generate_material_needs(script.get("body", ""), script.get("title", ""), topic["platform"])
            for i, need in enumerate(needs, 1):
                insert_material(cid, i, need["description"], need["duration"], need["method"])
            results.append({"content_id": cid, "ok": True, "title": script.get("title", "")})
        except Exception as e:
            results.append({"content_id": cid, "ok": False, "error": str(e)})
    success = sum(1 for r in results if r["ok"])
    return jsonify({"ok": True, "total": len(cids), "success": success, "results": results})


@app.route("/api/contents/<int:cid>/approve", methods=["POST"])
def api_approve(cid):
    update_review_status(cid, "approved")
    conn = get_conn()
    conn.execute("UPDATE contents SET status='ready' WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    issues = run_compliance_check(cid)
    conn = get_conn()
    conn.execute("UPDATE contents SET compliance_passed=? WHERE id=?", (1 if not issues else 0, cid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "compliance_issues": issues})


@app.route("/api/contents/<int:cid>/reject", methods=["POST"])
def api_reject(cid):
    update_review_status(cid, "rejected")
    return jsonify({"ok": True})


@app.route("/api/contents/<int:cid>/materials")
def api_get_materials(cid):
    rows = get_materials(cid)
    return jsonify([dict(r) for r in rows])


@app.route("/api/contents/<int:cid>/upload-material", methods=["POST"])
def api_upload_material(cid):
    data = request.json or {}
    mid = data.get("material_id")
    file_path = data.get("file_path", "")
    method = data.get("method", "real")
    if mid:
        update_material(mid, file_path, method)
    update_material_status(cid)
    mats = get_materials(cid)
    return jsonify({"ok": True, "materials": [dict(m) for m in mats]})


@app.route("/api/contents/<int:cid>/assign-material", methods=["POST"])
def api_assign_material(cid):
    data = request.json or {}
    lib_mid = data.get("library_material_id")
    material_id = data.get("material_id")
    if not lib_mid:
        return jsonify({"ok": False, "error": "请选择素材库中的素材"}), 400
    ok = assign_material_to_content(lib_mid, cid, material_id)
    if ok:
        mats = get_materials(cid)
        return jsonify({"ok": True, "materials": [dict(m) for m in mats]})
    return jsonify({"ok": False, "error": "素材不存在"}), 404


@app.route("/api/contents/<int:cid>/compliance")
def api_compliance(cid):
    issues = run_compliance_check(cid)
    return jsonify({"ok": True, "issues": issues, "passed": len(issues) == 0})


@app.route("/api/contents/<int:cid>/toggle-deconstruct", methods=["POST"])
def api_toggle_deconstruct(cid):
    new_val = toggle_deconstruct(cid)
    return jsonify({"ok": True, "deconstruct_enabled": new_val})


@app.route("/api/contents/<int:cid>/update-script", methods=["POST"])
def api_update_script(cid):
    data = request.json or {}
    script = data.get("script", "")
    if not script:
        return jsonify({"ok": False, "error": "文案不能为空"}), 400
    conn = get_conn()
    conn.execute("UPDATE contents SET script_text=?, body=? WHERE id=?", (script, script, cid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/contents/<int:cid>/deconstruct", methods=["POST"])
def api_deconstruct_content(cid):
    try:
        conn = get_conn()
        content = conn.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
        conn.close()
        if not content:
            return jsonify({"ok": False, "error": "内容不存在"}), 404
        metrics_row = get_conn().execute("SELECT * FROM metrics WHERE content_id=?", (cid,)).fetchone()
        metrics_data = {"views": metrics_row["views"] if metrics_row else 0, "likes": metrics_row["likes"] if metrics_row else 0, "comments": metrics_row["comments"] if metrics_row else 0}
        result = deconstruct_hot_content(content["title"], content["script_text"] or content["body"] or "", metrics_data)
        insert_knowledge("deconstruction", f"内容拆解：{content['title']}", json.dumps(result, ensure_ascii=False), source="manual_ops", metadata={"content_id": cid, "metrics": metrics_data})
        conn = get_conn()
        conn.execute("UPDATE contents SET deconstruct_enabled=1 WHERE id=?", (cid,))
        conn.commit()
        conn.close()
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ========== 爆款跟踪 + 对标账号 ==========
@app.route("/api/hot-alerts")
def api_hot_alerts():
    rows = get_hot_alerts()
    return jsonify([dict(r) for r in rows])


@app.route("/api/hot-alerts/<int:aid>/replicate", methods=["POST"])
def api_replicate_hot(aid):
    alert = get_hot_alert(aid)
    if not alert:
        return jsonify({"ok": False, "error": "预警不存在"}), 404
    title = alert["title"]
    platform = alert["platform"] or "douyin"
    account = alert["account"] or ""
    try:
        cfg = ai_client.load_config()
        persona = cfg["content_strategy"]["persona"]
        tone = cfg["content_strategy"]["tone"]
        deconstruct = replicate_and_deconstruct(title, persona)
        tid = base_db.insert_topic(source="replicate_hot", keyword=account, title=deconstruct["new_title"], angle=deconstruct["angle"], platform=platform, content_type="深度分析")
        script = ai_client.generate_script(deconstruct["new_title"], deconstruct["angle"], "深度分析", platform, persona, tone)
        cid = base_db.insert_content(topic_id=tid, title=script.get("title", deconstruct["new_title"]), body=script.get("body", ""), tags=json.dumps(script.get("tags", []), ensure_ascii=False), media_paths=script.get("image_prompts", []), media_type="image" if platform == "xiaohongshu" else "video", platform=platform)
        conn = get_conn()
        conn.execute("UPDATE contents SET script_text=? WHERE id=?", (script.get("body", ""), cid))
        conn.commit()
        conn.close()
        needs = generate_material_needs(script.get("body", ""), script.get("title", ""), platform)
        for i, need in enumerate(needs, 1):
            insert_material(cid, i, need["description"], need["duration"], need["method"])
        base_db.update_topic_status(tid, "scripted")
        update_review_status(cid, "pending")
        insert_knowledge("competitor", f"跟拍：{title}", deconstruct.get("framework", ""), source=account)
        mark_hot_alert_deconstructed(aid)
        return jsonify({"ok": True, "content_id": cid, "deconstruction": deconstruct, "script": script, "material_needs": needs})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/hot-alerts/<int:aid>/deconstruct", methods=["POST"])
def api_deconstruct_hot(aid):
    alert = get_hot_alert(aid)
    if not alert:
        return jsonify({"ok": False, "error": "预警不存在"}), 404
    conn = get_conn()
    content = None
    if alert["content_id"]:
        content = conn.execute("SELECT * FROM contents WHERE id=?", (alert["content_id"],)).fetchone()
    conn.close()
    title = alert["title"]
    script_text = content["script_text"] if content else ""
    metrics_data = json.loads(alert["metrics"]) if alert["metrics"] else {}
    try:
        result = deconstruct_hot_content(title, script_text, metrics_data)
        mark_hot_alert_deconstructed(aid)
        insert_knowledge("deconstruction", f"爆款拆解：{title}", json.dumps(result, ensure_ascii=False), source="manual_deconstruct", metadata={"alert_id": aid, "metrics": metrics_data})
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/competitors")
def api_competitors():
    rows = get_competitors()
    return jsonify([dict(r) for r in rows])


@app.route("/api/competitors", methods=["POST"])
def api_add_competitor():
    data = request.json or {}
    platform = data.get("platform", "")
    account_name = data.get("account_name", "")
    nickname = data.get("nickname", "")
    notes = data.get("notes", "")
    if not platform or not account_name:
        return jsonify({"ok": False, "error": "平台和账号名不能为空"}), 400
    cid = insert_competitor(platform, account_name, nickname, notes)
    return jsonify({"ok": True, "competitor_id": cid})


@app.route("/api/competitors/<int:cid>", methods=["DELETE"])
def api_delete_competitor(cid):
    delete_competitor(cid)
    return jsonify({"ok": True})


# ========== 一键发布 + QR扫码绑定 ==========
@app.route("/api/publish/queue")
def api_publish_queue():
    rows = get_publish_queue()
    return jsonify([dict(r) for r in rows])


@app.route("/api/accounts")
def api_accounts():
    platform = request.args.get("platform")
    rows = get_accounts(platform)
    return jsonify([dict(r) for r in rows])


# ====== 账号绑定（浏览器登录态模式） ======
# 每个账号有独立的 browser profile 目录
# 绑定流程：启动浏览器 → 用户扫码登录 → 确认绑定 → 保存 profile 路径
from pathlib import Path
import threading

BROWSER_PROFILES_DIR = Path(r'e:\软件安装\TRAE SOLO CN\6a8b09fd904a53bc3cd23ee9\auto-content\browser_profiles')
BROWSER_PROFILES_DIR.mkdir(parents=True, exist_ok=True)

# 活跃的登录会话 {session_id: {platform, account_name, profile_dir, browser_process_info}}
_active_login_sessions = {}
_login_sessions_lock = threading.Lock()


def _get_platform_login_url(platform):
    """获取各平台创作者平台登录页URL"""
    urls = {
        'douyin': 'https://creator.douyin.com/',
        'xiaohongshu': 'https://creator.xiaohongshu.com/',
        'shipinhao': 'https://channels.weixin.qq.com/',
    }
    return urls.get(platform, '')


@app.route("/api/accounts/start-login", methods=["POST"])
def api_start_login():
    """启动浏览器登录会话"""
    data = request.json or {}
    platform = data.get("platform", "")
    account_name = data.get("account_name", "")
    nickname = data.get("nickname", "")

    if not platform or not account_name:
        return jsonify({"ok": False, "error": "平台和账号名不能为空"}), 400

    if not _get_platform_login_url(platform):
        return jsonify({"ok": False, "error": f"不支持的平台: {platform}"}), 400

    session_id = f"login_{int(time.time())}_{uuid.uuid4().hex[:8]}"
    profile_dir = BROWSER_PROFILES_DIR / f"{platform}_{account_name}_{session_id.split('_')[-1]}"
    profile_dir.mkdir(parents=True, exist_ok=True)

    login_url = _get_platform_login_url(platform)

    # 启动浏览器子进程
    import subprocess
    import sys as _sys

    launcher_script = Path(r'e:\软件安装\TRAE SOLO CN\6a8b09fd904a53bc3cd23ee9\auto-content\browser_launcher.py')

    try:
        proc = subprocess.Popen(
            [_sys.executable, str(launcher_script), str(profile_dir), login_url],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if hasattr(subprocess, 'CREATE_NEW_PROCESS_GROUP') else 0,
        )
    except Exception as e:
        return jsonify({"ok": False, "error": f"启动浏览器失败: {str(e)}"}), 500

    with _login_sessions_lock:
        _active_login_sessions[session_id] = {
            'platform': platform,
            'account_name': account_name,
            'nickname': nickname,
            'profile_dir': str(profile_dir),
            'login_url': login_url,
            'status': 'running',
            'created_at': time.time(),
            'pid': proc.pid,
        }

    return jsonify({
        "ok": True,
        "session_id": session_id,
        "platform": platform,
        "login_url": login_url,
        "profile_dir": str(profile_dir),
        "message": "浏览器已启动，请在浏览器中扫码登录，登录完成后点击确认绑定"
    })


@app.route("/api/accounts/confirm-login/<session_id>", methods=["POST"])
def api_confirm_login(session_id):
    """确认登录成功，保存账号"""
    with _login_sessions_lock:
        session = _active_login_sessions.get(session_id)

    if not session:
        return jsonify({"ok": False, "error": "登录会话不存在"}), 404

    platform = session['platform']
    account_name = session['account_name']
    nickname = session.get('nickname', '')
    profile_dir = session['profile_dir']

    # 插入账号记录，保存 profile 路径到 session_dir 字段
    aid = insert_account(platform, account_name, nickname, profile_dir, "浏览器登录态绑定")

    # 标记会话完成
    with _login_sessions_lock:
        session['status'] = 'completed'
        session['account_id'] = aid

    return jsonify({
        "ok": True,
        "account_id": aid,
        "platform": platform,
        "account_name": account_name,
        "nickname": nickname,
        "profile_dir": profile_dir,
        "message": "账号绑定成功，登录态已保存"
    })


@app.route("/api/accounts/login-status/<session_id>")
def api_login_status(session_id):
    """查询登录会话状态"""
    with _login_sessions_lock:
        session = _active_login_sessions.get(session_id)
    if not session:
        return jsonify({"status": "not_found"})
    return jsonify({
        "status": session.get('status', 'unknown'),
        "platform": session.get('platform'),
        "account_name": session.get('account_name'),
    })


@app.route("/api/accounts/<int:aid>/unbind", methods=["POST"])
def api_unbind_account(aid):
    unbind_account(aid)
    return jsonify({"ok": True})


@app.route("/api/accounts/<int:aid>/rebind", methods=["POST"])
def api_rebind_account(aid):
    rebind_account(aid)
    return jsonify({"ok": True})


@app.route("/api/accounts/<int:aid>", methods=["DELETE"])
def api_delete_account(aid):
    delete_account(aid)
    return jsonify({"ok": True})


@app.route("/api/schedules")
def api_schedules():
    content_id = request.args.get("content_id", type=int)
    rows = get_schedules(content_id)
    return jsonify([dict(r) for r in rows])


@app.route("/api/publish/<int:cid>/schedule", methods=["POST"])
def api_schedule_publish(cid):
    data = request.json or {}
    account_id = data.get("account_id")
    scheduled_time = data.get("scheduled_time", "")
    if not account_id or not scheduled_time:
        return jsonify({"ok": False, "error": "账号和发布时间不能为空"}), 400
    sid = insert_schedule(cid, account_id, scheduled_time)
    conn = get_conn()
    conn.execute("UPDATE contents SET scheduled_time=? WHERE id=?", (scheduled_time, cid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "schedule_id": sid})


@app.route("/api/publish/<int:cid>/now", methods=["POST"])
def api_publish_now(cid):
    try:
        conn = get_conn()
        content = conn.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
        conn.close()
        if not content:
            return jsonify({"ok": False, "error": "内容不存在"}), 404
        issues = run_compliance_check(cid)
        if issues:
            return jsonify({"ok": False, "error": "合规检查未通过", "issues": issues}), 400
        try:
            from modules import publisher
            publisher.run_publishing()
        except Exception as pe:
            return jsonify({"ok": False, "error": f"发布模块异常: {pe}"}), 500
        return jsonify({"ok": True, "message": "发布任务已触发"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/calendar")
def api_calendar():
    now = datetime.now()
    year = request.args.get("year", now.year, type=int)
    month = request.args.get("month", now.month, type=int)
    rows = get_calendar_data(year, month)
    return jsonify([dict(r) for r in rows])


# ========== 素材中心 ==========
@app.route("/api/materials")
def api_materials():
    file_type = request.args.get("file_type")
    platform = request.args.get("platform")
    rows = get_library_materials(file_type, platform)
    return jsonify([dict(r) for r in rows])


@app.route("/api/materials/upload", methods=["POST"])
def api_upload_library_material():
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "未提供文件"}), 400
    file = request.files["file"]
    if not file.filename:
        return jsonify({"ok": False, "error": "文件名为空"}), 400
    filename = file.filename
    safe_path = UPLOAD_DIR / filename
    file.save(str(safe_path))
    ext = Path(filename).suffix.lower()
    file_type = "video" if ext in (".mp4", ".mov", ".avi", ".mkv") else "image" if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp") else "audio" if ext in (".mp3", ".wav", ".aac") else "other"
    file_size = safe_path.stat().st_size
    platform = request.form.get("platform", "通用")
    description = request.form.get("description", "")
    duration = request.form.get("duration", "")
    mid = insert_library_material(name=filename, file_path=str(safe_path), file_type=file_type, platform=platform, duration=duration, description=description, file_size=file_size)
    return jsonify({"ok": True, "material_id": mid, "file_type": file_type})


@app.route("/api/materials/<int:mid>", methods=["DELETE"])
def api_delete_library_material(mid):
    delete_library_material(mid)
    return jsonify({"ok": True})


@app.route("/api/materials/<int:mid>/assign", methods=["POST"])
def api_assign_library_material(mid):
    data = request.json or {}
    content_id = data.get("content_id")
    material_id = data.get("material_id")
    if not content_id:
        return jsonify({"ok": False, "error": "缺少内容ID"}), 400
    ok = assign_material_to_content(mid, content_id, material_id)
    if ok:
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "素材不存在"}), 404


# ========== 运营看板 ==========
@app.route("/api/ops/total-stats")
def api_total_stats():
    return jsonify(get_total_stats())


@app.route("/api/metrics")
def api_metrics():
    rows = get_recent_metrics()
    return jsonify([dict(r) for r in rows])


@app.route("/api/metrics/fetch-real", methods=["POST"])
def api_fetch_real_metrics():
    """从平台后台抓取真实数据（需要账号已绑定且有登录态）"""
    data = request.json or {}
    account_id = data.get("account_id")
    platform = data.get("platform", "")

    if not account_id and not platform:
        return jsonify({"ok": False, "error": "请指定账号或平台"}), 400

    conn = get_conn()

    # 获取账号的profile目录
    if account_id:
        acc = conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not acc:
            conn.close()
            return jsonify({"ok": False, "error": "账号不存在"}), 404
        profile_dir = acc["session_dir"]
        platform = acc["platform"]
    else:
        # 按平台找第一个活跃账号
        acc = conn.execute(
            "SELECT * FROM accounts WHERE platform=? AND status='active' AND session_dir IS NOT NULL AND session_dir != '' LIMIT 1",
            (platform,)
        ).fetchone()
        if not acc:
            conn.close()
            return jsonify({"ok": False, "error": f"没有已绑定的{platform}账号或登录态未保存"}), 400
        profile_dir = acc["session_dir"]

    conn.close()

    if not profile_dir or not Path(profile_dir).exists():
        return jsonify({"ok": False, "error": "登录态目录不存在，请重新绑定账号"}), 400

    # 在后台线程中执行数据采集（避免阻塞）
    import threading

    def _do_fetch():
        try:
            import subprocess
            import sys as _sys
            collector_script = Path(r'e:\软件安装\TRAE SOLO CN\6a8b09fd904a53bc3cd23ee9\auto-content\run_collector.py')
            proc = subprocess.run(
                [_sys.executable, str(collector_script), str(profile_dir), platform],
                capture_output=True, text=True, timeout=300
            )
            print(f"[数据采集] 完成: {proc.stdout[-500:] if proc.stdout else '无输出'}")
            if proc.stderr:
                print(f"[数据采集] 错误: {proc.stderr[-500:]}")
        except Exception as e:
            print(f"[数据采集] 异常: {e}")

    # 启动采集线程
    t = threading.Thread(target=_do_fetch, daemon=True)
    t.start()

    return jsonify({
        "ok": True,
        "message": "数据采集中，浏览器将自动打开，完成后数据会自动更新",
        "platform": platform,
    })


@app.route("/api/comments")
def api_comments():
    rows = get_recent_comments()
    return jsonify([dict(r) for r in rows])


@app.route("/api/comments/<int:iid>/adopt", methods=["POST"])
def api_adopt_reply(iid):
    base_db.update_reply(iid, status="approved")
    return jsonify({"ok": True})


@app.route("/api/comments/<int:iid>/edit", methods=["POST"])
def api_edit_reply(iid):
    data = request.json or {}
    reply = data.get("reply", "")
    base_db.update_reply(iid, reply, "approved")
    return jsonify({"ok": True})


# ========== 私信 ==========
@app.route("/api/dm")
def api_dms():
    rows = get_direct_messages()
    return jsonify([dict(r) for r in rows])


@app.route("/api/dm/collect", methods=["POST"])
def api_collect_dms():
    """从平台创作者后台采集真实私信数据"""
    data = request.json or {}
    platform = data.get("platform", "douyin")
    account_name = data.get("account_name", "")

    # 查找对应的浏览器profile
    profile_dir = BROWSER_PROFILES_DIR / f"{platform}_{account_name}" if account_name else None
    if not profile_dir or not profile_dir.exists():
        # 尝试找该平台的任意profile
        profiles = list(BROWSER_PROFILES_DIR.glob(f"{platform}_*"))
        if not profiles:
            return jsonify({"ok": False, "error": f"未找到{platform}平台的已绑定账号，请先绑定账号"}), 400
        profile_dir = profiles[0]

    try:
        from modules.data_collector import fetch_dms
        dms = asyncio.run(fetch_dms(profile_dir, platform))

        # 存入数据库（去重）
        conn = get_conn()
        new_count = 0
        for dm in dms:
            existing = conn.execute(
                "SELECT id FROM direct_messages WHERE platform=? AND sender_name=? AND content=?",
                (dm["platform"], dm["sender_name"], dm["content"])
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO direct_messages (platform, sender_name, content, reply_status) VALUES (?,?,?,'pending')",
                    (dm["platform"], dm["sender_name"], dm["content"])
                )
                new_count += 1
        conn.commit()
        conn.close()

        return jsonify({"ok": True, "collected": len(dms), "new": new_count, "message": f"采集到{len(dms)}条私信，新增{new_count}条"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/dm/<int:dmid>/reply", methods=["POST"])
def api_reply_dm(dmid):
    data = request.json or {}
    reply = data.get("reply", "")
    if not reply:
        return jsonify({"ok": False, "error": "回复内容不能为空"}), 400
    update_dm_reply(dmid, reply, "replied")
    return jsonify({"ok": True})


# ========== 知识库 + 外接 ==========
@app.route("/api/knowledge")
def api_knowledge():
    category = request.args.get("category")
    rows = get_knowledge_entries(category)
    return jsonify([dict(r) for r in rows])


@app.route("/api/knowledge", methods=["POST"])
def api_add_knowledge():
    data = request.json or {}
    insert_knowledge(data.get("category", "sop"), data.get("title", ""), data.get("content", ""), data.get("source", ""))
    return jsonify({"ok": True})


@app.route("/api/knowledge/<int:kid>", methods=["DELETE"])
def api_delete_knowledge(kid):
    try:
        conn = get_conn()
        conn.execute("DELETE FROM knowledge_entries WHERE id=?", (kid,))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/knowledge/sync-ima", methods=["POST"])
def api_sync_ima():
    try:
        resp = http_requests.post(f"{IMA_BASE_URL}/wiki/v1/get_addable_knowledge_base_list", headers=IMA_HEADERS, json={"cursor": "", "limit": 50}, timeout=10)
        data = resp.json()
        if data.get("code") == 0:
            bases = data.get("data", {}).get("addable_knowledge_base_list", [])
            return jsonify({"ok": True, "bases": [{"id": b.get("id", ""), "name": b.get("name", "未命名")} for b in bases]})
        return jsonify({"ok": False, "error": f"IMA API错误: {data}"}), 500
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/knowledge/import-ima", methods=["POST"])
def api_import_ima():
    data = request.json or {}
    kb_id = data.get("kb_id", "")
    if not kb_id:
        return jsonify({"ok": False, "error": "请选择知识库"}), 400
    try:
        resp = http_requests.post(f"{IMA_BASE_URL}/wiki/v1/get_knowledge_list", headers=IMA_HEADERS, json={"knowledge_base_id": kb_id, "cursor": "", "limit": 50}, timeout=10)
        result = resp.json()
        items = result.get("data", {}).get("knowledge_list", []) if result.get("code") == 0 else []
        imported = 0
        for item in items:
            title = item.get("title", "未命名")
            content = item.get("summary", "") or item.get("content", "") or title
            insert_knowledge("ima_sync", title, content, source="IMA知识库")
            imported += 1
        if imported == 0:
            insert_knowledge("ima_sync", f"IMA知识库({kb_id[:8]}...)", "已连接IMA知识库，但API未返回条目详情。可在IMA中查看完整内容。", source="IMA知识库")
            imported = 1
        return jsonify({"ok": True, "imported": imported})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/knowledge/sync-obsidian", methods=["POST"])
def api_sync_obsidian():
    if not OBSIDIAN_VAULT.exists():
        return jsonify({"ok": False, "error": "Obsidian vault未找到"}), 404
    notes = []
    for md in OBSIDIAN_VAULT.rglob("*.md"):
        try:
            content = md.read_text(encoding="utf-8")
            notes.append({"title": md.stem, "path": str(md.relative_to(OBSIDIAN_VAULT)), "preview": content[:200]})
        except:
            pass
    return jsonify({"ok": True, "notes": notes})


@app.route("/api/knowledge/import-obsidian", methods=["POST"])
def api_import_obsidian():
    data = request.json or {}
    paths = data.get("paths", [])
    if not paths:
        return jsonify({"ok": False, "error": "请选择要导入的笔记"}), 400
    imported = 0
    for p in paths:
        full_path = OBSIDIAN_VAULT / p
        if full_path.exists() and full_path.suffix == ".md":
            content = full_path.read_text(encoding="utf-8")
            insert_knowledge("obsidian_sync", full_path.stem, content, source=f"Obsidian:{p}")
            imported += 1
    return jsonify({"ok": True, "imported": imported})


# ========== 设置 ==========
@app.route("/api/settings")
def api_settings():
    return jsonify(get_all_settings())


@app.route("/api/settings", methods=["POST"])
def api_update_settings():
    data = request.json or {}
    for k, v in data.items():
        update_setting(k, str(v))
    return jsonify({"ok": True})


@app.route("/api/change-password", methods=["POST"])
def api_change_password():
    data = request.json or {}
    old_pwd = data.get("old_password", "")
    new_pwd = data.get("new_password", "")
    if not old_pwd or not new_pwd:
        return jsonify({"ok": False, "error": "密码不能为空"}), 400
    if len(new_pwd) < 6:
        return jsonify({"ok": False, "error": "新密码至少6位"}), 400
    # 验证旧密码
    try:
        conn = get_conn()
        saved_pwd = conn.execute("SELECT value FROM settings WHERE key='admin_password'").fetchone()
        conn.close()
        current_pwd = saved_pwd['value'] if saved_pwd else _hash_password(DEFAULT_PASSWORD)
    except:
        current_pwd = _hash_password(DEFAULT_PASSWORD)
    if _hash_password(old_pwd) != current_pwd:
        return jsonify({"ok": False, "error": "当前密码错误"}), 400
    # 更新密码
    new_hash = _hash_password(new_pwd)
    update_setting("admin_password", new_hash)
    return jsonify({"ok": True})


# ========== 邮箱验证码找回密码 ==========

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import random

_verification_codes = {}  # {email: {"code": "123456", "expires": timestamp}}
_verification_lock = threading.Lock()

def _get_smtp_config():
    """获取SMTP邮箱配置"""
    try:
        conn = get_conn()
        config = {}
        for key in ['smtp_host', 'smtp_port', 'smtp_user', 'smtp_password', 'smtp_from', 'admin_email']:
            row = conn.execute(f"SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            config[key] = row['value'] if row else ""
        conn.close()
        return config
    except:
        return {}

def _send_verification_email(to_email, code):
    """发送验证码邮件"""
    config = _get_smtp_config()
    if not config.get('smtp_host') or not config.get('smtp_user'):
        return False, "未配置SMTP邮箱"
    try:
        msg = MIMEMultipart()
        msg['From'] = config.get('smtp_from') or config.get('smtp_user')
        msg['To'] = to_email
        msg['Subject'] = "【内容运营工作台】密码重置验证码"

        body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto;">
            <div style="background: linear-gradient(135deg, #6C5CE7, #8B7CFE); padding: 30px; border-radius: 12px 12px 0 0; color: white; text-align: center;">
                <h2 style="margin: 0; font-size: 20px;">内容运营工作台</h2>
                <p style="margin: 8px 0 0; opacity: 0.9; font-size: 13px;">密码重置验证</p>
            </div>
            <div style="background: #f9fafb; padding: 30px; border-radius: 0 0 12px 12px;">
                <p style="color: #374151; font-size: 14px; margin: 0 0 16px;">您好，</p>
                <p style="color: #374151; font-size: 14px; margin: 0 0 20px;">您正在申请重置密码，请在页面中输入以下验证码：</p>
                <div style="background: white; border: 2px solid #6C5CE7; border-radius: 10px; padding: 20px; text-align: center; margin-bottom: 20px;">
                    <span style="font-size: 32px; font-weight: bold; color: #6C5CE7; letter-spacing: 8px;">{code}</span>
                </div>
                <p style="color: #6b7280; font-size: 12px; margin: 0;">验证码有效期 10 分钟，请勿泄露给他人。</p>
                <p style="color: #6b7280; font-size: 12px; margin: 8px 0 0;">如果不是您本人操作，请忽略此邮件。</p>
            </div>
        </div>
        """
        msg.attach(MIMEText(body, 'html', 'utf-8'))

        host = config['smtp_host']
        port = int(config.get('smtp_port', '465'))
        user = config['smtp_user']
        pwd = config['smtp_password']

        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=30)
        else:
            server = smtplib.SMTP(host, port, timeout=30)
            server.starttls()

        server.login(user, pwd)
        server.sendmail(msg['From'], [to_email], msg.as_string())
        server.quit()
        return True, ""
    except Exception as e:
        return False, str(e)

@app.route("/api/forgot/send-code", methods=["POST"])
def api_forgot_send_code():
    """（无需登录）发送邮箱验证码"""
    data = request.json or {}
    email = (data.get("email") or "").strip()
    if not email:
        return jsonify({"ok": False, "error": "请输入邮箱"}), 400
    # 验证邮箱是否是管理员绑定的邮箱
    try:
        conn = get_conn()
        saved_email = conn.execute("SELECT value FROM settings WHERE key='admin_email'").fetchone()
        conn.close()
        admin_email = saved_email['value'] if saved_email else ""
    except:
        admin_email = ""
    if not admin_email:
        return jsonify({"ok": False, "error": "未设置找回邮箱，请联系管理员"}), 400
    if email.lower() != admin_email.lower():
        return jsonify({"ok": False, "error": "该邮箱未绑定账号"}), 400
    # 生成6位验证码
    code = str(random.randint(100000, 999999))
    expires = time.time() + 600  # 10分钟有效
    # 频率限制：60秒内不能重复发
    with _verification_lock:
        existing = _verification_codes.get(email)
        if existing and time.time() - existing.get('sent_at', 0) < 60:
            return jsonify({"ok": False, "error": "发送太频繁，请60秒后再试"}), 400
        _verification_codes[email] = {"code": code, "expires": expires, "sent_at": time.time()}
    # 发送邮件
    success, err = _send_verification_email(email, code)
    if not success:
        return jsonify({"ok": False, "error": f"邮件发送失败：{err}"}), 500
    return jsonify({"ok": True, "message": "验证码已发送，请查收邮件", "expires_in": 600})

@app.route("/api/forgot/reset-by-email", methods=["POST"])
def api_forgot_reset_by_email():
    """（无需登录）通过邮箱验证码重置密码"""
    data = request.json or {}
    email = (data.get("email") or "").strip()
    code = (data.get("code") or "").strip()
    new_pwd = data.get("new_password", "")
    if not email or not code or not new_pwd:
        return jsonify({"ok": False, "error": "参数不完整"}), 400
    if len(new_pwd) < 6:
        return jsonify({"ok": False, "error": "新密码至少6位"}), 400
    # 验证验证码
    with _verification_lock:
        record = _verification_codes.get(email)
        if not record:
            return jsonify({"ok": False, "error": "验证码不存在或已过期"}), 400
        if record.get('code') != code:
            return jsonify({"ok": False, "error": "验证码错误"}), 400
        if time.time() > record.get('expires', 0):
            del _verification_codes[email]
            return jsonify({"ok": False, "error": "验证码已过期"}), 400
        # 验证成功，删除验证码（一次性）
        del _verification_codes[email]
    # 更新密码
    new_hash = _hash_password(new_pwd)
    update_setting("admin_password", new_hash)
    return jsonify({"ok": True, "message": "密码重置成功"})


@app.route("/api/smtp-config", methods=["GET"])
@login_required
def api_get_smtp_config():
    """获取SMTP邮箱配置"""
    config = _get_smtp_config()
    # 不返回密码
    result = {k: v for k, v in config.items() if k != 'smtp_password'}
    result['has_password'] = bool(config.get('smtp_password'))
    return jsonify({"ok": True, "config": result})


@app.route("/api/smtp-config", methods=["POST"])
@login_required
def api_save_smtp_config():
    """保存SMTP邮箱配置"""
    data = request.json or {}
    fields = ['admin_email', 'smtp_host', 'smtp_port', 'smtp_user', 'smtp_from']
    for f in fields:
        val = (data.get(f) or "").strip()
        update_setting(f, val)
    # 密码只有填写了才更新
    pwd = data.get('smtp_password', '')
    if pwd:
        update_setting('smtp_password', pwd)
    return jsonify({"ok": True})


@app.route("/api/smtp-test", methods=["POST"])
@login_required
def api_test_smtp():
    """测试SMTP邮件发送"""
    data = request.json or {}
    to_email = (data.get("to_email") or "").strip()
    if not to_email:
        # 用管理员邮箱测试
        config = _get_smtp_config()
        to_email = config.get('admin_email', '')
    if not to_email:
        return jsonify({"ok": False, "error": "请指定收件邮箱"}), 400
    # 生成测试验证码
    code = str(random.randint(100000, 999999))
    success, err = _send_verification_email(to_email, code)
    if success:
        return jsonify({"ok": True, "message": f"测试邮件已发送到 {to_email}，请查收"})
    return jsonify({"ok": False, "error": f"发送失败：{err}"}), 500


# ========== 飞轮 ==========
@app.route("/api/flywheel")
def api_flywheel():
    return jsonify(get_flywheel_status())


@app.route("/api/auto-produce", methods=["POST"])
def api_auto_produce():
    try:
        result = run_auto_production()
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ========== AI 辅助函数 ==========
def generate_material_needs(script_text, title, platform):
    system = "你是视频制作专家，根据口播文案拆解每个镜头需要的实拍素材。"
    user = f"标题：{title}\n平台：{platform}\n文案：\n{script_text[:2000]}\n\n请将文案拆解为3-6个镜头，每个镜头包含description（画面描述）、duration（时长如3-5秒）、method（拍摄方式如横移/固定/屏幕录制/出镜口播/文字卡片）。返回JSON数组。"
    try:
        return ai_client.chat_json(system, user)
    except:
        return [{"description": "出镜口播", "duration": "15-20秒", "method": "固定机位"}]


def replicate_and_deconstruct(competitor_title, persona):
    system = "你是内容分析专家，擅长拆解爆款视频的内容框架并生成差异化选题。"
    user = f"对标爆款标题：{competitor_title}\n账号人设：{persona}\n\n请拆解这条爆款的选题角度、叙事结构、镜头节奏，并生成一个差异化选题。返回JSON：{{\"framework\":\"框架拆解\",\"new_title\":\"新标题\",\"angle\":\"新角度\"}}"
    return ai_client.chat_json(system, user)


def deconstruct_hot_content(title, script_text, metrics_data):
    system = "你是内容运营专家，擅长分析爆款内容的成功要素。"
    user = f"标题：{title}\n数据：播放{metrics_data.get('views',0)} 点赞{metrics_data.get('likes',0)} 评论{metrics_data.get('comments',0)}\n文案：\n{script_text[:1500]}\n\n分析这条内容为什么数据好，拆解5个成功要素。返回JSON：{{\"elements\":[\"要素1\",\"要素2\",\"要素3\",\"要素4\",\"要素5\"],\"summary\":\"一句话总结\"}}"
    try:
        result = ai_client.chat_json(system, user)
        insert_knowledge("deconstruction", f"爆款拆解：{title}", json.dumps(result, ensure_ascii=False), source="auto_deconstruct", metadata=metrics_data)
        return result
    except Exception as e:
        return {"error": str(e)}


def run_auto_production():
    cfg = ai_client.load_config()
    persona = cfg["content_strategy"]["persona"]
    keywords = cfg["content_strategy"]["keywords"]
    tone = cfg["content_strategy"]["tone"]
    count = int(get_setting("daily_candidates", "10"))
    kb_entries = get_knowledge_entries()
    kb_context = "\n\n".join([f"## [{e['category']}] {e['title']}\n{e['content']}" for e in kb_entries])
    system = f"你是包装印刷行业的短视频内容策划专家。\n你必须严格遵循以下知识库内容来生成选题，不得脱离知识库定义的内容框架和方向。\n\n=== 知识库内容 ===\n{kb_context}\n\n=== 账号人设 ===\n{persona}"
    user = f"关键词池：{', '.join(keywords)}\n\n请严格基于知识库中的内容框架、爆款公式和可复用策略，生成{count}个选题。要求：\n1. 选题方向必须与知识库定义的内容栏目一致（产品展示/行业避坑/工厂实力/节日营销）\n2. 标题公式必须参考知识库中的爆款公式\n3. 分镜结构必须遵循知识库中的6镜头制\n4. 每个选题包含title, angle, content_type, platform, chapter_outline\n5. 内容类型限：产品展示/行业避坑/工厂实力/节日营销\n返回JSON数组。"
    topics = ai_client.chat_json(system, user)
    results = []
    for t in topics:
        tid = base_db.insert_topic(source="flywheel", keyword=",".join(keywords[:3]), title=t.get("title", ""), angle=t.get("angle", ""), platform=t.get("platform", "douyin"), content_type=t.get("content_type", "产品展示"))
        script = ai_client.generate_script_with_kb(t["title"], t["angle"], t.get("content_type", "产品展示"), t.get("platform", "douyin"), persona, tone, kb_context)
        cid = base_db.insert_content(topic_id=tid, title=script.get("title", t["title"]), body=script.get("body", ""), tags=json.dumps(script.get("tags", []), ensure_ascii=False), media_paths=script.get("image_prompts", []), media_type="image" if t.get("platform") == "xiaohongshu" else "video", platform=t.get("platform", "douyin"))
        conn = get_conn()
        conn.execute("UPDATE contents SET script_text=? WHERE id=?", (script.get("body", ""), cid))
        conn.commit()
        conn.close()
        needs = generate_material_needs(script.get("body", ""), script.get("title", ""), t.get("platform", "douyin"))
        for i, need in enumerate(needs, 1):
            insert_material(cid, i, need["description"], need["duration"], need["method"])
        update_review_status(cid, "pending")
        base_db.update_topic_status(tid, "scripted")
        results.append({"topic_id": tid, "content_id": cid, "title": t.get("title")})
    today = datetime.now().strftime("%Y-%m-%d")
    log_production(today, candidates=len(results))
    return {"generated": len(results), "items": results}


def run_compliance_check(cid):
    conn = get_conn()
    content = conn.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    conn.close()
    if not content:
        return ["内容不存在"]
    issues = []
    title = content["title"] or ""
    platform = content["platform"] or "douyin"
    limit = 20 if platform == "xiaohongshu" else 30
    if len(title) > limit:
        issues.append(f"标题超过{limit}字（当前{len(title)}字）")
    if not content["body"]:
        issues.append("文案内容为空")
    mats = get_materials(cid)
    missing = [m for m in mats if m["status"] != "ready"]
    if missing:
        issues.append(f"素材未就绪（{len(missing)}/{len(mats)}个镜头缺失）")
    return issues


# ========== 文件服务 ==========
@app.route("/api/files/<path:filename>")
def api_serve_file(filename):
    safe_path = UPLOAD_DIR / filename
    if safe_path.exists():
        return send_file(str(safe_path))
    return jsonify({"error": "not found"}), 404


@app.route("/api/output/<path:filename>")
def api_output_file(filename):
    safe_path = OUTPUT_DIR / filename
    if safe_path.exists():
        return send_file(str(safe_path))
    return jsonify({"error": "not found"}), 404


if __name__ == "__main__":
    base_db.init_db()
    init_workbench_db()
    print("=" * 50)
    print("自媒体运营工作台 v3.0 启动中...")
    print(f"数据库: {base_db.DB_PATH}")
    print(f"上传目录: {UPLOAD_DIR}")
    print(f"Obsidian: {OBSIDIAN_VAULT}")
    print(f"QR码: {'支持' if HAS_QRCODE else '不支持'}")
    print(f"访问地址: http://127.0.0.1:5555")
    print("=" * 50)
    app.run(host="127.0.0.1", port=5555, debug=True)
