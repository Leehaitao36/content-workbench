"""
数据追踪模块 — 采集发布后的播放/点赞/评论等指标
通过浏览器自动化访问创作者后台数据
"""
import asyncio
import re
from datetime import datetime, timedelta

from playwright.async_api import async_playwright

from . import db
from .ai_client import load_config


async def scrape_douyin_metrics(page, content_id):
    """
    从抖音创作者后台抓取数据
    访问内容管理页面，匹配已发布内容的数据
    """
    try:
        await page.goto("https://creator.douyin.com/creator-micro/content/manage", timeout=20000)
        await page.wait_for_timeout(3000)

        # 获取内容列表中的数据
        rows = await page.query_selector_all(".content-item, [class*='video-item'], tr[class*='row']")

        # 如果找不到精确行，尝试从页面文本提取数字
        page_text = await page.inner_text("body")

        # 尝试从数据库获取内容标题用于匹配
        conn = db.get_conn()
        content = conn.execute("SELECT * FROM contents WHERE id=?", (content_id,)).fetchone()
        conn.close()

        if not content:
            return None

        title = content["title"]
        title_short = title[:10] if title else ""

        # 在页面中搜索标题附近的数字
        metrics = {"views": 0, "likes": 0, "comments": 0, "shares": 0, "collects": 0}

        # 尝试定位包含标题的行
        for row in rows:
            row_text = await row.inner_text()
            if title_short in row_text:
                # 提取数字
                numbers = re.findall(r'[\d.]+万?|\d+', row_text)
                if numbers:
                    metrics["views"] = _parse_count(numbers[0]) if len(numbers) > 0 else 0
                    metrics["likes"] = _parse_count(numbers[1]) if len(numbers) > 1 else 0
                    metrics["comments"] = _parse_count(numbers[2]) if len(numbers) > 2 else 0
                    metrics["shares"] = _parse_count(numbers[3]) if len(numbers) > 3 else 0
                break

        print(f"  [抖音数据] 播放{metrics['views']} 赞{metrics['likes']} 评{metrics['comments']}")
        return metrics

    except Exception as e:
        print(f"  [抖音数据] 抓取失败: {e}")
        return None


async def scrape_xiaohongshu_metrics(page, content_id):
    """
    从小红书创作者后台抓取数据
    """
    try:
        await page.goto("https://creator.xiaohongshu.com/publish/manage", timeout=20000)
        await page.wait_for_timeout(3000)

        conn = db.get_conn()
        content = conn.execute("SELECT * FROM contents WHERE id=?", (content_id,)).fetchone()
        conn.close()

        if not content:
            return None

        title = content["title"]
        title_short = title[:10] if title else ""

        # 查找内容列表项
        items = await page.query_selector_all(".note-item, [class*='content-item'], .manage-list-item")
        metrics = {"views": 0, "likes": 0, "comments": 0, "shares": 0, "collects": 0}

        for item in items:
            item_text = await item.inner_text()
            if title_short in item_text:
                # 小红书后台通常显示：阅读、点赞、收藏、评论
                numbers = re.findall(r'[\d.]+万?|\d+', item_text)
                if numbers:
                    metrics["views"] = _parse_count(numbers[0]) if len(numbers) > 0 else 0
                    metrics["likes"] = _parse_count(numbers[1]) if len(numbers) > 1 else 0
                    metrics["collects"] = _parse_count(numbers[2]) if len(numbers) > 2 else 0
                    metrics["comments"] = _parse_count(numbers[3]) if len(numbers) > 3 else 0
                break

        print(f"  [小红书数据] 阅读{metrics['views']} 赞{metrics['likes']} 评{metrics['comments']}")
        return metrics

    except Exception as e:
        print(f"  [小红书数据] 抓取失败: {e}")
        return None


def _parse_count(text):
    """解析 '1.2万' '5000' 等数字文本"""
    if not text:
        return 0
    text = str(text).strip()
    try:
        if '万' in text:
            num = float(text.replace('万', ''))
            return int(num * 10000)
        elif '亿' in text:
            num = float(text.replace('亿', ''))
            return int(num * 100000000)
        return int(float(text))
    except:
        return 0


async def run_metrics_tracking():
    """
    主入口：采集所有已发布内容的最新数据
    按配置的时间间隔采集（1h, 6h, 24h, 3d, 7d）
    """
    cfg = load_config()
    published = db.get_published_contents()

    if not published:
        print("[数据] 没有已发布的内容")
        return

    # 按平台分组
    by_platform = {}
    for c in published:
        by_platform.setdefault(c["platform"], []).append(c)

    print(f"\n[数据] 开始采集 {len(published)} 条内容的数据")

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

        for platform, contents in by_platform.items():
            for content in contents:
                try:
                    if platform == "douyin":
                        metrics = await scrape_douyin_metrics(page, content["id"])
                    elif platform == "xiaohongshu":
                        metrics = await scrape_xiaohongshu_metrics(page, content["id"])
                    else:
                        continue

                    if metrics:
                        db.insert_metric(
                            content["id"],
                            metrics["views"],
                            metrics["likes"],
                            metrics["comments"],
                            metrics["shares"],
                            metrics["collects"]
                        )
                except Exception as e:
                    print(f"  [错误] 数据采集失败 (content {content['id']}): {e}")

        if user_data_dir:
            await context.close()
        else:
            await browser.close()

    print("[数据] 数据采集完成")
