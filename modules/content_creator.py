"""
内容生成模块 — AI图片/视频生成
从脚本模块的image_prompts生成实际媒体文件
"""
import asyncio
import aiohttp
import json
import urllib.parse
from pathlib import Path
from datetime import datetime

from . import db
from .ai_client import load_config

OUTPUT_DIR = Path(__file__).parent.parent / "output"


async def generate_image(prompt, size="portrait_4_3"):
    """
    调用图片生成API
    返回本地文件路径
    """
    cfg = load_config()
    api_url = cfg["image_gen"]["api_url"]

    # URL编码prompt
    encoded_prompt = urllib.parse.quote(prompt)
    url = f"{api_url}?prompt={encoded_prompt}&image_size={size}"

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    filename = f"img_{timestamp}.png"
    filepath = OUTPUT_DIR / filename

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    filepath.write_bytes(data)
                    print(f"  [图片] 生成成功: {filename} ({len(data)//1024}KB)")
                    return str(filepath)
                else:
                    print(f"  [图片] 生成失败: HTTP {resp.status}")
                    return None
    except Exception as e:
        print(f"  [图片] 生成异常: {e}")
        return None


async def generate_images_for_content(content_info):
    """
    为一条内容生成所有配图
    content_info: dict with image_prompts, platform, content_id
    """
    cfg = load_config()
    platform = content_info["platform"]
    size = cfg["image_gen"]["sizes"].get(platform, cfg["image_gen"]["default_size"])

    image_prompts = content_info.get("image_prompts", [])
    if not image_prompts:
        # 没有图片描述，根据标题生成默认描述
        title = content_info.get("title", "")
        angle = content_info.get("body", "")[:50]
        image_prompts = [
            f"{title}，{angle}，温暖生活氛围，高质量摄影，自然光线",
            f"{title}，细节特写，生活美学",
            f"{title}，氛围场景，与主题呼应"
        ]

    print(f"  [内容] 开始生成 {len(image_prompts)} 张图片 (size={size})")
    media_paths = []

    for i, prompt in enumerate(image_prompts):
        # 补充质量描述
        full_prompt = f"{prompt}，高质量，清晰，竖版构图，无水印"
        path = await generate_image(full_prompt, size)
        if path:
            media_paths.append(path)
        await asyncio.sleep(1)  # 避免请求过快

    # 更新数据库中的媒体路径
    conn = db.get_conn()
    conn.execute(
        "UPDATE contents SET media_paths=? WHERE id=?",
        (json.dumps(media_paths, ensure_ascii=False), content_info["content_id"])
    )
    conn.commit()
    conn.close()

    print(f"  [内容] 生成完毕，成功 {len(media_paths)}/{len(image_prompts)} 张")
    return media_paths


async def run_content_generation():
    """
    主入口：为所有draft状态的内容生成媒体文件
    """
    from .script_generator import run_script_generation

    # 先生成文案（如果还没有image_prompts的话）
    scripts = run_script_generation()
    if not scripts:
        print("[内容] 没有待生成的内容")
        return

    print(f"\n[内容] 开始为 {len(scripts)} 篇内容生成媒体")

    for script in scripts:
        try:
            print(f"\n  处理: {script['title']}")
            media_paths = await generate_images_for_content(script)

            if media_paths:
                db.update_content_status(script["content_id"], "ready")
                print(f"  状态: ready (媒体就绪)")
            else:
                db.update_content_status(script["content_id"], "media_failed")
                print(f"  状态: media_failed (媒体生成失败)")
        except Exception as e:
            print(f"  [错误] 内容生成失败: {e}")
            continue

    print("\n[内容] 全部内容生成完成")
