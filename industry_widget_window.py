"""
ITGeekerIndustryWidget 主窗口模块

职责：
- 行业板块涨跌幅数据展示（自定义无边框窗口）
- 设置对话框
- 成分股查询对话框（含 CSV 导出）
- 异步数据加载，不阻塞 UI
"""

import sys
import ctypes
import datetime
import winreg
from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtGui import QPainter, QColor, QFont, QPen, QBrush, QPainterPath, QCursor
from PySide6.QtWidgets import (
    QWidget, QMenu, QInputDialog, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QSpinBox, QSlider, QCheckBox, QPushButton, QApplication,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox,
)

from constants import (
    APP_VERSION,
    DEFAULT_TOP_N,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_OPACITY,
    WINDOW_MIN_HEIGHT,
)
from async_workers import DataFetchWorker, StockFetchWorker
from market_schedule import is_trading_time, get_market_status_text, format_last_fetch_time
from logger import get_logger

logger = get_logger("itgeeker.window")

# ── 开机自启注册表工具 ─────────────────────────────────────────
_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_NAME = "ITGeekerIndustryWidget"


def _get_downloads_folder() -> str:
    """通过 Windows Shell API 获取用户 Downloads 文件夹路径"""
    from ctypes import POINTER, c_wchar_p, windll

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_uint8 * 8),
        ]

    FOLDERID_Downloads = GUID(
        0x374DE290, 0x123F, 0x4565,
        (ctypes.c_uint8 * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B)
    )

    try:
        windll.shell32.SHGetKnownFolderPath.argtypes = [
            POINTER(GUID), ctypes.c_uint32, ctypes.c_void_p, POINTER(c_wchar_p)
        ]
        windll.shell32.SHGetKnownFolderPath.restype = ctypes.HRESULT
        path_ptr = c_wchar_p()
        hr = windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(FOLDERID_Downloads), 0, None, ctypes.byref(path_ptr)
        )
        if hr == 0:
            return path_ptr.value
    except Exception:
        pass

    try:
        from os.path import expanduser, join
        return join(expanduser("~"), "Downloads")
    except Exception:
        return ""


def _get_exe_path() -> str:
    """返回当前可执行文件路径（开发环境返回 python + 脚本路径）。"""
    if getattr(sys, "frozen", False):
        return sys.executable
    from os.path import dirname, abspath
    main_script = join(dirname(abspath(__file__)), "main.py")  # type: ignore
    return f'"{sys.executable}" "{main_script}"'

from os.path import join  # noqa: E402


def autostart_is_enabled() -> bool:
    """检查注册表中是否已注册开机自启。"""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_KEY, 0, winreg.KEY_READ)
        value, _ = winreg.QueryValueEx(key, _APP_NAME)
        winreg.CloseKey(key)
        return bool(value)
    except (FileNotFoundError, OSError):
        return False
    except Exception:
        return False


