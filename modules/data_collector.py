"""
数据采集模块 - 从各平台创作者后台抓取真实数据
支持：抖音、小红书
使用 Playwright + 已保存的浏览器登录态
"""
import asyncio
import json
import re
from pathlib import Path
from playwright.async_api import async_playwright


def _clean_number(text):
    """清理数字文本，支持 '1.2w'、'3,456' 等格式"""
    if not text:
        return 0
    text = str(text).strip()
    text = text.replace(',', '').replace('，', '')
    # 处理万/亿单位
    if 'w' in text.lower() or '万' in text:
        num = float(re.sub(r'[^\d.]', '', text))
        return int(num * 10000)
    if '亿' in text:
        num = float(re.sub(r'[^\d.]', '', text))
        return int(num * 100000000)
    try:
        return int(float(re.sub(r'[^\d.]', '', text)))
    except:
        return 0


async def scrape_douyin_metrics(page, content_title=None):
    """
    从抖音创作者后台抓取内容数据
    返回：[{title, views, likes, comments, shares, collects, publish_url}]
    """
    results = []

    try:
        # 进入内容管理页
        await page.goto("https://creator.douyin.com/creator-micro/content/manage", timeout=30000)
        await page.wait_for_timeout(5000)

        # 查找内容列表项
        items = await page.query_selector_all(
            "[class*='content-item'], [class*='video-item'], [class*='list-item'], .media-card, article"
        )

        print(f"  [抖音数据] 找到 {len(items)} 个内容项")

        for item in items[:20]:  # 最多取20条
            try:
                # 提取标题
                title_el = await item.query_selector(
                    "[class*='title'], [class*='Title'], .title, h3, h4"
                )
                title = (await title_el.inner_text()).strip() if title_el else ""
                if not title:
                    continue

                # 如果指定了标题过滤，只匹配的才取
                if content_title and content_title[:10] not in title:
                    continue

                # 提取数据指标 - 找所有数字相关的元素
                metrics = {}
                # 常见的数据展示形式：图标 + 数字
                metric_selectors = [
                    ("views", "[class*='play'], [class*='Play'], [class*='view'], [class*='View']"),
                    ("likes", "[class*='like'], [class*='Like'], [class*='digg']"),
                    ("comments", "[class*='comment'], [class*='Comment']"),
                    ("shares", "[class*='share'], [class*='Share']"),
                    ("collects", "[class*='collect'], [class*='Collect'], [class*='favorite']"),
                ]

                for key, selector in metric_selectors:
                    try:
                        el = await item.query_selector(selector)
                        if el:
                            text = await el.inner_text()
                            metrics[key] = _clean_number(text)
                    except:
                        continue

                # 如果没找到细分选择器，尝试从整个item文本中提取
                if not metrics.get('views'):
                    item_text = await item.inner_text()
                    # 用正则提取数字模式
                    numbers = re.findall(r'([\d.]+[w万亿]?)\s*(播放|点赞|评论|分享|收藏|浏览)', item_text)
                    for num, label in numbers:
                        if '播放' in label or '浏览' in label:
                            metrics['views'] = _clean_number(num)
                        elif '点赞' in label:
                            metrics['likes'] = _clean_number(num)
                        elif '评论' in label:
                            metrics['comments'] = _clean_number(num)
                        elif '分享' in label:
                            metrics['shares'] = _clean_number(num)
                        elif '收藏' in label:
                            metrics['collects'] = _clean_number(num)

                # 获取发布链接
                try:
                    link_el = await item.query_selector("a[href*='douyin']")
                    if link_el:
                        metrics['publish_url'] = await link_el.get_attribute('href')
                except:
                    pass

                results.append({
                    "title": title,
                    "platform": "douyin",
                    "views": metrics.get('views', 0),
                    "likes": metrics.get('likes', 0),
                    "comments": metrics.get('comments', 0),
                    "shares": metrics.get('shares', 0),
                    "collects": metrics.get('collects', 0),
                    "publish_url": metrics.get('publish_url', ''),
                })
            except Exception as e:
                continue

        print(f"  [抖音数据] 成功提取 {len(results)} 条数据")

    except Exception as e:
        print(f"  [抖音数据] 抓取失败: {e}")

    return results


