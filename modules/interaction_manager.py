"""
互动管理模块 — 评论抓取 + AI回复生成 + 自动/人工发送
"""
import asyncio
import json
import re
from datetime import datetime

from playwright.async_api import async_playwright

from . import db
from .ai_client import generate_reply, load_config


async def scrape_xiaohongshu_comments(page, content):
    """
    抓取小红书某条笔记的评论
    """
    comments = []
    try:
        # 打开笔记详情页
        publish_url = content["publish_url"] or ""
        if not publish_url or "success" in publish_url:
            # 从创作者管理页找到笔记链接
            await page.goto("https://creator.xiaohongshu.com/publish/manage", timeout=20000)
            await page.wait_for_timeout(3000)
            # 点击该笔记查看评论
            title_short = content["title"][:10]
            note_link = page.locator(f"text={title_short}").first
            try:
                await note_link.click(timeout=5000)
                await page.wait_for_timeout(2000)
            except:
                print(f"  [评论] 未找到笔记: {content['title'][:20]}")
                return comments
        else:
            await page.goto(publish_url, timeout=20000)
            await page.wait_for_timeout(3000)

        # 抓取评论
        comment_items = await page.query_selector_all(
            ".comment-item, [class*='comment'], .comments-container .item"
        )

        for item in comment_items[:30]:
            try:
                # 用户名
                user_el = await item.query_selector(".user-name, [class*='author'], .name")
                user_name = await user_el.inner_text() if user_el else "未知用户"

                # 评论内容
                text_el = await item.query_selector(".content, .text, [class*='content']")
                text = await text_el.inner_text() if text_el else ""

                if text.strip():
                    comments.append({
                        "user_name": user_name.strip(),
                        "user_id": "",
                        "text": text.strip()
                    })
            except:
                continue

        print(f"  [小红书评论] 抓取 {len(comments)} 条")

    except Exception as e:
        print(f"  [小红书评论] 抓取失败: {e}")

    return comments


async def scrape_douyin_comments(page, content):
    """
    抓取抖音视频评论
    """
    comments = []
    try:
        # 从创作者后台进入视频评论
        await page.goto("https://creator.douyin.com/creator-micro/content/manage", timeout=20000)
        await page.wait_for_timeout(3000)

        # 找到对应视频，点击查看评论
        title_short = content["title"][:10] if content["title"] else ""
        video_item = page.locator(f"text={title_short}").first

        try:
            await video_item.click(timeout=5000)
            await page.wait_for_timeout(2000)
        except:
            print(f"  [抖音评论] 未找到视频: {content['title'][:20] if content['title'] else ''}")
            return comments

        # 抓取评论
        comment_items = await page.query_selector_all(
            ".comment-item, [class*='comment'], [class*='CommentItem']"
        )

        for item in comment_items[:30]:
            try:
                user_el = await item.query_selector("[class*='author'], [class*='name'], .user-name")
                user_name = await user_el.inner_text() if user_el else "未知用户"

                text_el = await item.query_selector("[class*='content'], .text")
                text = await text_el.inner_text() if text_el else ""

                if text.strip():
                    comments.append({
                        "user_name": user_name.strip(),
                        "user_id": "",
                        "text": text.strip()
                    })
            except:
                continue

        print(f"  [抖音评论] 抓取 {len(comments)} 条")

    except Exception as e:
        print(f"  [抖音评论] 抓取失败: {e}")

    return comments


def generate_replies_for_comments(comments, content_title):
    """
    为评论批量生成AI回复
    """
    cfg = load_config()
    persona = cfg["content_strategy"]["persona"]
    tone = cfg["content_strategy"]["tone"]

    replies = []
    for comment in comments:
        try:
            reply_text = generate_reply(
                comment_text=comment["text"],
                post_title=content_title,
                persona=persona,
                tone=tone
            )
            comment["ai_reply"] = reply_text.strip()
            replies.append(comment)
        except Exception as e:
            print(f"  [回复] AI生成失败: {e}")
            comment["ai_reply"] = ""
            replies.append(comment)

    return replies


