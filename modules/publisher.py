"""
发布模块 — 浏览器自动化发布
支持：抖音(视频)、小红书(图文)
基于已验证的Playwright自动化方案
"""
import asyncio
import json
import os
from pathlib import Path
from datetime import datetime

from playwright.async_api import async_playwright

from . import db
from .ai_client import load_config


async def _launch_browser(cfg):
    """启动浏览器，复用已登录的Chrome配置"""
    p = await async_playwright().start()

    launch_args = {
        "channel": cfg["browser"]["channel"],
        "headless": cfg["browser"]["headless"],
        "slow_mo": cfg["browser"]["slow_mo"],
    }

    # 如果配置了user_data_dir，复用Chrome登录态
    user_data_dir = cfg["browser"].get("user_data_dir", "")
    if user_data_dir:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            **launch_args
        )
        page = context.pages[0] if context.pages else await context.new_page()
    else:
        browser = await p.chromium.launch(**launch_args)
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800}
        )
        page = await context.new_page()

    return p, context, page


async def publish_xiaohongshu(page, content):
    """
    发布小红书图文
    已验证流程：上传图片 → 填标题正文 → 调用_onPublish()
    """
    media_paths = json.loads(content["media_paths"]) if content["media_paths"] else []
    tags = json.loads(content["tags"]) if content["tags"] else []

    print(f"  [小红书图文] 打开发布页...")
    await page.goto("https://creator.xiaohongshu.com/publish/publish", timeout=30000)
    await page.wait_for_timeout(3000)

    # 点击"上传图文"
    try:
        await page.click("span.title:has-text('上传图文')", timeout=5000)
    except:
        # 可能已经在上传图文页面
        pass
    await page.wait_for_timeout(1000)

    # 上传图片
    print(f"  [小红书图文] 上传 {len(media_paths)} 张图片...")
    upload_input = page.locator("input.upload-input").first
    if media_paths:
        await upload_input.set_input_files(media_paths)
    await page.wait_for_timeout(5000)  # 等待上传完成

    # 填写标题
    print(f"  [小红书图文] 填写标题: {content['title'][:20]}...")
    title_input = page.locator("[placeholder*='标题'], #title, input.dna-ellipsis-input").first
    await title_input.fill("")
    await title_input.type(content["title"], delay=50)
    await page.wait_for_timeout(500)

    # 填写正文
    print(f"  [小红书图文] 填写正文...")
    body_editor = page.locator("[contenteditable='true'], .ql-editor, #post-text").first
    await body_editor.click()
    body_text = content["body"]
    # 追加话题标签
    for tag in tags:
        body_text += f" #{tag}"
    await body_editor.type(body_text, delay=20)
    await page.wait_for_timeout(1000)

    # 发布 — 调用内部_onPublish方法（绕过closed shadow DOM）
    print(f"  [小红书图文] 执行发布...")
    await page.evaluate("""
        () => {
            const btn = document.querySelector('xhs-publish-btn');
            if (btn && btn._onPublish) {
                btn._onPublish();
                return 'published';
            }
            return 'button_not_found';
        }
    """)

    # 验证发布成功
    try:
        await page.wait_for_url("**/publish/success**", timeout=15000)
        print(f"  [小红书图文] 发布成功！")
        db.log_publish(content["id"], "xiaohongshu", "publish", "success")
        return True
    except:
        # 检查是否有错误提示
        error = await page.query_selector(".error, .toast, [class*='error']")
        if error:
            err_text = await error.inner_text()
            print(f"  [小红书图文] 发布可能失败: {err_text}")
            db.log_publish(content["id"], "xiaohongshu", "publish", "failed", err_text)
        return False