def autostart_set(enabled: bool) -> bool:
    """写入或删除注册表开机自启项，返回操作是否成功。"""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_KEY, 0, winreg.KEY_SET_VALUE)
        if enabled:
            winreg.SetValueEx(key, _APP_NAME, 0, winreg.REG_SZ, _get_exe_path())
        else:
            try:
                winreg.DeleteValue(key, _APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
        return True
    except Exception as e:
        logger.error("autostart_set 操作失败: %s", e)
        return False


# ══════════════════════════════════════════════════════════════
# 设置对话框
# ══════════════════════════════════════════════════════════════
class SettingsDialog(QDialog):
    def __init__(
        self,
        current_top_n: int,
        current_opacity: int,
        current_autostart: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(300, 190)

        self._top_n = current_top_n
        self._opacity = current_opacity

        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        # 显示数量
        h1 = QHBoxLayout()
        h1.addWidget(QLabel("显示数量(1-50):"))
        self.spin_n = QSpinBox()
        self.spin_n.setRange(1, 50)
        self.spin_n.setValue(self._top_n)
        h1.addWidget(self.spin_n)
        layout.addLayout(h1)

        # 透明度
        h2 = QHBoxLayout()
        h2.addWidget(QLabel("背景不透明度:"))
        self.slider_op = QSlider(Qt.Horizontal)
        self.slider_op.setRange(50, 255)
        self.slider_op.setValue(self._opacity)
        h2.addWidget(self.slider_op)
        layout.addLayout(h2)

        # 开机自动启动
        self.chk_autostart = QCheckBox("随 Windows 开机自动启动")
        self.chk_autostart.setChecked(current_autostart)
        layout.addWidget(self.chk_autostart)

        # 按钮
        h3 = QHBoxLayout()
        btn_ok = QPushButton("确认")
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        h3.addStretch()
        h3.addWidget(btn_ok)
        h3.addWidget(btn_cancel)
        layout.addLayout(h3)

        self.setLayout(layout)

    def get_settings(self) -> tuple[int, int, bool]:
        return self.spin_n.value(), self.slider_op.value(), self.chk_autostart.isChecked()


# ══════════════════════════════════════════════════════════════
# 成分股查询对话框
# ══════════════════════════════════════════════════════════════
class StockListDialog(QDialog):
    """显示行业成分股列表的对话框，异步加载，支持导出 CSV。"""

    def __init__(self, industry_name: str, industry_code: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.industry_name = industry_name
        self.industry_code = industry_code
        self.stock_data: list[dict] = []
        self._worker: StockFetchWorker | None = None

        self.setWindowTitle(f"成分股 - {industry_name}")
        self.resize(580, 480)

        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # 标题行
        header_layout = QHBoxLayout()
        self.title_label = QLabel(f"<b>{industry_name}</b>  加载中...")
        self.title_label.setStyleSheet("font-size:14px; color:#ddd;")
        header_layout.addWidget(self.title_label)
        header_layout.addStretch()

        self.btn_export = QPushButton("导出 CSV")
        self.btn_export.setFixedWidth(90)
        self.btn_export.clicked.connect(self._do_export)
        self.btn_export.setEnabled(False)
        header_layout.addWidget(self.btn_export)

        layout.addLayout(header_layout)

        # 表格
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["代码", "名称", "现价", "涨跌额", "涨跌幅"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet("""
            QTableWidget { background:#1e2030; color:#e0e0e0; font-size:13px; }
            QTableWidget::item { padding:4px 6px; }
            QTableWidget::item:alternate { background:#252840; }
            QHeaderView::section { background:#2a2d45; color:#aabbcc; padding:4px; font-weight:bold; border:none; }
            QTableWidget::item:selected { background:#2a4a8a; color:#fff; }
        """)
        layout.addWidget(self.table)

        # 按钮行
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_close = QPushButton("关闭")
        btn_close.setFixedWidth(80)
        btn_close.clicked.connect(self._on_close)
        btn_layout.addWidget(btn_close)
        layout.addLayout(btn_layout)

        self.setLayout(layout)
        self._start_fetch()

    def _start_fetch(self) -> None:
        """启动异步数据获取"""
        self._worker = StockFetchWorker(self.industry_code, self.industry_name)
        self._worker.data_ready.connect(self._on_data_ready)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_data_ready(self, data: list[dict]) -> None:
        """后台线程数据就绪回调（在主线程执行，可安全操作 UI）"""
        self.stock_data = data
        self._populate_table()
        self.title_label.setText(
            f"<b>{self.industry_name}</b>  成分股（共 {len(data)} 只）"
        )
        self.btn_export.setEnabled(bool(data))

    def _on_error(self, msg: str) -> None:
        """数据获取失败回调"""
        self.title_label.setText(f"<b>{self.industry_name}</b>  获取失败：{msg}")
        logger.warning("成分股加载失败 [%s]: %s", self.industry_name, msg)

    def _populate_table(self) -> None:
        self.table.setRowCount(len(self.stock_data))
        for row, s in enumerate(self.stock_data):
            try:
                pct = float(s["change_percent"])
            except (TypeError, ValueError):
                pct = 0.0

            try:
                price_str = f"{float(s['price']):.2f}"
            except (TypeError, ValueError):
                price_str = str(s["price"])

            try:
                change_str = f"{float(s['change']):+.2f}"
            except (TypeError, ValueError):
                change_str = str(s["change"])

            pct_str = f"{pct:+.2f}%"

            # 根据涨跌设置颜色
            if pct > 0:
                fg = QColor(255, 100, 100)
            elif pct < 0:
                fg = QColor(80, 220, 110)
            else:
                fg = QColor(180, 180, 180)

            items = [
                QTableWidgetItem(s["code"]),
                QTableWidgetItem(s["name"]),
                QTableWidgetItem(price_str),
                QTableWidgetItem(change_str),
                QTableWidgetItem(pct_str),
            ]
            for item in items:
                item.setForeground(fg)

            for col, item in enumerate(items):
                self.table.setItem(row, col, item)

    def _do_export(self) -> None:
        if not self.stock_data:
            QMessageBox.warning(self, "提示", "暂无数据可导出")
            return

        import csv
        downloads = _get_downloads_folder()
        export_dir = join(downloads, "ITGeekerWidgetExport") if downloads else ""
        if export_dir:
            import os
            os.makedirs(export_dir, exist_ok=True)

        now = datetime.datetime.now()
        filename = f"行业成分股_{self.industry_name}_{now.strftime('%Y%m%d_%H%M%S')}.csv"
        default_path = join(export_dir, filename) if export_dir else filename

        path, _ = QFileDialog.getSaveFileName(
            self, "导出 CSV", default_path, "CSV Files (*.csv)"
        )
        if not path:
            return

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["代码", "名称", "现价", "涨跌额", "涨跌幅"])
                for s in self.stock_data:
                    price = f"{s['price']:.2f}" if isinstance(s["price"], (int, float)) else str(s["price"])
                    change = f"{s['change']:+.2f}" if isinstance(s["change"], (int, float)) else str(s["change"])
                    pct = f"{s['change_percent']:+.2f}%"
                    writer.writerow([s["code"], s["name"], price, change, pct])
            QMessageBox.information(self, "导出成功", f"已保存至：\n{path}")
        except Exception as e:
            logger.exception("CSV 导出失败")
            QMessageBox.critical(self, "导出失败", str(e))

    def _on_close(self) -> None:
        """关闭窗口时取消异步任务"""
        if self._worker and self._worker.isRunning():
            self._worker.quit()
            self._worker.wait(1000)
        self.accept()


# ══════════════════════════════════════════════════════════════
# 主窗口
# ══════════════════════════════════════════════════════════════
class IndustryWidget(QWidget):
    def __init__(self, settings: dict | None = None, cached_data: dict | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings or {}
        self.top_data: list[dict] = []
        self.bottom_data: list[dict] = []
        self._data_worker: DataFetchWorker | None = None

        self.always_on_top = True
        self.top_n = self.settings.get("top_n", DEFAULT_TOP_N)
        self.opacity = self.settings.get("opacity", DEFAULT_OPACITY)

        # 最后拉取时间 & 市场状态
        self.last_fetch_time: datetime.datetime | None = None
        self._market_status_text: str = ""

        # ── 恢复上次退出时缓存的数据（非交易时段启动时直接显示） ──
        # 注意：bottom 可能为空列表（全市场上涨），只要 top 有数据就恢复
        if cached_data and cached_data.get("top"):
            self.top_data = cached_data["top"]
            self.bottom_data = cached_data.get("bottom", [])  # 可能为空列表
            raw_ts = cached_data.get("last_fetch_time")
            if raw_ts:
                try:
                    self.last_fetch_time = datetime.datetime.fromisoformat(raw_ts)
                except (ValueError, TypeError):
                    pass
            logger.debug("已从缓存恢复数据（top=%d, bottom=%d）", len(self.top_data), len(self.bottom_data))

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.update_flags()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._schedule_fetch)
        refresh_ms = int(self.settings.get("refresh_interval", DEFAULT_REFRESH_INTERVAL)) * 1000
        self.timer.start(refresh_ms)

        self._update_market_status()
        self._schedule_fetch()
        self.update_size()
        self.drag_pos: QPoint | None = None
        self._row_rects: list[tuple] = []

        screen = QApplication.primaryScreen()
        if screen:
            screen_geo = screen.geometry()
            pos_x = self.settings.get("pos_x")
            pos_y = self.settings.get("pos_y")
            if pos_x is not None and pos_y is not None:
                if 0 <= pos_x < screen_geo.width() and 0 <= pos_y < screen_geo.height():
                    self.move(pos_x, pos_y)

    # ── 公共方法 ──────────────────────────────────────────────
    def save_position(self) -> None:
        if hasattr(self, "save_callback"):
            pos = self.pos()
            self.settings["pos_x"] = pos.x()
            self.settings["pos_y"] = pos.y()
            self.save_callback(self.settings)

    def update_size(self) -> None:
        height = max(WINDOW_MIN_HEIGHT, 20 + 38 + self.top_n * 30 + 16 + 8)
        self.resize(428, height)

    def update_flags(self) -> None:
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.always_on_top:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()

    # ── 异步数据获取 ──────────────────────────────────────────
    def _update_market_status(self) -> None:
        """更新市场状态文字并刷新 UI"""
        self._market_status_text = get_market_status_text()
        self.update()

    def _schedule_fetch(self) -> None:
        """定时调度：仅在交易时段拉取数据，非交易时段跳过"""
        self._update_market_status()

        if not is_trading_time():
            logger.debug("当前非交易时段（%s），跳过数据拉取", self._market_status_text)
            return

        if self._data_worker and self._data_worker.isRunning():
            logger.debug("上一个 worker 仍在运行，跳过本次调度")
            return
        self._data_worker = DataFetchWorker(self.top_n)
        self._data_worker.data_ready.connect(self._on_fetch_success)
        self._data_worker.error.connect(self._on_fetch_error)
        self._data_worker.start()
        logger.debug("已启动 DataFetchWorker（top_n=%d）", self.top_n)

    def _on_fetch_success(self, data: dict) -> None:
        """数据获取成功回调（在主线程执行）

        注意：bottom 可能为空列表（全市场上涨时无下跌板块），只要 top 有数据
        就应当刷新 UI。
        """
        new_top = data.get("top", [])
        new_bottom = data.get("bottom", [])
        if new_top:
            self.top_data = new_top
            self.bottom_data = new_bottom  # 可能为空列表
            self.last_fetch_time = datetime.datetime.now()
            self._update_market_status()
            logger.debug("UI 已刷新，top=%d, bottom=%d", len(new_top), len(new_bottom))
        else:
            logger.warning("收到空数据（top 为空），保留上一次结果")

    def _on_fetch_error(self, msg: str) -> None:
        """数据获取失败回调（在主线程执行）"""
        logger.warning("数据获取失败: %s，保留上一次结果", msg)
        # 保留旧数据，界面不变，避免用户看到空白

    # ── 保留旧同步方法（兼容外部调用）────────────────────────
    def fetch_data(self) -> None:
        """同步方法保留（供外部单测或特殊场景调用）"""
        from data_service import fetch_industry_data
        data = fetch_industry_data(self.top_n)
        if data.get("top"):
            self.top_data = data["top"]
            self.bottom_data = data.get("bottom", [])  # 可能为空列表
            self.update()

    # ── 绘图 ──────────────────────────────────────────────────
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        bg_brush = QBrush(QColor(20, 22, 30, self.opacity))
        painter.setBrush(bg_brush)
        pen = QPen(QColor(60, 65, 80, self.opacity))
        pen.setWidth(1)
        painter.setPen(pen)

        main_y_offset = 20
        main_rect_height = self.height() - main_y_offset - 8
        painter.drawRoundedRect(
            8, main_y_offset, self.width() - 16, main_rect_height, 10, 10
        )

        # 标题气泡
        bubble_x, bubble_y = 8, 2
        bubble_width, bubble_height = 90, 26

        bubble_path = QPainterPath()
        bubble_path.addRoundedRect(bubble_x, bubble_y, bubble_width, bubble_height, 13, 13)
        bubble_path.moveTo(bubble_x, bubble_y + bubble_height - 8)
        bubble_path.lineTo(bubble_x, bubble_y + bubble_height + 10)
        bubble_path.lineTo(bubble_x + 12, bubble_y + bubble_height - 4)
        bubble_path.closeSubpath()

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(43, 98, 203, self.opacity)))
        painter.drawPath(bubble_path)

        painter.setPen(QColor(240, 240, 240))
        painter.setFont(QFont("Microsoft YaHei", 10, QFont.Bold))
        painter.drawText(bubble_x + 12, bubble_y + 18, "行业板块")

        # 版本号 + 市场状态
        # 交易时段：显示最后拉取时间（有数据时）
        # 非交易时段：始终显示市场状态文字
        if is_trading_time() and self.last_fetch_time:
            status_text = f"v{APP_VERSION} | {format_last_fetch_time(self.last_fetch_time)}"
        elif self.last_fetch_time and not is_trading_time():
            # 收盘后保留最后拉取时间 + 状态文字
            status_text = f"v{APP_VERSION} | {format_last_fetch_time(self.last_fetch_time)} {self._market_status_text}"
        else:
            status_text = f"v{APP_VERSION} | {self._market_status_text}"
        painter.setFont(QFont("Arial", 8))
        status_rect = painter.boundingRect(bubble_x + bubble_width + 8, bubble_y + 4, 300, 18, 0, status_text)
        status_rect.adjust(-5, -2, 5, 2)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, 120)))
        painter.drawRoundedRect(status_rect, 4, 4)

        # 根据市场状态选择颜色
        if is_trading_time():
            status_color = QColor(80, 220, 120)  # 绿色：交易中
        elif "休市" in self._market_status_text or "未" in self._market_status_text:
            status_color = QColor(200, 160, 60)   # 黄色：休市/未开盘
        else:
            status_color = QColor(200, 200, 200)  # 灰色：已收盘
        painter.setPen(status_color)
        painter.drawText(bubble_x + bubble_width + 8, bubble_y + 17, status_text)

        # 两列背景
        inner_y = main_y_offset + 6
        inner_h = main_rect_height - 12
        col_width = (self.width() - 24) / 2

        painter.setPen(QPen(QColor(255, 255, 255, 10), 1))
        painter.setBrush(QBrush(QColor(255, 255, 255, 5)))
        painter.drawRoundedRect(12, inner_y, col_width - 4, inner_h, 6, 6)
        painter.drawRoundedRect(16 + col_width, inner_y, col_width - 4, inner_h, 6, 6)

        left_col_x = 12
        right_col_x = 16 + col_width

        # 判断是否有数据可以显示（提前判断，列头仅在有数据时绘制）
        has_data = bool(self.top_data or self.bottom_data)
        # top 有数据但 bottom 为空（全市场上涨）：右列显示"今日无下跌板块"提示
        bottom_empty_with_top = bool(self.top_data and not self.bottom_data)

        if has_data:
            self.draw_column_header(painter, "涨幅", left_col_x, main_y_offset + 3, col_width - 4, True)
            self.draw_column_header(painter, "跌幅", right_col_x, main_y_offset + 3, col_width - 4, False)

        y_offset = main_y_offset + 38
        row_height = 30
        self._row_rects.clear()

        if has_data:
            for idx, item in enumerate(self.top_data):
                ry = y_offset + idx * row_height
                self._row_rects.append((left_col_x, ry, col_width - 5, row_height, item, True))
                self.draw_industry_row(painter, item, left_col_x, ry, col_width - 5, row_height, True)

            if bottom_empty_with_top:
                # 全市场上涨：右列显示提示
                self._draw_no_decline_placeholder(
                    painter, right_col_x, y_offset, col_width - 5,
                    self.height() - y_offset - 8
                )
            else:
                for idx, item in enumerate(self.bottom_data):
                    ry = y_offset + idx * row_height
                    self._row_rects.append((right_col_x, ry, col_width - 5, row_height, item, False))
                    self.draw_industry_row(painter, item, right_col_x, ry, col_width - 5, row_height, False)
        else:
            # 无数据时显示占位提示（非交易时段启动、或首次拉取前）
            self._draw_no_data_placeholder(painter, main_y_offset + 38, self.height() - main_y_offset - 38 - 8)

    def _draw_no_data_placeholder(self, painter: QPainter, y: float, h: float) -> None:
        """无数据时在数据区域居中绘制占位提示文字"""
        center_x = self.width() / 2
        center_y = y + h / 2

        # 图标圆圈
        icon_r = 20
        painter.setPen(QPen(QColor(80, 90, 120, 180), 2))
        painter.setBrush(QBrush(QColor(40, 50, 70, 120)))
        painter.drawEllipse(
            int(center_x - icon_r), int(center_y - icon_r - 22),
            icon_r * 2, icon_r * 2
        )
        painter.setPen(QColor(120, 140, 180))
        painter.setFont(QFont("Arial", 14))
        painter.drawText(
            int(center_x - 8), int(center_y - 22 + 15), "—"
        )

        # 主提示文字
        status = self._market_status_text or "暂无数据"
        painter.setPen(QColor(160, 170, 200))
        painter.setFont(QFont("Microsoft YaHei", 11, QFont.Medium))
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(status)
        painter.drawText(int(center_x - tw / 2), int(center_y + 8), status)

        # 副提示文字
        if not is_trading_time():
            sub_text = "开市后将自动刷新数据"
            painter.setPen(QColor(100, 110, 140))
            painter.setFont(QFont("Microsoft YaHei", 9))
            fm2 = painter.fontMetrics()
            tw2 = fm2.horizontalAdvance(sub_text)
            painter.drawText(int(center_x - tw2 / 2), int(center_y + 28), sub_text)

    def _draw_no_decline_placeholder(self, painter: QPainter, x: float, y: float, w: float, h: float) -> None:
        """右列占位提示：全市场上涨时，bottom 为空，显示\"今日无下跌板块\"。"""
        center_x = x + w / 2
        center_y = y + h / 2

        # 上涨图标（向上箭头圆圈，绿色调）
        icon_r = 16
        painter.setPen(QPen(QColor(80, 180, 120, 180), 2))
        painter.setBrush(QBrush(QColor(40, 80, 60, 120)))
        painter.drawEllipse(
            int(center_x - icon_r), int(center_y - icon_r - 14),
            icon_r * 2, icon_r * 2
        )
        painter.setPen(QColor(120, 220, 160))
        painter.setFont(QFont("Arial", 13, QFont.Bold))
        painter.drawText(
            int(center_x - 6), int(center_y - 14 + 12), "↑"
        )

        # 主提示文字
        main_text = "今日无下跌板块"
        painter.setPen(QColor(140, 200, 160))
        painter.setFont(QFont("Microsoft YaHei", 10, QFont.Medium))
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(main_text)
        painter.drawText(int(center_x - tw / 2), int(center_y + 14), main_text)

        # 副提示文字
        sub_text = "全市场上涨"
        painter.setPen(QColor(100, 130, 110))
        painter.setFont(QFont("Microsoft YaHei", 9))
        fm2 = painter.fontMetrics()
        tw2 = fm2.horizontalAdvance(sub_text)
        painter.drawText(int(center_x - tw2 / 2), int(center_y + 32), sub_text)

    def draw_column_header(self, painter: QPainter, title_text: str, x: float, y: float, w: float, is_top: bool) -> None:
        color = QColor(65, 120, 255) if is_top else QColor(230, 130, 40)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)

        header_h = 22
        rect_x = x + 24
        rect_w = w - 48
        painter.drawRoundedRect(rect_x, y, rect_w, header_h, 5, 5)

        painter.setBrush(QBrush(QColor(40, 45, 55)))
        painter.drawRoundedRect(rect_x + 4, y + 3, 34, header_h - 6, 3, 3)

        painter.setPen(color)
        painter.setFont(QFont("Microsoft YaHei", 9, QFont.Bold))
        painter.drawText(rect_x + 6, y + 15, title_text)

        painter.setPen(QColor(255, 255, 255))
        painter.drawText(rect_x + 40, y + 15, f"Top{self.top_n}")

        painter.setBrush(QBrush(color))
        painter.drawPolygon([
            QPoint(rect_x - 3, y + header_h - 5),
            QPoint(rect_x + 5, y + header_h - 5),
            QPoint(rect_x + 5, y + header_h),
        ])
        painter.drawPolygon([
            QPoint(rect_x + rect_w + 3, y + header_h - 5),
            QPoint(rect_x + rect_w - 5, y + header_h - 5),
            QPoint(rect_x + rect_w - 5, y + header_h),
        ])

    def draw_industry_row(self, painter: QPainter, item: dict, x: float, y: float, w: float, h: float, is_top: bool) -> None:
        name = item.get("name", "")
        percent = float(item.get("change_percent", 0.0))

        if percent > 0:
            color = QColor(255, 85, 85)
        elif percent < 0:
            color = QColor(50, 220, 100)
        else:
            color = QColor(150, 150, 150)

        arrow = "↑" if percent > 0 else "↓" if percent < 0 else "-"

        painter.setPen(QColor(220, 225, 230))
        painter.setFont(QFont("Microsoft YaHei", 10, QFont.Medium))

        display_name = name[:5] + ".." if len(name) > 6 else name
        painter.drawText(int(x + 8), int(y + 19), display_name)

        painter.setPen(color)
        painter.setFont(QFont("Microsoft YaHei", 10, QFont.Bold))
        painter.drawText(int(x + w - 65), int(y + 20), arrow)

        painter.setFont(QFont("Arial", 10, QFont.Bold))
        sign = "+" if percent > 0 else ""
        text = f"{sign}{percent:.2f}%"
        fm = painter.fontMetrics()
        t_w = fm.horizontalAdvance(text)
        painter.drawText(int(x + w - 8 - t_w), int(y + 20), text)

    # ── 鼠标交互 ──────────────────────────────────────────────
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            gp = event.globalPosition().toPoint()
            lp = self.mapFromGlobal(gp)
            for rx, ry, rw, rh, item, _ in self._row_rects:
                if rx <= lp.x() <= rx + rw and ry <= lp.y() <= ry + rh:
                    code = item.get("code", "")
                    name = item.get("name", "")
                    if code:
                        dlg = StockListDialog(name, code, self)
                        dlg.exec()
                    event.accept()
                    return
            self.drag_pos = gp - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self.drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self.drag_pos = None
        self.save_position()

    # ── 右键菜单 ──────────────────────────────────────────────
    def _apply_settings(self, new_n: int, new_op: int, new_autostart: bool) -> None:
        """统一应用设置变更，消除 contextMenuEvent 与 contextMenuEvent_settings 的重复"""
        needs_size_update = False

        if new_n != self.top_n:
            self.top_n = new_n
            self.settings["top_n"] = self.top_n
            needs_size_update = True

        if new_op != self.opacity:
            self.opacity = new_op
            self.settings["opacity"] = self.opacity

        autostart_set(new_autostart)
        self.settings["autostart"] = new_autostart

        if hasattr(self, "save_callback"):
            self.save_callback(self.settings)

        if needs_size_update:
            self.update_size()
            self._schedule_fetch()
        else:
            self.update()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        top_action = menu.addAction("取消置顶" if self.always_on_top else "置顶")
        hide_action = menu.addAction("最小化到托盘")
        btn_settings = menu.addAction("设置...")
        btn_about = menu.addAction("关于")
        close_action = menu.addAction("退出")

        action = menu.exec(self.mapToGlobal(event.pos()))
        if action == top_action:
            self.always_on_top = not self.always_on_top
            self.update_flags()
        elif action == hide_action:
            self.hide()
        elif action == btn_about:
            self.show_about()
        elif action == btn_settings:
            self._open_settings()
        elif action == close_action:
            sys.exit(0)

    def contextMenuEvent_settings(self) -> None:
        """供系统托盘菜单直接调起设置对话框"""
        self._open_settings()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.top_n, self.opacity, autostart_is_enabled(), self)
        if dlg.exec():
            new_n, new_op, new_autostart = dlg.get_settings()
            self._apply_settings(new_n, new_op, new_autostart)

    # ── 关于对话框 ────────────────────────────────────────────
    def show_about(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("关于")
        dlg.setFixedSize(320, 180)
        dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowStaysOnTopHint)

        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        title_label = QLabel("ITGeeker Industry Widget")
        title_label.setAlignment(Qt.AlignCenter)
        font = title_label.font()
        font.setPointSize(13)
        font.setBold(True)
        title_label.setFont(font)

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
