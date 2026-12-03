"""
ITGeekerIndustryWidget 应用入口

职责：
- Qt 应用初始化与事件循环
- 系统托盘管理
- 配置加载与保存
- 全局生命周期管理
"""

import sys
import os
import json

# ── 隐藏所有子进程的控制台窗口（必须在任何 import 之前生效）────────────
if sys.platform == "win32":
    import ctypes
    import subprocess
    _CREATE_NO_WINDOW = 0x08000000
    _orig_Popen_init = subprocess.Popen.__init__

    def _Popen_no_window(self, *args, **kwargs):
        if sys.platform == "win32":
            kwargs.setdefault("creationflags", 0)
            kwargs["creationflags"] |= _CREATE_NO_WINDOW
        _orig_Popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _Popen_no_window
# ────────────────────────────────────────────────────────────────────────────

from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
from PySide6.QtGui import QIcon, QAction
from PySide6.QtCore import Qt

from constants import (
    APP_VERSION,
    DEFAULT_TOP_N,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_OPACITY,
    DEFAULT_WINDOW_WIDTH,
    DEFAULT_FONT_SIZE,
    DEFAULT_FONT_WEIGHT,
    CONFIG_DIR,
    DATA_CACHE_FILE,
)
from industry_widget_window import IndustryWidget, autostart_is_enabled, autostart_set
from logger import get_logger

logger = get_logger("itgeeker.main")

# ══════════════════════════════════════════════════════════════
# 默认配置（运行时不可变的基础默认值，由 constants 提供）
# ══════════════════════════════════════════════════════════════
DEFAULT_CONFIG = {
    "refresh_interval": DEFAULT_REFRESH_INTERVAL,
    "top_n": DEFAULT_TOP_N,
    "opacity": DEFAULT_OPACITY,
    "font_size": DEFAULT_FONT_SIZE,
    "font_weight": DEFAULT_FONT_WEIGHT,
    "window_width": DEFAULT_WINDOW_WIDTH,
    "pos_x": 100,
    "pos_y": 100,
}

CONFIG_FILE = CONFIG_DIR / "config_industry.json"


def resource_path(relative_name: str) -> str:
    """
    兼容开发环境和 PyInstaller 打包后的资源路径。
    打包后资源解压在 sys._MEIPASS，开发时在当前文件所在目录。
    """
    if hasattr(sys, "_MEIPASS"):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_name)


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning("配置文件读取失败（%s），使用默认值: %s", CONFIG_FILE, e)
    return DEFAULT_CONFIG.copy()


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error("配置文件保存失败: %s", e)


