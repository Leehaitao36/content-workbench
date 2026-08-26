"""
内容自动化管线 — 主调度器
=============================
统一入口：选题 → 脚本 → 内容生成 → 发布 → 数据追踪 → 互动管理

用法：
  python main.py run          # 执行完整管线一次
  python main.py schedule     # 启动定时调度器（常驻）
  python main.py topics       # 仅执行选题
  python main.py scripts      # 仅生成脚本
  python main.py content      # 仅生成内容（图片）
  python main.py publish      # 仅执行发布
  python main.py metrics      # 仅采集数据
  python main.py interactions # 仅处理互动
  python main.py review       # 查看待审核回复
  python main.py status       # 查看管线状态概览
"""
import asyncio
import sys
import json
from datetime import datetime
from pathlib import Path

# 确保可以导入modules
sys.path.insert(0, str(Path(__file__).parent))

from modules import db
from modules.ai_client import load_config

# 每个阶段的执行函数
async def stage_topics():
    from modules.topic_selector import run_topic_selection
    await run_topic_selection()

async def stage_scripts():
    from modules.script_generator import run_script_generation
    run_script_generation()

async def stage_content():
    from modules.content_creator import run_content_generation
    await run_content_generation()

async def stage_publish():
    from modules.publisher import run_publishing
    await run_publishing()

async def stage_metrics():
    from modules.metrics_tracker import run_metrics_tracking
    await run_metrics_tracking()

async def stage_interactions():
    from modules.interaction_manager import run_interaction_management
    await run_interaction_management()


