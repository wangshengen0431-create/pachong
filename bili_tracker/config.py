import sys
from pathlib import Path

# 兼容源码运行与 PyInstaller 打包后的 .exe 路径
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "tracker.db"

# 优先读取同目录下的 auth.json；源码模式下回退兼容 bili_spider_demo/auth.json
LOCAL_AUTH_FILE = BASE_DIR / "auth.json"
LEGACY_AUTH_FILE = BASE_DIR.parent / "bili_spider_demo" / "auth.json"
AUTH_FILE = LOCAL_AUTH_FILE if LOCAL_AUTH_FILE.exists() or getattr(sys, "frozen", False) else LEGACY_AUTH_FILE

# 默认追踪的 UP 主
DEFAULT_MID = 486922989
DEFAULT_LIMIT = 30

# 并发与防风控配置
MAX_CONCURRENCY = 5       # 最大同时并发请求数（避免触发 B 站 412 风控）
REQUEST_DELAY_SEC = 0.4   # 每次请求后的温和间隔（秒）
MAX_RETRIES = 3           # 单请求失败最大重试次数
REQUEST_TIMEOUT = 15.0    # 超时时间（秒）

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