async def scrape_xiaohongshu_metrics(page, content_title=None):
    """
    从小红书创作者后台抓取内容数据
    """
    results = []

    try:
        # 进入笔记管理页
        await page.goto("https://creator.xiaohongshu.com/publish/manage", timeout=30000)
        await page.wait_for_timeout(5000)

        # 查找内容列表项
        items = await page.query_selector_all(
            "[class*='note-item'], [class*='content-item'], [class*='list-item'], .note-card, article"
        )

        print(f"  [小红书数据] 找到 {len(items)} 个内容项")

        for item in items[:20]:
            try:
                # 提取标题
                title_el = await item.query_selector(
                    "[class*='title'], [class*='Title'], .title, h3, h4, [class*='note-title']"
                )
                title = (await title_el.inner_text()).strip() if title_el else ""
                if not title:
                    # 尝试从alt属性或其他地方拿
                    img = await item.query_selector("img")
                    if img:
                        title = await img.get_attribute('alt') or ''
                if not title:
                    continue

                if content_title and content_title[:8] not in title:
                    continue

                # 提取数据
                metrics = {}
                # 小红书数据展示形式多样，尝试多种
                metric_patterns = [
                    ("views", ["浏览", "观看", "播放", "曝光"]),
                    ("likes", ["点赞", "获赞", "喜欢"]),
                    ("comments", ["评论"]),
                    ("shares", ["分享", "转发"]),
                    ("collects", ["收藏"]),
                ]

                item_text = await item.inner_text()

                for key, labels in metric_patterns:
                    for label in labels:
                        # 匹配 "1234 点赞" 或 "点赞 1234"
                        pattern1 = re.search(rf'([\d.]+[w万亿]?)\s*{label}', item_text)
                        pattern2 = re.search(rf'{label}\s*([\d.]+[w万亿]?)', item_text)
                        if pattern1:
                            metrics[key] = _clean_number(pattern1.group(1))
                            break
                        if pattern2:
                            metrics[key] = _clean_number(pattern2.group(1))
                            break

                # 尝试找带图标的数据元素
                try:
                    data_items = await item.query_selector_all("[class*='data-item'], [class*='stat-item'], [class*='metric']")
                    for di in data_items:
                        text = await di.inner_text()
                        if '浏览' in text or '观看' in text:
                            metrics['views'] = _clean_number(text)
                        elif '点赞' in text or '喜欢' in text:
                            metrics['likes'] = _clean_number(text)
                        elif '评论' in text:
                            metrics['comments'] = _clean_number(text)
                        elif '收藏' in text:
                            metrics['collects'] = _clean_number(text)
                        elif '分享' in text:
                            metrics['shares'] = _clean_number(text)
                except:
                    pass

                # 获取链接
                try:
                    link_el = await item.query_selector("a[href*='xiaohongshu']")
                    if link_el:
                        metrics['publish_url'] = await link_el.get_attribute('href')
                except:
                    pass

                results.append({
                    "title": title,
                    "platform": "xiaohongshu",
                    "views": metrics.get('views', 0),
                    "likes": metrics.get('likes', 0),
                    "comments": metrics.get('comments', 0),
                    "shares": metrics.get('shares', 0),
                    "collects": metrics.get('collects', 0),
                    "publish_url": metrics.get('publish_url', ''),
                })
            except Exception as e:
                continue

        print(f"  [小红书数据] 成功提取 {len(results)} 条数据")

    except Exception as e:
        print(f"  [小红书数据] 抓取失败: {e}")
        import traceback
        traceback.print_exc()

    return results


async def fetch_all_metrics(profile_dir, platform='douyin'):
    """
    启动浏览器，抓取指定平台的所有内容数据
    """
    print(f"启动数据采集: {platform}")
    print(f"  Profile: {profile_dir}")

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel='chrome',
            headless=False,
            slow_mo=100,
            viewport={'width': 1280, 'height': 800},
        )
        page = context.pages[0] if context.pages else await context.new_page()

        if platform == 'douyin':
            results = await scrape_douyin_metrics(page)
        elif platform == 'xiaohongshu':
            results = await scrape_xiaohongshu_metrics(page)
        else:
            results = []

        # 显示3秒结果页
        await page.wait_for_timeout(3000)
        await context.close()

    return results


