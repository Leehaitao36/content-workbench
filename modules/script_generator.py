"""
脚本/文案生成模块 — 从选题到完整内容
流程：选题(DB) → AI生成文案 → 内容记录(DB)
"""
import json
from pathlib import Path

from . import db
from .ai_client import generate_script, load_config


def run_script_generation():
    """
    遍历pending选题，为每个选题生成文案
    生成的内容包含：标题、正文、标签、图片描述
    """
    cfg = load_config()
    persona = cfg["content_strategy"]["persona"]
    tone = cfg["content_strategy"]["tone"]

    pending = db.get_pending_topics()
    if not pending:
        print("[脚本] 没有待处理的选题")
        return []

    print(f"\n[脚本] 开始生成文案，待处理选题: {len(pending)} 个")
    results = []

    for topic in pending:
        try:
            print(f"  选题: {topic['title']} ({topic['platform']})")

            script = generate_script(
                topic_title=topic["title"],
                angle=topic["angle"],
                content_type=topic["content_type"],
                platform=topic["platform"],
                persona=persona,
                tone=tone
            )

            # 图片描述如果不存在，生成默认的
            image_prompts = script.get("image_prompts", [])
            if not image_prompts:
                image_prompts = [
                    f"{script['title']}，{topic['angle']}，温暖氛围，高质量摄影风格",
                    "细节特写，生活美学，自然光线",
                    "氛围感场景，与内容主题相关"
                ]

            # 写入内容表
            cid = db.insert_content(
                topic_id=topic["id"],
                title=script["title"],
                body=script["body"],
                tags=json.dumps(script.get("tags", []), ensure_ascii=False),
                media_paths=[],  # 图片路径待内容生成模块填充
                media_type="image" if topic["platform"] == "xiaohongshu" else "video",
                platform=topic["platform"]
            )

            # 更新选题状态
            db.update_topic_status(topic["id"], "scripted")

            # 把图片描述临时存在media_paths字段（后面内容生成模块会替换为真实路径）
            # 用一个中间表存image_prompts — 这里直接存到content的body末尾不太好
            # 更好的方式：直接在内存中返回给调用方
            results.append({
                "content_id": cid,
                "topic_id": topic["id"],
                "title": script["title"],
                "body": script["body"],
                "tags": script.get("tags", []),
                "image_prompts": image_prompts,
                "platform": topic["platform"],
                "media_type": "image" if topic["platform"] == "xiaohongshu" else "video"
            })

            print(f"    文案: {script['title'][:30]}...")
            print(f"    图片描述: {len(image_prompts)} 张")

        except Exception as e:
            print(f"  [错误] 选题 '{topic['title']}' 生成失败: {e}")
            db.update_topic_status(topic["id"], "error")
            continue

    print(f"[脚本] 完成，生成 {len(results)} 篇文案")
    return results