async def publish_xiaohongshu_video(page, content):
    """
    发布小红书视频笔记
    流程：上传视频 → 填标题正文 → 发布
    """
    media_paths = json.loads(content["media_paths"]) if content["media_paths"] else []
    tags = json.loads(content["tags"]) if content["tags"] else []

    video_path = media_paths[0] if media_paths else None
    if not video_path:
        print(f"  [小红书视频] 没有视频文件")
        return False

    print(f"  [小红书视频] 打开发布页...")
    await page.goto("https://creator.xiaohongshu.com/publish/publish", timeout=30000)
    await page.wait_for_timeout(3000)

    # 切换到视频发布tab（如果有）
    try:
        video_tab = page.locator("text=上传视频, .video-tab, [class*='video-tab']").first
        if await video_tab.count() > 0:
            await video_tab.click()
            await page.wait_for_timeout(1000)
            print("    已切换到视频发布")
    except:
        print("    未找到视频tab，可能默认为视频模式")

    # 上传视频文件（只传第一个）
    print(f"  [小红书视频] 上传视频: {Path(video_path).name}")
    upload_input = page.locator("input.upload-input, input[type='file']").first
    await upload_input.set_input_files(video_path)

    # 等待上传和处理
    print(f"  [小红书视频] 等待视频上传处理...")
    await page.wait_for_timeout(15000)
    # 等待视频处理完成
    try:
        await page.wait_for_selector("text=上传完成, .upload-success, [class*='success']", timeout=60000)
    except:
        await page.wait_for_timeout(15000)  # 兜底再等15秒

    await page.wait_for_timeout(3000)

    # 填写标题
    print(f"  [小红书视频] 填写标题...")
    title_text = content["title"] or ""
    try:
        title_input = page.locator("[placeholder*='标题'], #title, input.dna-ellipsis-input").first
        await title_input.click()
        await title_input.fill("")
        await page.wait_for_timeout(500)
        # 使用evaluate插入文本
        title_js = f"el.value = {json.dumps(title_text)}; el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}}));"
        await title_input.evaluate(f"(el) => {{ {title_js} }}")
    except Exception as e:
        print(f"    标题填写失败: {e}")

    await page.wait_for_timeout(1000)

    # 填写正文/描述
    print(f"  [小红书视频] 填写正文...")
    body_text = content["body"] or content["script_text"] or ""
    for tag in tags:
        body_text += f" #{tag}"

    try:
        body_editor = page.locator("[contenteditable='true'], .ql-editor, #post-text").first
        await body_editor.click()
        await page.wait_for_timeout(500)
        # 用evaluate方式设置内容
        body_js = f"el.focus(); document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); document.execCommand('insertText', false, {json.dumps(body_text)});"
        await body_editor.evaluate(f"(el) => {{ {body_js} }}")
    except Exception as e:
        print(f"    正文填写失败: {e}")

    await page.wait_for_timeout(2000)

    # 发布 — 尝试多种方式
    print(f"  [小红书视频] 执行发布...")

    # 方式1: 找发布按钮点击
    try:
        publish_btn = page.locator("button:has-text('发布'), .publish-btn, xhs-publish-btn").first
        await publish_btn.click(timeout=5000)
    except Exception as e:
        print(f"    点击按钮失败: {e}")
        # 方式2: 调用_onPublish
        try:
            result = await page.evaluate("""
                () => {
                    const btn = document.querySelector('xhs-publish-btn');
                    if (btn && btn._onPublish) {
                        btn._onPublish();
                        return 'called';
                    }
                    return 'not_found';
                }
            """)
            print(f"    调用_onPublish: {result}")
        except Exception as e2:
            print(f"    _onPublish也失败: {e2}")

    await page.wait_for_timeout(5000)

    # 验证发布结果
    try:
        await page.wait_for_url("**/publish/success**", timeout=15000)
        print(f"  [小红书视频] 发布成功！")
        db.log_publish(content["id"], "xiaohongshu", "publish", "success")
        return True
    except:
        # 检查是否有成功提示
        try:
            success = await page.query_selector("text=发布成功, text=已发布")
            if success:
                print(f"  [小红书视频] 发布成功！（检测到提示）")
                db.log_publish(content["id"], "xiaohongshu", "publish", "success")
                return True
        except:
            pass
        print(f"  [小红书视频] 发布结果未知，请检查")
        db.log_publish(content["id"], "xiaohongshu", "publish", "unknown")
        return False


