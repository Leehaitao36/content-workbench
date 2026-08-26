import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from modules import db as base_db
base_db.init_db()
conn = base_db.get_conn()
# 查看topics表结构
cursor = conn.execute("PRAGMA table_info(topics)")
print("topics表字段：")
for col in cursor.fetchall():
    print(f"  {col['name']} ({col['type']})")
# 查看contents表结构
cursor2 = conn.execute("PRAGMA table_info(contents)")
print("\ncontents表字段：")
for col in cursor2.fetchall():
    print(f"  {col['name']} ({col['type']})")
# 看下已有的topics
rows = conn.execute("SELECT id, title, platform, content_type FROM topics ORDER BY id DESC LIMIT 5").fetchall()
print("\n最近的topics：")
for r in rows:
    print(f"  ID={r['id']} | {r['title'][:40]}... | {r['platform']} | {r['content_type']}")
conn.close()