async def run_interaction_management():
    """
    主入口：抓取评论 → AI生成回复 → 存入数据库
    回复需要人工确认（require_approval=true）或直接发送
    """
    cfg = load_config()
    require_approval = cfg["interaction"]["auto_reply"]["require_approval"]
    max_replies = cfg["interaction"]["auto_reply"]["max_replies_per_post"]

    published = db.get_published_contents()
    if not published:
        print("[互动] 没有已发布的内容")
        return

    print(f"\n[互动] 开始互动管理，处理 {len(published)} 条内容")

    async with async_playwright() as p:
        launch_args = {
            "channel": cfg["browser"]["channel"],
            "headless": cfg["browser"]["headless"],
            "slow_mo": cfg["browser"]["slow_mo"],
        }

        user_data_dir = cfg["browser"].get("user_data_dir", "")
        if user_data_dir:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=user_data_dir,
                **launch_args
            )
            page = context.pages[0] if context.pages else await context.new_page()
        else:
            browser = await p.chromium.launch(**launch_args)
            context = await browser.new_context()
            page = await context.new_page()

        for content in published:
            platform = content["platform"]
            print(f"\n  处理 [{platform}]: {content['title'][:30]}...")

            # 抓取评论
            if platform == "xiaohongshu":
                comments = await scrape_xiaohongshu_comments(page, content)
            elif platform == "douyin":
                comments = await scrape_douyin_comments(page, content)
            else:
                continue

            if not comments:
                print(f"    无新评论")
                continue

            # 限制每条内容最多处理的评论数
            comments = comments[:max_replies]

            # AI生成回复
            print(f"    生成 {len(comments)} 条AI回复...")
            comments_with_replies = generate_replies_for_comments(comments, content["title"])

            # 存入数据库
            for c in comments_with_replies:
                # 检查是否已存在（避免重复）
                conn = db.get_conn()
                existing = conn.execute(
                    "SELECT id FROM interactions WHERE content_id=? AND user_name=? AND text=?",
                    (content["id"], c["user_name"], c["text"])
                ).fetchone()
                conn.close()

                if existing:
                    continue  # 跳过已存在的

                db.insert_interaction(
                    content_id=content["id"],
                    platform=platform,
                    itype="comment",
                    user_name=c["user_name"],
                    user_id=c.get("user_id", ""),
                    text=c["text"]
                )

                # 更新AI回复
                conn = db.get_conn()
                conn.execute(
                    "UPDATE interactions SET ai_reply=? WHERE content_id=? AND user_name=? AND text=?",
                    (c.get("ai_reply", ""), content["id"], c["user_name"], c["text"])
                )
                conn.commit()
                conn.close()

                status = "pending_approval" if require_approval else "auto_sent"
                print(f"    [{status}] {c['user_name']}: {c['text'][:20]}... → {c.get('ai_reply','')[:20]}...")

        if user_data_dir:
            await context.close()
        else:
            await browser.close()

    print("\n[互动] 互动管理完成")


def get_pending_replies_for_review():
    """
    获取待人工审核的回复列表
    供CLI或Web界面调用
    """
    pending = db.get_pending_replies()
    return pending


def approve_and_send_reply(interaction_id):
    """
    审核通过并发送回复
    （实际发送需要浏览器自动化，这里只标记状态）
    """
    db.update_reply(interaction_id, status="approved")
    # 实际发送回复需要在浏览器中操作
    # 可在后续版本中实现


def reject_reply(interaction_id):
    """拒绝回复"""
    conn = db.get_conn()
    conn.execute(
        "UPDATE interactions SET reply_status='rejected' WHERE id=?",
        (interaction_id,)
    )
    conn.commit()
    conn.close()