async def run_full_pipeline():
    """执行完整管线一次"""
    print("=" * 60)
    print(f"内容自动化管线启动 | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # 初始化数据库
    db.init_db()

    # 1. 选题
    print("\n>>> [1/6] 选题策划")
    await stage_topics()

    # 2. 脚本
    print("\n>>> [2/6] 脚本生成")
    await stage_scripts()

    # 3. 内容生成
    print("\n>>> [3/6] 内容生成")
    await stage_content()

    # 4. 发布
    print("\n>>> [4/6] 自动发布")
    await stage_publish()

    # 5. 数据追踪
    print("\n>>> [5/6] 数据采集")
    await stage_metrics()

    # 6. 互动管理
    print("\n>>> [6/6] 互动管理")
    await stage_interactions()

    print("\n" + "=" * 60)
    print("管线执行完毕")
    print("=" * 60)


def run_scheduler():
    """启动定时调度器"""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    cfg = load_config()
    db.init_db()

    scheduler = AsyncIOScheduler(timezone=cfg["scheduler"]["timezone"])

    # 1. 每天选题（08:00）
    topic_time = cfg["scheduler"]["topic_planning_time"]
    h, m = topic_time.split(":")
    scheduler.add_job(
        _async_wrapper(stage_topics),
        "cron", hour=int(h), minute=int(m),
        id="topics", name="选题策划"
    )
    print(f"[调度] 选题: 每天 {topic_time}")

    # 2. 每天内容生成（09:00）
    content_time = cfg["scheduler"]["content_generation_time"]
    h2, m2 = content_time.split(":")
    scheduler.add_job(
        _async_wrapper(stage_scripts),
        "cron", hour=int(h2), minute=int(m2),
        id="scripts", name="脚本生成"
    )
    scheduler.add_job(
        _async_wrapper(stage_content),
        "cron", hour=int(h2), minute=int(m2) + 5,
        id="content", name="内容生成"
    )
    print(f"[调度] 脚本+内容: 每天 {content_time}")

    # 3. 定时发布（按平台配置）
    for platform_key, platform_cfg in cfg["platforms"].items():
        if not platform_cfg.get("enabled"):
            continue
        for i, ptime in enumerate(platform_cfg["publish_times"]):
            ph, pm = ptime.split(":")
            job_id = f"publish_{platform_key}_{i}"
            scheduler.add_job(
                _async_wrapper(stage_publish),
                "cron", hour=int(ph), minute=int(pm),
                id=job_id, name=f"发布-{platform_cfg['name']}-{ptime}"
            )
            print(f"[调度] 发布-{platform_cfg['name']}: 每天 {ptime}")

    # 4. 数据采集（每3小时）
    scheduler.add_job(
        _async_wrapper(stage_metrics),
        "interval", hours=3,
        id="metrics", name="数据采集"
    )
    print(f"[调度] 数据采集: 每3小时")

    # 5. 互动管理（每2小时）
    scheduler.add_job(
        _async_wrapper(stage_interactions),
        "interval", hours=2,
        id="interactions", name="互动管理"
    )
    print(f"[调度] 互动管理: 每2小时")

    scheduler.start()
    print("\n" + "=" * 60)
    print("调度器已启动，按 Ctrl+C 停止")
    print("=" * 60 + "\n")

    # 保持运行
    try:
        loop = asyncio.get_event_loop()
        loop.run_forever()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()
        print("\n调度器已停止")


def _async_wrapper(coro_func):
    """包装异步函数供APScheduler调用"""
    def wrapper():
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(coro_func())
        finally:
            loop.close()
    return wrapper


def show_status():
    """显示管线状态概览"""
    db.init_db()
    conn = db.get_conn()

    topics_total = conn.execute("SELECT COUNT(*) as c FROM topics").fetchone()["c"]
    topics_pending = conn.execute("SELECT COUNT(*) as c FROM topics WHERE status='pending'").fetchone()["c"]
    topics_scripted = conn.execute("SELECT COUNT(*) as c FROM topics WHERE status='scripted'").fetchone()["c"]

    contents_total = conn.execute("SELECT COUNT(*) as c FROM contents").fetchone()["c"]
    contents_ready = conn.execute("SELECT COUNT(*) as c FROM contents WHERE status='ready'").fetchone()["c"]
    contents_published = conn.execute("SELECT COUNT(*) as c FROM contents WHERE status='published'").fetchone()["c"]

    interactions_total = conn.execute("SELECT COUNT(*) as c FROM interactions").fetchone()["c"]
    interactions_pending = conn.execute("SELECT COUNT(*) as c FROM interactions WHERE reply_status='pending'").fetchone()["c"]

    metrics_total = conn.execute("SELECT COUNT(*) as c FROM metrics").fetchone()["c"]

    conn.close()

    print("\n" + "=" * 50)
    print("  内容自动化管线 — 状态概览")
    print("=" * 50)
    print(f"  选题:   总{topics_total} | 待处理{topics_pending} | 已生成脚本{topics_scripted}")
    print(f"  内容:   总{contents_total} | 就绪{contents_ready} | 已发布{contents_published}")
    print(f"  互动:   总{interactions_total} | 待回复{interactions_pending}")
    print(f"  数据:   已采集{metrics_total} 条记录")
    print("=" * 50 + "\n")


def show_pending_replies():
    """显示待审核的AI回复"""
    db.init_db()
    pending = db.get_pending_replies()

    if not pending:
        print("\n没有待审核的回复\n")
        return

    print(f"\n待审核回复: {len(pending)} 条")
    print("-" * 60)

    for i, item in enumerate(pending):
        print(f"\n[{i+1}] ID: {item['id']}")
        print(f"    用户: {item['user_name']}")
        print(f"    评论: {item['text']}")
        print(f"    AI回复: {item['ai_reply']}")
        print(f"    状态: {item['reply_status']}")
        print(f"    时间: {item['created_at']}")

    print("\n" + "-" * 60)
    print("操作: 输入 ID + y/n 审核回复（如: 5y 批准, 5n 拒绝）")
    print("输入 q 退出\n")

    while True:
        cmd = input("> ").strip().lower()
        if cmd == 'q' or cmd == '':
            break
        try:
            idx = int(cmd[:-1])
            action = cmd[-1]
            item = next((p for p in pending if p["id"] == idx), None)
            if item and action == 'y':
                db.update_reply(idx, item["ai_reply"], "approved")
                print(f"  [已批准] 回复将自动发送")
            elif item and action == 'n':
                from modules.interaction_manager import reject_reply
                reject_reply(idx)
                print(f"  [已拒绝]")
            else:
                print(f"  未找到 ID {idx}")
        except:
            print("  输入格式: ID+y 或 ID+n，如 5y")


def main():
    db.init_db()

    if len(sys.argv) < 2:
        print(__doc__)
        return

    cmd = sys.argv[1].lower()

    if cmd == "run":
        asyncio.run(run_full_pipeline())

    elif cmd == "schedule":
        run_scheduler()

    elif cmd == "topics":
        asyncio.run(stage_topics())

    elif cmd == "scripts":
        asyncio.run(stage_scripts())

    elif cmd == "content":
        asyncio.run(stage_content())

    elif cmd == "publish":
        asyncio.run(stage_publish())

    elif cmd == "metrics":
        asyncio.run(stage_metrics())

    elif cmd == "interactions":
        asyncio.run(stage_interactions())

    elif cmd == "review":
        show_pending_replies()

    elif cmd == "status":
        show_status()

    else:
        print(f"未知命令: {cmd}")
        print(__doc__)


if __name__ == "__main__":
    main()