async def publish_douyin(page, content):
    """
    发布抖音视频（v2 修复版）
    流程：上传视频 → 填标题+描述 → 发布
    """
    media_paths = json.loads(content["media_paths"]) if content["media_paths"] else []
    tags = json.loads(content["tags"]) if content["tags"] else []

    print(f"  [抖音] 打开发布页...")
    await page.goto("https://creator.douyin.com/creator-micro/content/upload", timeout=30000)
    await page.wait_for_timeout(5000)

    # 上传视频文件
    video_path = media_paths[0] if media_paths else None
    if not video_path:
        print(f"  [抖音] 没有视频文件")
        return False

    print(f"  [抖音] 上传视频: {Path(video_path).name}")
    upload_input = page.locator("input[type='file']").first
    await upload_input.set_input_files(video_path)

    # 等待视频上传+处理完成（页面会跳转到post/video页面）
    print(f"  [抖音] 等待视频上传处理...")
    try:
        await page.wait_for_url("**/content/post/video**", timeout=120000)
        print(f"    页面已跳转至编辑页")
    except:
        print(f"    页面未跳转，继续等待...")
        await page.wait_for_timeout(15000)

    await page.wait_for_timeout(5000)

    # 填写标题（普通input，placeholder含"填写作品标题"）
    print(f"  [抖音] 填写标题...")
    title_text = content["title"] or ""
    try:
        title_input = page.locator("input[placeholder*='填写作品标题']").first
        await title_input.click()
        await page.wait_for_timeout(300)
        await title_input.fill("")
        await title_input.type(title_text, delay=30)
        print(f"    ✓ 标题已填写")
    except Exception as e:
        print(f"    ⚠ 标题填写失败: {e}")

    await page.wait_for_timeout(1000)

    # 填写作品简介（contenteditable div，placeholder="添加作品简介"）
    print(f"  [抖音] 填写作品简介...")
    desc_text = content["body"] or content["script_text"] or ""
    for tag in tags:
        desc_text += f" #{tag}"

    try:
        desc_editor = page.locator("div[contenteditable='true']").first
        await desc_editor.click()
        await page.wait_for_timeout(500)
        # 使用 execCommand 插入文本（Slate编辑器兼容方式）
        desc_js = f"el.focus(); document.execCommand('selectAll', false, null); document.execCommand('delete', false, null); document.execCommand('insertText', false, {json.dumps(desc_text)});"
        await desc_editor.evaluate(f"(el) => {{ {desc_js} }}")
        print(f"    ✓ 简介已填写（{len(desc_text)}字）")
    except Exception as e:
        print(f"    ⚠ 简介填写失败: {e}")

    await page.wait_for_timeout(2000)

    # 点击发布按钮（class含button-dhlUZE，文字"发布"）
    print(f"  [抖音] 点击发布...")
    try:
        publish_btn = page.locator("button.button-dhlUZE:has-text('发布')").first
        await publish_btn.click(timeout=5000)
        print(f"    已点击发布按钮")
    except Exception as e:
        print(f"    ⚠ button-dhlUZE方式失败: {e}")
        # 兜底：找所有含"发布"的button
        try:
            all_btns = await page.query_selector_all("button")
            for btn in all_btns:
                text = (await btn.inner_text()).strip()
                if text == "发布":
                    await btn.click()
                    print(f"    已点击兜底发布按钮")
                    break
        except Exception as e2:
            print(f"    ✗ 发布按钮都失败: {e2}")
            return False

    await page.wait_for_timeout(3000)

    # 检查是否有确认弹窗（如"是否同时发布到..."之类）
    try:
        confirm_btn = page.locator("button:has-text('确认'), button:has-text('好的'), button:has-text('知道了')").first
        if await confirm_btn.count() > 0 and await confirm_btn.is_visible():
            text = (await confirm_btn.inner_text()).strip()
            print(f"    有确认弹窗[{text}]，点击确认")
            await confirm_btn.click()
            await page.wait_for_timeout(2000)
    except:
        pass

    # 验证发布结果
    print(f"  [抖音] 验证发布结果...")
    success = False
    try:
        # 方式1：跳转到内容管理页
        await page.wait_for_url("**/content/manage**", timeout=20000)
        print(f"    ✓ 已跳转至内容管理页，发布成功！")
        success = True
    except:
        # 方式2：检测成功提示
        try:
            toast = page.locator("text=发布成功, text=已成功发布, [class*='success-toast'], [class*='SuccessToast']")
            if await toast.count() > 0:
                for i in range(await toast.count()):
                    if await toast.nth(i).is_visible():
                        print(f"    ✓ 检测到成功提示，发布成功！")
                        success = True
                        break
        except:
            pass

        # 方式3：检查URL是否有变化且不在发布编辑页
        if not success:
            current_url = page.url
            if 'post/video' not in current_url and 'upload' not in current_url:
                print(f"    ✓ 已离开发布页，发布可能成功（URL: {current_url[:60]}）")
                success = True
            else:
                # 检查按钮是否变灰（发布中）
                try:
                    btn_text = await page.locator("button.button-dhlUZE").first.inner_text()
                    if '发布中' in btn_text or '审核中' in btn_text:
                        print(f"    ✓ 按钮状态变为[{btn_text}]，发布成功提交！")
                        success = True
                except:
                    pass

    if success:
        db.log_publish(content["id"], "douyin", "publish", "success")
        db.update_content_status(content["id"], 'published', publish_url=page.url)
        return True
    else:
        print(f"    ⚠ 发布结果不确定，请人工确认")
        db.log_publish(content["id"], "douyin", "publish", "unknown", "unable to verify")
        return False


