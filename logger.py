"""
ITGeekerIndustryWidget 结构化日志模块

提供全项目统一的日志配置：
- 控制台彩色输出（仅 DEBUG 模式可见）
- 文件输出：logs/itgeeker_widget_YYYYMMDD.log
- 日志分级：DEBUG / INFO / WARNING / ERROR / CRITICAL
"""

import os
import sys
import logging
from pathlib import Path
from datetime import datetime
from logging.handlers import RotatingFileHandler

# 日志目录（延迟创建，避免模块加载时目录不存在）
_LOG_DIR: Path | None = None


# ══════════════════════════════════════════════════════════════
# 工具函数
# ══════════════════════════════════════════════════════════════
def _check_color_available() -> bool:
    """检测是否启用彩色输出（兼容 PyInstaller 打包环境）"""
    try:
        return bool(sys.stdout and sys.stdout.isatty() and os.name == "nt")
    except (AttributeError, TypeError):
        return False


# ══════════════════════════════════════════════════════════════
# 格式化器
# ══════════════════════════════════════════════════════════════
class ColoredFormatter(logging.Formatter):
    """控制台用 ANSI 彩色格式formatter（只在 TTY 终端生效）"""

    COLORS = {
        "DEBUG":    "\033[36m",    # 青色
        "INFO":     "\033[32m",    # 绿色
        "WARNING":  "\033[33m",    # 黄色
        "ERROR":    "\033[31m",    # 红色
        "CRITICAL": "\033[35m",    # 紫色
        "RESET":    "\033[0m",
    }

    _use_color = _check_color_available()

    def format(self, record: logging.LogRecord) -> str:
        if self._use_color and record.levelname in self.COLORS:
            color = self.COLORS[record.levelname]
            reset = self.COLORS["RESET"]
            record.levelname = f"{color}{record.levelname}{reset}"
        return super().format(record)


def _get_log_dir() -> Path:
    """懒加载日志目录"""
    global _LOG_DIR
    if _LOG_DIR is None:
        # 复用 constants 中的路径
        try:
            from constants import LOG_DIR
            _LOG_DIR = LOG_DIR
        except ImportError:
            # constants 未就绪时用 fallback
            _LOG_DIR = Path(__file__).parent / "logs"
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
    return _LOG_DIR


def setup_logger(name: str = "itgeeker", level: int = logging.INFO) -> logging.Logger:
    """
    获取或创建命名的 logger 实例。

    Args:
        name: logger 名称，建议用模块名 __name__
        level: 日志级别，默认 INFO

    Returns:
        配置好的 logger 实例
    """
    logger = logging.getLogger(name)
    if logger.handlers:  # 避免重复添加 handler
        return logger

    logger.setLevel(level)
    logger.propagate = False  # 不向上传播到 root logger

    # ── 控制台 Handler ──────────────────────────────────────
    console = logging.StreamHandler(sys.stdout if sys.stdout else sys.stderr)
    console.setLevel(logging.DEBUG)
    console_format = ColoredFormatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    console.setFormatter(console_format)
    logger.addHandler(console)

    # ── 文件 Handler（带轮转，防止日志无限膨胀）─────────────
    log_dir = _get_log_dir()
    file_handler = RotatingFileHandler(
        log_dir / f"itgeeker_widget_{datetime.now().strftime('%Y%m%d')}.log",
        maxBytes=2 * 1024 * 1024,  # 2 MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s.%(funcName)s:%(lineno)d - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(file_format)
    logger.addHandler(file_handler)

    return logger


# ── 默认 logger 实例（模块级别单例）────────────────────────
_default_logger: logging.Logger | None = None


def get_logger(name: str = "itgeeker") -> logging.Logger:
    """获取默认 logger（延迟初始化，避免循环导入）"""
    global _default_logger
    if _default_logger is None:
        _default_logger = setup_logger(name)
    return _default_logger
