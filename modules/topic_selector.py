"""
选题模块 — 热点采集 + AI策划
数据源：抖音热搜、小红书热门话题、微博热搜（通过页面抓取或API）
"""
import asyncio
import json
import re
from datetime import datetime
from playwright.async_api import async_playwright

from . import db
from .ai_client import generate_topics, analyze_trends, load_config


async def scrape_douyin_hotwords(page):
    """抓取抖音热搜词"""
    try:
        await page.goto("https://www.douyin.com/hot", timeout=15000)
        await page.wait_for_timeout(3000)
        items = await page.query_selector_all(".word-bold_2VjkNnAK, [class*='title'] a, .hotsearch-item-title")
        words = []
        for item in items[:30]:
            text = await item.inner_text()
            text = text.strip()
            if text and len(text) < 30:
                words.append(text)
        return words if words else _fallback_hotwords()
    except Exception as e:
        print(f"[选题] 抖音热搜抓取失败: {e}")
        return _fallback_hotwords()


async def scrape_xiaohongshu_hotwords(page):
    """抓取小红书热门话题"""
    try:
        await page.goto("https://www.xiaohongshu.com/explore", timeout=15000)
        await page.wait_for_timeout(3000)
        items = await page.query_selector_all(".title, [class*='note'] .title, .search-box .content")
        words = []
        for item in items[:30]:
            text = await item.inner_text()
            text = text.strip()
            if text and len(text) < 30:
                words.append(text)
        return words if words else _fallback_hotwords()
    except Exception as e:
        print(f"[选题] 小红书热门抓取失败: {e}")
        return _fallback_hotwords()


def _fallback_hotwords():
    """网络抓取失败时的备用热点词"""
    return [
        "礼盒定制", "包装盒厂家", "折叠盒定制", "中秋礼盒",
        "包装避坑", "深圳包装厂", "天地盖礼盒", "出口包装",
        "节日礼品包装", "包装印刷厂"
    ]


async def run_topic_selection():
    """
    完整选题流程：
    1. 抓取平台热点
    2. AI分析筛选适合的选题
    3. AI生成完整选题方案
    4. 写入数据库
    """
    cfg = load_config()
    keywords = cfg["content_strategy"]["keywords"]
    persona = cfg["content_strategy"]["persona"]
    daily_count = cfg["content_strategy"]["daily_publish_count"]

    print(f"\n[选题] 开始选题流程，目标数量: {daily_count * 2}")

    # Step 1: 抓取热点
    raw_words = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            channel=cfg["browser"]["channel"],
            headless=cfg["browser"]["headless"]
        )
        context = await browser.new_context()
        page = await context.new_page()

        if cfg["platforms"]["douyin"]["enabled"]:
            words = await scrape_douyin_hotwords(page)
            raw_words.extend(words)
            print(f"[选题] 抖音热搜: {len(words)} 条")

        if cfg["platforms"]["xiaohongshu"]["enabled"]:
            words = await scrape_xiaohongshu_hotwords(page)
            raw_words.extend(words)
            print(f"[选题] 小红书热门: {len(words)} 条")

        await browser.close()

    # 去重
    raw_words = list(dict.fromkeys(raw_words))
    print(f"[选题] 合并去重后: {len(raw_words)} 条热点")

    # Step 2: AI分析热点，筛选适合的选题
    topics = []
    try:
        topics = analyze_trends(raw_words, persona, keywords)
        print(f"[选题] AI分析完成，生成 {len(topics)} 个选题方向")
    except Exception as e:
        print(f"[选题] AI趋势分析失败，使用直接生成: {e}")
        # 降级：直接用关键词生成选题
        try:
            topics = generate_topics(keywords, persona, count=daily_count * 2)
        except Exception as e2:
            print(f"[选题] AI直接生成也失败: {e2}")
            return []

    # Step 3: 写入数据库
    saved = 0
    for t in topics:
        try:
            tid = db.insert_topic(
                source="hot_trend",
                keyword=t.get("keyword", ""),
                title=t["title"],
                angle=t.get("angle", ""),
                platform=t.get("platform", "xiaohongshu"),
                content_type=t.get("content_type", "图文种草")
            )
            saved += 1
            print(f"  [{saved}] {t['title']} → {t.get('platform','')}")
        except Exception as e:
            print(f"[选题] 存储失败: {e}")

    print(f"[选题] 完成，共保存 {saved} 个选题")
    return topics
