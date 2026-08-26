"""
DeepSeek AI 客户端 — 统一封装选题、脚本、回复生成
"""
import json
import yaml
from pathlib import Path
from openai import OpenAI

CONFIG_PATH = Path(__file__).parent.parent / "config.yaml"


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_client():
    cfg = load_config()
    return OpenAI(
        api_key=cfg["ai"]["api_key"],
        base_url=cfg["ai"]["base_url"],
    ), cfg


def chat(system_prompt, user_prompt, temperature=None):
    """通用对话接口"""
    client, cfg = get_client()
    resp = client.chat.completions.create(
        model=cfg["ai"]["model"],
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=cfg["ai"]["max_tokens"],
        temperature=temperature or cfg["ai"]["temperature"],
    )
    return resp.choices[0].message.content


def chat_json(system_prompt, user_prompt, temperature=0.3):
    """要求返回JSON的对话"""
    client, cfg = get_client()
    resp = client.chat.completions.create(
        model=cfg["ai"]["model"],
        messages=[
            {"role": "system", "content": system_prompt + "\n必须返回合法JSON，不要加markdown代码块。"},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=cfg["ai"]["max_tokens"],
        temperature=temperature,
    )
    content = resp.choices[0].message.content.strip()
    # 清理可能的markdown包裹
    if content.startswith("```"):
        content = content.split("\n", 1)[1] if "\n" in content else content
        content = content.rsplit("```", 1)[0]
    return json.loads(content)


# ====== 选题生成 ======
def generate_topics(keywords, persona, count=3):
    """根据关键词和人设生成选题（参考金顺印刷内容策略）"""
    system = """你是一个包装印刷行业的短视频内容策划专家。
参考账号「金顺印刷-定制包装厂家」策略：
- 定位：包装印刷行业老板娘，25年包装经验，一站式包装定制方案
- 爆款标题公式：疑问对比型/避坑型/创意展示型/人设背书型/节日营销型
- 内容结构：6镜头制（开场钩子→产品拆解→动态演示→人设背书→工厂实力→引导转化）
- 爆款要素：动态展示+痛点疑问+人设背书+标签矩阵
"""
    user = f"""账号人设：{persona}
关键词池：{", ".join(keywords)}

请生成{count}个有潜力的选题，要求：
1. 参考爆款标题公式，标题要有悬念或痛点共鸣
2. 选题要直击品牌方/采购方的包装定制痛点
3. 每个选题包含：
   - title: 标题（15-25字，参考爆款公式）
   - angle: 内容角度/切入点（一句话描述）
   - content_type: 内容形式（产品展示/行业避坑/工厂实力/节日营销）
   - platform: 适合发布的平台（douyin或xiaohongshu）
   - chapter_outline: 6镜头简要大纲（每镜头一句话）

返回JSON数组格式：
[{{"title":"...","angle":"...","content_type":"...","platform":"...","chapter_outline":["开场钩子...","产品拆解...","动态演示...","人设背书...","工厂实力...","引导转化..."]}}]
"""
    return chat_json(system, user)


# ====== 脚本/文案生成 ======
def generate_script_with_kb(topic_title, angle, content_type, platform, persona, tone, kb_context=""):
    """根据选题和知识库生成完整文案（严格遵循知识库内容框架）"""
    platform_name = "小红书" if platform == "xiaohongshu" else "抖音"

    if platform == "douyin":
        system = f"""你是包装印刷行业抖音内容创作专家，擅长写{content_type}类内容。
你必须严格遵循知识库中定义的内容框架、爆款公式和6镜头结构，不得脱离知识库方向。

=== 知识库内容 ===
{kb_context}

=== 账号人设 ===
{persona}
"""
        user = f"""请严格基于知识库中的内容框架，创作一条抖音视频脚本：

选题：{topic_title}
角度：{angle}
语气：{tone}

要求：
1. 标题参考知识库中的爆款公式（疑问句/悬念/痛点），15-25字
2. 正文严格按知识库定义的6镜头结构撰写：开场钩子→产品拆解→动态演示→人设背书→工厂实力→引导转化
3. 每镜头50-100字
4. 话题标签遵循知识库中的5标签矩阵策略（1大词引流+2精准词过滤+2场景词覆盖）
5. 封面描述要体现动态展示或视觉冲击

返回JSON：
{{
  "title": "标题",
  "body": "正文内容（6镜头，每镜头用【镜头X】开头）",
  "tags": ["标签1","标签2","标签3","标签4","标签5"],
  "image_prompts": ["封面画面描述"]
}}
"""
    else:
        system = f"""你是{platform_name}包装印刷行业内容创作专家。
你必须严格遵循知识库中定义的内容框架和爆款公式，不得脱离知识库方向。

=== 知识库内容 ===
{kb_context}

=== 账号人设 ===
{persona}
"""
        user = f"""请严格基于知识库中的内容框架，创作一条{platform_name}内容：

选题：{topic_title}
角度：{angle}
语气：{tone}

要求：
1. 标题参考知识库爆款公式，15-20字
2. 正文200-400字，小红书风格，有emoji和分点
3. 话题标签遵循知识库5标签矩阵策略
4. 图片描述：包装成品展示/工艺细节/工厂场景

返回JSON：
{{
  "title": "标题",
  "body": "正文内容",
  "tags": ["标签1","标签2","标签3","标签4","标签5"],
  "image_prompts": ["图1描述","图2描述","图3描述"]
}}
"""
    return chat_json(system, user)


def generate_script(topic_title, angle, content_type, platform, persona, tone):
    """根据选题生成完整文案（抖音用6镜头结构，小红书用图文种草格式）"""
    platform_name = "小红书" if platform == "xiaohongshu" else "抖音"

    if platform == "douyin":
        system = f"""你是包装印刷行业抖音内容创作专家，擅长写{content_type}类内容。
参考「金顺印刷」的内容结构：6镜头制，每镜头3-15秒，总时长45秒。
镜头模板：开场钩子→产品拆解→动态演示→人设背书→工厂实力→引导转化
爆款要素：动态展示+痛点疑问标题+龙姐人设背书+5标签矩阵
"""
        user = f"""请根据以下信息创作一条抖音视频脚本：

选题：{topic_title}
角度：{angle}
人设：{persona}
语气：{tone}

要求：
1. 标题要吸引人，15-25字，参考爆款公式（疑问句/悬念/痛点）
2. 正文按6镜头结构撰写，每镜头50-100字
3. 提供5个话题标签（大词引流+精准词过滤+场景词覆盖）
4. 图片描述：描述视频封面画面内容

返回JSON：
{{
  "title": "标题",
  "body": "正文内容（6镜头，每镜头用【镜头X】开头）",
  "tags": ["标签1","标签2","标签3","标签4","标签5"],
  "image_prompts": ["封面画面描述"]
}}
"""
    else:
        system = f"你是{platform_name}包装印刷行业内容创作专家，擅长写{content_type}类内容。参考包装定制种草图文风格。"
        user = f"""请根据以下信息创作一条{platform_name}内容：

选题：{topic_title}
角度：{angle}
人设：{persona}
语气：{tone}

要求：
1. 标题要吸引人，15-20字
2. 正文200-400字，小红书风格，有emoji和分点
3. 提供5个话题标签（大词引流+精准词过滤+场景词覆盖）
4. 图片描述：描述3张配图的画面内容（包装成品展示/工艺细节/工厂场景）

返回JSON：
{{
  "title": "标题",
  "body": "正文内容",
  "tags": ["标签1","标签2","标签3","标签4","标签5"],
  "image_prompts": ["图1描述","图2描述","图3描述"]
}}
"""
    return chat_json(system, user)


# ====== 评论/私信回复生成 ======
def generate_reply(comment_text, post_title, persona, tone):
    """为评论生成AI回复"""
    system = "你是一个社交媒体运营专家，负责回复粉丝评论。"
    user = f"""评论内容：{comment_text}
原帖标题：{post_title}
账号人设：{persona}
语气：{tone}

要求：
- 回复要自然、真诚，像真人
- 30-60字
- 可以适当带emoji
- 不要过于营销

直接返回回复文本，不要加引号或其他格式。
"""
    return chat(system, user, temperature=0.9)


# ====== 热点分析 ======
def analyze_trends(raw_hot_words, persona, keywords):
    """分析热点词，筛选出适合的选题方向（结合包装印刷定位）"""
    system = """你是热点分析专家，擅长从热搜词中挖掘内容机会。
账号定位：包装印刷行业老板娘，专注定制包装方案、礼盒设计和工厂实拍分享。
选题偏好：产品展示、行业避坑、工厂实力、外贸出口、节日营销。
标题风格参考：疑问对比型/避坑型/创意展示型/人设背书型/节日营销型。
"""
    user = f"""当前热搜词：{", ".join(raw_hot_words)}
账号人设：{persona}
账号关注领域：{", ".join(keywords)}

从热搜中筛选3个与账号人设最相关的选题方向。
对于每个选题，给出：
1. keyword: 关联的热搜词
2. title: 内容标题
3. angle: 切入角度
4. content_type: 内容形式（产品展示/行业避坑/工厂实力/节日营销）
5. platform: 推荐平台(douyin/xiaohongshu)
6. reason: 为什么这个选题好（一句话）

返回JSON数组。
"""
    return chat_json(system, user)
