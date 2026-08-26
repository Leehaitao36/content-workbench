import sys
import os
import json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ===== 知识条目内容 =====
KB_TITLE = "B2B工厂账号内容框架拆解：金顺印刷-定制包装厂家"
KB_CATEGORY = "deconstruction"
KB_SOURCE = "抖音 @金顺印刷-定制包装厂家 · 1057条作品分析"

KB_CONTENT_MD = """# B2B工厂账号内容框架拆解：金顺印刷-定制包装厂家

## 账号画像
- **主体**: 深圳市金顺印刷有限公司，2010年成立，IP属地广东
- **人设**: 龙姐 — 25年包装行业经验，工厂老板娘亲自出镜
- **工厂**: 1-4楼共8000平，自有设计团队，FSC环保认证
- **核心卖点**: 一站式包装方案，折叠盒省运费，支持上百种盒型定制
- **数据**: 1057条作品，3175获赞

## 6大内容栏目框架

### 1. 产品展示类（约40%）
实拍不同盒型成品，展示工艺细节（烫金、UV、镭射银），突出"一秒成型/打平"卖点。
代表：天地盖礼盒、折叠盒、抽屉盒、手提折叠礼盒

### 2. 行业避坑类（约20%）
龙姐口播解答客户常见疑虑：隐形收费、色差处理、价格差异原因。建立专业信任感。
标题用疑问句："包装厂有隐形收费？""同样都是折叠盒，为什么价格差了这么多？"

### 3. 工厂实力类（约15%）
展示车间、产线、占地规模、出货堆积场景。用"满山遍野的包装"等视觉冲击画面建立规模感。

### 4. 外贸出口类（约10%）
强调出口资质（FSC认证）、海外客户案例（澳洲/美国/欧洲），塑造国际信任背书。

### 5. 节日营销类（约10%）
中秋礼盒、圣诞礼品包装等节日节点提前1-2个月布局，借势营销。

### 6. 工厂日常类（约5%）
老板深夜还在岗位、车间换主管等。塑造"踏实制造业"人设，拉近距离感。

## 爆款规律分析

| 视频 | 点赞数 | 爆款要素 |
|---|---|---|
| 定制手提折叠礼盒 | 1.5万 | 动态展示+皮质提手+烫金工艺 |
| 一片式折叠盒一秒成型 | 6052 | 动态变化+省仓储运费卖点 |
| 高端香薰杯天地盖礼盒 | 104 | 满版烫金UV+滑落开盖 |
| 出口澳大利亚包装 | 6 | 规模视觉冲击+出口背书 |
| 有隐形收费？ | 14 | 痛点疑问标题+龙姐人设 |

## 爆款公式
**动态产品展示 + 痛点疑问标题 + 人设背书 + 5标签矩阵**

## 话题标签策略
- 大词引流：#礼品盒定制 #包装盒定制
- 精准词过滤：#折叠盒定制 #深圳包装厂
- 场景词覆盖：#出口包装定制 #外贸包装厂 #节日礼盒

## 可复用策略

1. **B2B工厂号核心人设** = 老板/老板娘亲自出镜 + 行业年限背书
2. **产品视频必须有动态变化**（折叠/展开/抽拉/滑落），静态展示无流量
3. **标题用疑问句**（"为什么…？""有隐形收费？"）比陈述句点击率高3-5倍
4. **标签策略**：1大词引流 + 2精准词过滤 + 2场景词覆盖长尾
5. **节日营销提前1-2个月布局**，而非节日当周才发
"""

KB_CONTENT_PLAIN = KB_CONTENT_MD  # Markdown格式同时用于两个平台

# ===== 1. 导入工作台知识库 =====
print("=" * 50)
print("  [1] 导入工作台知识库")
print("=" * 50)
try:
    from workbench_db import init_workbench_db, get_conn, insert_knowledge
    init_workbench_db()
    insert_knowledge(KB_CATEGORY, KB_TITLE, KB_CONTENT_PLAIN, source=KB_SOURCE)
    print("  ✓ 工作台知识库导入成功！")

    # 验证
    conn = get_conn()
    rows = conn.execute("SELECT id, title, category, source FROM knowledge_entries ORDER BY id DESC LIMIT 1").fetchall()
    for r in rows:
        print(f"  ID={r['id']} | {r['title']} | {r['category']}")
    conn.close()
except Exception as e:
    print(f"  ✗ 工作台导入失败: {e}")
    import traceback
    traceback.print_exc()

# ===== 2. 导入 IMA 知识库 =====
print("\n" + "=" * 50)
print("  [2] 导入 IMA 知识库")
print("=" * 50)
try:
    from ima_import import HEADERS, BASE_URL, get_knowledge_bases, create_note, add_to_knowledge_base
    import requests

    # 先列出可用知识库
    print("\n  获取可用知识库列表...")
    resp = requests.post(
        f"{BASE_URL}/wiki/v1/get_addable_knowledge_base_list",
        headers=HEADERS,
        json={"cursor": "", "limit": 50},
        timeout=15
    )
    data = resp.json()
    if data.get("code") == 0:
        bases = data.get("data", {}).get("addable_knowledge_base_list", [])
        print(f"  找到 {len(bases)} 个知识库:")
        for kb in bases:
            print(f"    [{kb.get('id', '?')}] {kb.get('name', '未命名')}")

        if not bases:
            print("  ✗ 没有可用的知识库，跳过 IMA 导入")
        else:
            # 用第一个知识库（或让用户选择）
            kb_id = bases[0].get("id", "")
            kb_name = bases[0].get("name", "未命名")
            print(f"\n  目标知识库: {kb_name} ({kb_id})")

            # 步骤1: 创建笔记
            print("\n  创建笔记...")
            note_id = create_note(KB_TITLE, KB_CONTENT_PLAIN)
            if note_id:
                print(f"  ✓ 笔记创建成功: {note_id}")

                # 步骤2: 添加到知识库
                print("  添加到知识库...")
                success = add_to_knowledge_base(kb_id, note_id, KB_TITLE)
                if success:
                    print(f"  ✓ IMA 知识库导入成功！")
                else:
                    print(f"  ✗ 添加到知识库失败")
            else:
                print(f"  ✗ 笔记创建失败")
    else:
        print(f"  ✗ 获取知识库列表失败: {data}")
except Exception as e:
    print(f"  ✗ IMA 导入失败: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 50)
print("  导入完成！")
print("=" * 50)