if __name__ == '__main__':
    # 测试用
    import sys
    if len(sys.argv) >= 3:
        profile_dir = sys.argv[1]
        platform = sys.argv[2]
    else:
        print("Usage: python data_collector.py <profile_dir> <platform>")
        sys.exit(1)

    results = asyncio.run(fetch_all_metrics(profile_dir, platform))
    print(f"\n采集结果: {len(results)} 条")
    for r in results[:5]:
        print(f"  {r['title'][:30]}: 播放{r['views']} 赞{r['likes']} 评{r['comments']}")


# ====== 私信采集 ======
async def scrape_douyin_dms(page):
    """
    从抖音创作者后台抓取私信
    返回：[{sender_name, content, platform}]
    """
    dms = []
    try:
        await page.goto("https://creator.douyin.com/creator-micro/content/message", timeout=30000)
        await page.wait_for_timeout(5000)

        # 抖音私信列表项
        msg_items = await page.query_selector_all(
            "[class*='message-item'], [class*='session-item'], [class*='chat-item'], [class*='conv-item']"
        )
        print(f"  [抖音私信] 找到 {len(msg_items)} 个会话")

        for item in msg_items[:20]:
            try:
                name_el = await item.query_selector(
                    "[class*='name'], [class*='title'], [class*='sender'], .user-name"
                )
                sender_name = await name_el.inner_text() if name_el else "未知用户"

                content_el = await item.query_selector(
                    "[class*='content'], [class*='text'], [class*='preview'], [class*='last-msg']"
                )
                content = await content_el.inner_text() if content_el else ""

                sender_name = sender_name.strip()
                content = content.strip()
                if content and sender_name and sender_name != "未知用户":
                    dms.append({
                        "sender_name": sender_name,
                        "content": content,
                        "platform": "douyin"
                    })
            except:
                continue

        print(f"  [抖音私信] 采集 {len(dms)} 条有效私信")
    except Exception as e:
        print(f"  [抖音私信] 采集失败: {e}")

    return dms


async def scrape_xiaohongshu_dms(page):
    """
    从小红书创作者后台抓取私信
    返回：[{sender_name, content, platform}]
    """
    dms = []
    try:
        await page.goto("https://creator.xiaohongshu.com/publish/message", timeout=30000)
        await page.wait_for_timeout(5000)

        msg_items = await page.query_selector_all(
            "[class*='message-item'], [class*='session-item'], [class*='chat-item'], [class*='conv-item'], [class*='list-item']"
        )
        print(f"  [小红书私信] 找到 {len(msg_items)} 个会话")

        for item in msg_items[:20]:
            try:
                name_el = await item.query_selector(
                    "[class*='name'], [class*='title'], [class*='sender'], .user-name, .nickname"
                )
                sender_name = await name_el.inner_text() if name_el else "未知用户"

                content_el = await item.query_selector(
                    "[class*='content'], [class*='text'], [class*='preview'], [class*='last-msg']"
                )
                content = await content_el.inner_text() if content_el else ""

                sender_name = sender_name.strip()
                content = content.strip()
                if content and sender_name and sender_name != "未知用户":
                    dms.append({
                        "sender_name": sender_name,
                        "content": content,
                        "platform": "xiaohongshu"
                    })
            except:
                continue

        print(f"  [小红书私信] 采集 {len(dms)} 条有效私信")
    except Exception as e:
        print(f"  [小红书私信] 采集失败: {e}")

    return dms


async def fetch_dms(profile_dir, platform='douyin'):
    """
    启动浏览器，抓取指定平台的真实私信数据
    """
    print(f"启动私信采集: {platform}")
    print(f"  Profile: {profile_dir}")

    all_dms = []
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel='chrome',
            headless=False,
            slow_mo=100,
            viewport={'width': 1280, 'height': 800},
        )
        page = context.pages[0] if context.pages else await context.new_page()

        if platform == 'douyin':
            all_dms = await scrape_douyin_dms(page)
        elif platform == 'xiaohongshu':
            all_dms = await scrape_xiaohongshu_dms(page)

        await page.wait_for_timeout(3000)
        await context.close()

    return all_dms