def save_data_cache(widget: "IndustryWidget") -> None:
    """退出前将最后一次成功的行业数据写入缓存文件，下次启动时恢复。

    注意：bottom 可能为空列表（全市场上涨时无下跌板块），只要 top_data
    有数据就应当保存，以便下次启动恢复上涨行情展示。
    """
    if not widget.top_data:
        return
    try:
        payload = {
            "top": widget.top_data,
            "bottom": widget.bottom_data,  # 可能为空列表
            "last_fetch_time": (
                widget.last_fetch_time.isoformat() if widget.last_fetch_time else None
            ),
        }
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(DATA_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        logger.debug("行业数据缓存已保存（top=%d, bottom=%d）", len(widget.top_data), len(widget.bottom_data))
    except Exception as e:
        logger.warning("行业数据缓存保存失败: %s", e)


def load_data_cache() -> dict | None:
    """从缓存文件中恢复上次保存的行业数据；如果缓存不存在或损坏，返回 None。

    注意：bottom 可能为空列表（全市场上涨时无下跌板块），只要 top 有数据
    就视为有效缓存。
    """
    try:
        if DATA_CACHE_FILE.exists():
            with open(DATA_CACHE_FILE, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if payload.get("top"):
                logger.debug("已加载行业数据缓存（top=%d, bottom=%d）",
                             len(payload["top"]), len(payload.get("bottom", [])))
                return payload
    except Exception as e:
        logger.warning("行业数据缓存读取失败: %s", e)
    return None


def toggle_widget_visibility(widget: IndustryWidget) -> None:
    if widget.isVisible():
        widget.hide()
    else:
        widget.show()
        widget.raise_()
        widget.activateWindow()


def quit_app(app: QApplication, widget: IndustryWidget) -> None:
    if hasattr(widget, "save_callback"):
        pos = widget.pos()
        cfg = widget.settings
        cfg["pos_x"] = pos.x()
        cfg["pos_y"] = pos.y()
        cfg["window_width"] = widget.width()
        cfg["window_height"] = widget.height()
        widget.save_callback(cfg)
    save_data_cache(widget)   # 持久化最后一次行业数据
    logger.info("应用退出")
    app.quit()


def show_about_dialog() -> None:
    dlg = QDialog()
    dlg.setWindowTitle("关于")
    dlg.setFixedSize(320, 180)
    dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowStaysOnTopHint)

    layout = QVBoxLayout()
    layout.setSpacing(10)
    layout.setContentsMargins(20, 20, 20, 20)

    title_label = QLabel("ITGeeker Industry Widget")
    title_label.setAlignment(Qt.AlignCenter)
    title_font = title_label.font()
    title_font.setPointSize(13)
    title_font.setBold(True)
    title_label.setFont(title_font)

    ver_label = QLabel(f"版本：v{APP_VERSION}")
    ver_label.setAlignment(Qt.AlignCenter)

    copy_label = QLabel("Copyright © 2024 ITGeeker技术奇客")
    copy_label.setAlignment(Qt.AlignCenter)

    url_label = QLabel('<a href="https://www.itgeeker.net">https://www.itgeeker.net</a>')
    url_label.setAlignment(Qt.AlignCenter)
    url_label.setOpenExternalLinks(True)

    btn_ok = QPushButton("确定")
    btn_ok.setFixedWidth(80)
    btn_ok.clicked.connect(dlg.accept)

    btn_layout = QHBoxLayout()
    btn_layout.addStretch()
    btn_layout.addWidget(btn_ok)
    btn_layout.addStretch()

    layout.addWidget(title_label)
    layout.addWidget(ver_label)
    layout.addWidget(copy_label)
    layout.addWidget(url_label)
    layout.addLayout(btn_layout)
    dlg.setLayout(layout)
    dlg.exec()


def update_tray_tooltip(tray: QSystemTrayIcon, widget: IndustryWidget) -> None:
    """动态更新托盘 tooltip，显示版本号和当前显示数量"""
    top_n = widget.top_n if hasattr(widget, "top_n") else "?"
    tray.setToolTip(f"ITGeeker Industry Widget\nv{APP_VERSION}\n显示数量：Top {top_n}")


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    logger.info("=== 应用启动 v%s ===", APP_VERSION)

    # ── 图标 ──────────────────────────────────────────────────
    icon_path = resource_path("icon.ico")
    app_icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    settings = load_config()
    cached_data = load_data_cache()   # 可能为 None

    pos_x = settings.get("pos_x", 100)
    pos_y = settings.get("pos_y", 100)

    widget = IndustryWidget(settings, cached_data=cached_data)
    widget.save_callback = save_config
    widget.move(pos_x, pos_y)
    widget.show()

    # ── 系统托盘 ──────────────────────────────────────────────
    tray = QSystemTrayIcon(parent=app)
    tray.setIcon(app_icon)
    update_tray_tooltip(tray, widget)

    # 每次 settings 改变时同步更新 tooltip
    _orig_save = save_config

    def _save_and_refresh_tooltip(cfg: dict) -> None:
        _orig_save(cfg)
        update_tray_tooltip(tray, widget)

    widget.save_callback = _save_and_refresh_tooltip

    # ── 托盘右键菜单 ─────────────────────────────────────────
    menu = QMenu()

    show_action = QAction("显示 / 隐藏", menu)
    show_action.triggered.connect(lambda: toggle_widget_visibility(widget))
    menu.addAction(show_action)

    menu.addSeparator()

    settings_action = QAction("设置...", menu)
    settings_action.triggered.connect(lambda: widget.contextMenuEvent_settings())
    menu.addAction(settings_action)

    autostart_action = QAction("开机自动启动", menu)
    autostart_action.setCheckable(True)
    autostart_action.setChecked(autostart_is_enabled())

    def _toggle_autostart(checked: bool) -> None:
        autostart_set(checked)
        settings["autostart"] = checked
        save_config(settings)

    autostart_action.triggered.connect(_toggle_autostart)
    menu.addAction(autostart_action)

    about_action = QAction("关于", menu)
    about_action.triggered.connect(show_about_dialog)
    menu.addAction(about_action)

    menu.addSeparator()

    quit_action = QAction("退出", menu)
    quit_action.triggered.connect(lambda: quit_app(app, widget))
    menu.addAction(quit_action)

    tray.setContextMenu(menu)
    tray.show()

    def on_tray_activated(reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            toggle_widget_visibility(widget)

    tray.activated.connect(on_tray_activated)

    app.lastWindowClosed.connect(lambda: None)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
