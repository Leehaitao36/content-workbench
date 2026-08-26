"""
Gunicorn 生产环境配置
注意：不使用gevent，避免与openai库的兼容性问题
"""
import multiprocessing
import os

# 监听地址
bind = "127.0.0.1:8000"

# worker 数量：2G内存建议 2个worker（留内存给Playwright浏览器）
workers = 2

# 使用 sync worker（兼容性最好）
worker_class = "sync"

# 超时时间（浏览器操作可能比较久）
timeout = 600

# 优雅重启超时
graceful_timeout = 30

# 日志
accesslog = "logs/access.log"
errorlog = "logs/error.log"
loglevel = "info"

# PID 文件
pidfile = "logs/gunicorn.pid"

# 进程名
proc_name = "content-workbench"

# 预加载应用（减少内存占用）
preload_app = True

# 后台运行
daemon = False
