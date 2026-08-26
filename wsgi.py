"""
WSGI 入口文件 - 用于 Gunicorn 启动
"""
import os
import sys
from pathlib import Path

# 确保工作目录正确
BASE_DIR = Path(__file__).parent
os.chdir(str(BASE_DIR))
sys.path.insert(0, str(BASE_DIR))

# 加载 .env 配置（如果存在）
try:
    from dotenv import load_dotenv
    env_file = BASE_DIR / '.env'
    if env_file.exists():
        load_dotenv(env_file)
except ImportError:
    pass

# 导入 Flask 应用
from workbench_app import app

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
