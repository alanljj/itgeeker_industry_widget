"""
ITGeekerIndustryWidget 全局常量配置

所有跨模块共享的常量、版本号、API配置均在此定义。
修改此文件后，下次运行时自动生效。
"""

import os
import json
from pathlib import Path
from typing import TypedDict

# ══════════════════════════════════════════════════════════════
# 版本信息（单一数据源）
# ══════════════════════════════════════════════════════════════
APP_VERSION = "1.3.6.0"

# ══════════════════════════════════════════════════════════════
# API 配置
# ══════════════════════════════════════════════════════════════
# 默认 API 节点列表（备用）；运行时优先从配置文件读取
DEFAULT_API_NODES = [
    "push2delay.eastmoney.com",
    "push2delay2.eastmoney.com",
]

REQUEST_TIMEOUT = 8          # 单次请求超时（秒）
RETRY_COUNT = 3              # HTTPAdapter 重试次数
RETRY_BACKOFF_FACTOR = 0.5  # 重试间隔递增因子
REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/"
}
# 行业板块 API 参数
INDUSTRY_API_PARAMS = "pn=1&pz=200&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281&fltt=2&invt=2&fid=f3&fs=m:90+t:2+f:!50"

# ══════════════════════════════════════════════════════════════
# UI 配置默认值
# ══════════════════════════════════════════════════════════════
DEFAULT_TOP_N = 10
DEFAULT_REFRESH_INTERVAL = 10    # 自动刷新间隔（秒）
DEFAULT_OPACITY = 220            # 背景不透明度 (50-255)
DEFAULT_WINDOW_WIDTH = 428
WINDOW_MIN_WIDTH = 280
WINDOW_MIN_HEIGHT = 150
DISPLAY_RESTORE_DEBOUNCE_MS = 800  # 显示器休眠唤醒/拓扑变更后的防抖恢复延迟（毫秒）
DEFAULT_FONT_SIZE = 10
FONT_SIZE_MIN = 8
FONT_SIZE_MAX = 24
DEFAULT_FONT_WEIGHT = "medium"
FONT_WEIGHT_OPTIONS: list[tuple[str, str]] = [
    ("light", "细体"),
    ("normal", "常规"),
    ("medium", "适中"),
    ("demibold", "半粗"),
    ("bold", "粗体"),
    ("extrabold", "特粗"),
]

# ══════════════════════════════════════════════════════════════
# 配置文件路径
# ══════════════════════════════════════════════════════════════
def _get_config_base_dir() -> Path:
    """返回配置目录路径：~/itgeeker_widget_config/"""
    return Path(os.path.expanduser("~")) / "itgeeker_widget_config"

CONFIG_DIR = _get_config_base_dir()
APP_CONFIG_FILE = CONFIG_DIR / "config_industry.json"
API_CONFIG_FILE = CONFIG_DIR / "api_config.json"
DATA_CACHE_FILE = CONFIG_DIR / "cache_industry.json"   # 行业数据持久缓存
LOG_DIR = CONFIG_DIR / "logs"

# ══════════════════════════════════════════════════════════════
# 配置管理类
# ══════════════════════════════════════════════════════════════
class ApiConfig(TypedDict, total=False):
    api_nodes: list[str]
    request_timeout: int


def load_api_config() -> ApiConfig:
    """
    从配置文件加载 API 设置；若文件不存在或解析失败，返回默认值。
    用户可通过编辑 api_config.json 自定义 API 节点，无需重新打包。
    """
    try:
        if API_CONFIG_FILE.exists():
            with open(API_CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg: ApiConfig = json.load(f)
                # 验证必要字段
                if cfg.get("api_nodes") and isinstance(cfg["api_nodes"], list):
                    return cfg
    except Exception:
        pass
    # 返回默认配置
    return ApiConfig(api_nodes=DEFAULT_API_NODES, request_timeout=REQUEST_TIMEOUT)


def save_api_config(cfg: ApiConfig) -> bool:
    """保存 API 配置到文件"""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(API_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False