async def run_publishing():
    """
    主入口：发布所有ready状态的内容
    按平台和时间表分发
    """
    cfg = load_config()
    contents = db.get_contents_to_publish()
    # 过滤出ready状态的
    conn = db.get_conn()
    ready_contents = conn.execute(
        "SELECT * FROM contents WHERE status='ready' ORDER BY created_at"
    ).fetchall()
    conn.close()

    if not ready_contents:
        print("[发布] 没有待发布的内容")
        return

    print(f"\n[发布] 待发布内容: {len(ready_contents)} 条")

    # 启动浏览器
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
            context = await browser.new_context(viewport={"width": 1280, "height": 800})
            page = await context.new_page()

        for content in ready_contents:
            platform = content["platform"]
            platform_cfg = cfg["platforms"].get(platform, {})

            if not platform_cfg.get("enabled", False):
                print(f"  跳过 {platform} (未启用)")
                continue

            # 检查今日发布数量
            today_count = db.get_today_published_count(platform)
            max_times = len(platform_cfg.get("publish_times", []))
            if today_count >= max_times:
                print(f"  {platform} 今日已达发布上限 ({today_count}/{max_times})")
                continue

            print(f"\n  发布到 {platform_cfg['name']}: {content['title'][:30]}...")

            try:
                if platform == "xiaohongshu":
                    success = await publish_xiaohongshu(page, content)
                elif platform == "douyin":
                    success = await publish_douyin(page, content)
                else:
                    print(f"  不支持的平台: {platform}")
                    continue

                if success:
                    db.update_content_status(content["id"], "published", publish_url=page.url)
                else:
                    db.update_content_status(content["id"], "publish_failed")

            except Exception as e:
                print(f"  [错误] 发布失败: {e}")
                db.log_publish(content["id"], platform, "publish", "error", str(e))
                db.update_content_status(content["id"], "publish_failed")

            await page.wait_for_timeout(2000)  # 发布间隔

        # 关闭浏览器
        if user_data_dir:
            await context.close()
        else:
            await browser.close()

    print("\n[发布] 发布流程完成")
