"""
IMA 知识库批量导入工具
用法：python ima_import.py <目录路径> [--kb-id <知识库ID>]

前置条件：
1. 在 https://ima.qq.com/agent-interface 获取 Client ID 和 API Key
2. 填入下方配置或通过命令行参数传入
"""
import sys
import os
import json
import time
import argparse
import requests
from pathlib import Path

# ====== 配置 ======
CLIENT_ID = os.environ.get("IMA_CLIENT_ID", "your-ima-client-id")
API_KEY = os.environ.get("IMA_API_KEY", "your-ima-api-key")
BASE_URL = "https://ima.qq.com/openapi"

HEADERS = {
    "Content-Type": "application/json",
    "ima-openapi-clientid": CLIENT_ID,
    "ima-openapi-apikey": API_KEY,
}


def get_knowledge_bases():
    """获取可用的知识库列表"""
    resp = requests.post(
        f"{BASE_URL}/wiki/v1/get_addable_knowledge_base_list",
        headers=HEADERS,
        json={"cursor": "", "limit": 50}
    )
    data = resp.json()
    if data.get("code") == 0:
        bases = data.get("data", {}).get("addable_knowledge_base_list", [])
        for kb in bases:
            print(f"  [{kb.get('id', '?')}] {kb.get('name', '未命名')}")
        return bases
    else:
        print(f"  错误: {data}")
        return []


def create_note(title, content, folder_name=""):
    """创建笔记（方式一：纯文本/Markdown）"""
    payload = {
        "content_format": 1,  # 1=Markdown
        "content": content,
    }
    if folder_name:
        payload["folder_name"] = folder_name

    resp = requests.post(
        f"{BASE_URL}/note/v1/import_doc",
        headers=HEADERS,
        json=payload
    )
    data = resp.json()
    if data.get("code") == 0:
        note_id = data.get("data", {}).get("note_id", "")
        print(f"  笔记创建成功: {title} (id={note_id})")
        return note_id
    else:
        print(f"  笔记创建失败: {data}")
        return None


def add_to_knowledge_base(kb_id, note_id, title, folder_id=""):
    """将笔记添加到知识库"""
    payload = {
        "media_type": 11,  # 11=笔记
        "title": title,
        "knowledge_base_id": kb_id,
        "note_info": {"content_id": note_id}
    }
    if folder_id:
        payload["folder_id"] = folder_id

    resp = requests.post(
        f"{BASE_URL}/wiki/v1/add_knowledge",
        headers=HEADERS,
        json=payload
    )
    data = resp.json()
    return data.get("code") == 0


def import_markdown_file(file_path, kb_id, folder_id=""):
    """导入单个 Markdown 文件到 IMA 知识库"""
    path = Path(file_path)
    title = path.stem  # 文件名作为标题
    content = path.read_text(encoding="utf-8")

    print(f"\n  导入: {path.name}")

    # 步骤1: 创建笔记
    note_id = create_note(title, content)
    if not note_id:
        return False

    # 步骤2: 添加到知识库
    success = add_to_knowledge_base(kb_id, note_id, title, folder_id)
    if success:
        print(f"  已添加到知识库: {title}")
    else:
        print(f"  添加到知识库失败")
    return success


def batch_import(directory, kb_id, folder_id=""):
    """批量导入目录下所有 .md 文件"""
    md_files = sorted(Path(directory).glob("*.md"))
    if not md_files:
        print(f"  目录中没有 .md 文件: {directory}")
        return

    print(f"\n{'='*60}")
    print(f"  IMA 知识库批量导入")
    print(f"  目录: {directory}")
    print(f"  文件数: {len(md_files)}")
    print(f"  知识库ID: {kb_id}")
    print(f"{'='*60}\n")

    success_count = 0
    for f in md_files:
        if import_markdown_file(f, kb_id, folder_id):
            success_count += 1
        time.sleep(0.5)  # 避免请求过快

    print(f"\n{'='*60}")
    print(f"  导入完成: {success_count}/{len(md_files)} 成功")
    print(f"{'='*60}")


def main():
    parser = argparse.ArgumentParser(description="IMA 知识库批量导入工具")
    parser.add_argument("directory", help="要导入的文件目录")
    parser.add_argument("--kb-id", help="目标知识库ID（不指定则列出可用知识库）")
    parser.add_argument("--folder-id", default="", help="目标文件夹ID（可选）")
    parser.add_argument("--list", action="store_true", help="列出可用知识库")
    args = parser.parse_args()

    if not CLIENT_ID or not API_KEY:
        print("请先配置 CLIENT_ID 和 API_KEY！")
        print("获取地址: https://ima.qq.com/agent-interface")
        print("编辑本文件顶部的 CLIENT_ID 和 API_KEY 变量")
        return

    if args.list or not args.kb_id:
        print("\n可用知识库列表:")
        get_knowledge_bases()
        print("\n使用 --kb-id <ID> 指定目标知识库")
        return

    batch_import(args.directory, args.kb_id, args.folder_id)


if __name__ == "__main__":
    main()
