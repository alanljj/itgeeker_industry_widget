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
from ctypes import wintypes
import datetime
try:
    import winreg
except ImportError:
    winreg = None  # type: ignore[assignment]
from PySide6.QtCore import Qt, QTimer, QPoint, QRect, QRectF
from PySide6.QtGui import QPainter, QColor, QFont, QFontMetrics, QPen, QBrush, QPainterPath, QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QWidget, QMenu, QInputDialog, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QSpinBox, QSlider, QCheckBox, QComboBox, QPushButton, QApplication,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox,
)

from constants import (
    APP_VERSION,
    DEFAULT_TOP_N,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_OPACITY,
    DEFAULT_WINDOW_WIDTH,
    WINDOW_MIN_WIDTH,
    WINDOW_MIN_HEIGHT,
    DISPLAY_RESTORE_DEBOUNCE_MS,
    DEFAULT_FONT_SIZE,
    FONT_SIZE_MIN,
    FONT_SIZE_MAX,
    DEFAULT_FONT_WEIGHT,
    FONT_WEIGHT_OPTIONS,
)
from async_workers import DataFetchWorker, StockFetchWorker
from display_manager import (
    apply_native_window_bounds,
    compute_relative_position,
    compute_restored_rect,
    enumerate_monitors,
    find_target_monitor,
    get_monitor_for_window,
    get_window_physical_rect,
    register_display_power_notification,
    should_restore_for_win32_message,
    unregister_power_notification,
)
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
    if winreg is None:
        return False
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
    if winreg is None:
        return False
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


# ── 字体工具 ─────────────────────────────────────────────────
_FONT_WEIGHT_MAP: dict[str, QFont.Weight] = {
    "light": QFont.Weight.Light,
    "normal": QFont.Weight.Normal,
    "medium": QFont.Weight.Medium,
    "demibold": QFont.Weight.DemiBold,
    "bold": QFont.Weight.Bold,
    "extrabold": QFont.Weight.ExtraBold,
}


def resolve_font_weight(weight_key: str | int | None) -> QFont.Weight:
    """将配置中的字体粗细标识转换为 QFont.Weight。"""
    if isinstance(weight_key, str):
        return _FONT_WEIGHT_MAP.get(weight_key.lower(), _FONT_WEIGHT_MAP[DEFAULT_FONT_WEIGHT])
    if isinstance(weight_key, int):
        for w in _FONT_WEIGHT_MAP.values():
            if int(w) == weight_key:
                return w
    return _FONT_WEIGHT_MAP[DEFAULT_FONT_WEIGHT]


def clamp_font_size(size: int | float | None) -> int:
    """限制字体大小在允许范围内。"""
    try:
        val = int(size)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        val = DEFAULT_FONT_SIZE
    return max(FONT_SIZE_MIN, min(FONT_SIZE_MAX, val))


def build_ui_font(
    font_size: int | float | None,
    font_weight: str | int | None = DEFAULT_FONT_WEIGHT,
    scale_factor: float = 1.0,
) -> QFont:
    """构造统一的应用 UI 字体（用于菜单、设置弹窗、成分股弹窗、关于弹窗等）。"""
    base_pt = clamp_font_size(font_size)
    pt = max(FONT_SIZE_MIN, min(FONT_SIZE_MAX + 6, int(round(base_pt * scale_factor))))
    return QFont("Microsoft YaHei", pt, resolve_font_weight(font_weight))


def apply_menu_font(
    menu: QMenu,
    font_size: int | float | None,
    font_weight: str | int | None = DEFAULT_FONT_WEIGHT,
) -> None:
    """统一设置菜单及全部菜单项的字体大小和粗细。"""
    ui_font = build_ui_font(font_size, font_weight)
    menu.setFont(ui_font)
    for act in menu.actions():
        if not act.isSeparator():
            act.setFont(ui_font)


def _compute_scaled_dialog_size(
    base_w: int,
    base_h: int,
    font_size: int,
    parent: QWidget | None = None,
    min_w: int = 300,
    min_h: int = 200,
) -> tuple[int, int]:
    """按字体比例计算弹窗尺寸，并限制在当前屏幕可用区域 90% 内。"""
    scale = font_size / float(DEFAULT_FONT_SIZE)
    w = int(round(base_w * scale))
    h = int(round(base_h * scale))
    screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
    if screen:
        avail = screen.availableGeometry()
        w = min(w, max(min_w, int(avail.width() * 0.9)))
        h = min(h, max(min_h, int(avail.height() * 0.9)))
    return max(min_w, w), max(min_h, h)


class _TopmostDialog(QDialog):
    """在父窗口置顶时同步置顶并激活到前台，避免 Windows 下对话框被置顶主窗口遮挡。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        if parent is None or bool(parent.windowFlags() & Qt.WindowStaysOnTopHint):
            self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self.raise_()
            self.activateWindow()


# ══════════════════════════════════════════════════════════════
# 设置对话框
# ══════════════════════════════════════════════════════════════
class SettingsDialog(_TopmostDialog):
    def __init__(
        self,
        current_top_n: int,
        current_opacity: int,
        current_autostart: bool = False,
        current_font_size: int = DEFAULT_FONT_SIZE,
        current_font_weight: str = DEFAULT_FONT_WEIGHT,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("设置")

        self._top_n = current_top_n
        self._opacity = current_opacity
        self._font_size = clamp_font_size(current_font_size)
        self._font_weight = (
            current_font_weight.lower()
            if isinstance(current_font_weight, str) and current_font_weight.lower() in _FONT_WEIGHT_MAP
            else DEFAULT_FONT_WEIGHT
        )

        ui_font = build_ui_font(self._font_size, self._font_weight)
        self.setFont(ui_font)
        scale = self._font_size / float(DEFAULT_FONT_SIZE)

        layout = QVBoxLayout()
        layout.setSpacing(max(10, int(round(10 * scale))))
        margin = max(16, int(round(16 * scale)))
        layout.setContentsMargins(margin, margin, margin, margin)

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
        self.lbl_op_val = QLabel(str(self._opacity))
        fm_ui = QFontMetrics(ui_font)
        self.lbl_op_val.setMinimumWidth(max(28, fm_ui.horizontalAdvance("255") + 6))
        self.lbl_op_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.slider_op.valueChanged.connect(lambda v: self.lbl_op_val.setText(str(v)))
        h2.addWidget(self.slider_op)
        h2.addWidget(self.lbl_op_val)
        layout.addLayout(h2)

        # 字体大小
        h_font_size = QHBoxLayout()
        h_font_size.addWidget(QLabel(f"字体大小({FONT_SIZE_MIN}-{FONT_SIZE_MAX}):"))
        self.spin_font_size = QSpinBox()
        self.spin_font_size.setRange(FONT_SIZE_MIN, FONT_SIZE_MAX)
        self.spin_font_size.setValue(self._font_size)
        self.spin_font_size.setSuffix(" pt")
        h_font_size.addWidget(self.spin_font_size)
        layout.addLayout(h_font_size)

        # 字体粗细
        h_font_weight = QHBoxLayout()
        h_font_weight.addWidget(QLabel("字体粗细:"))
        self.combo_font_weight = QComboBox()
        self.combo_font_weight.view().setFont(ui_font)
        selected_idx = 0
        for idx, (key, label) in enumerate(FONT_WEIGHT_OPTIONS):
            self.combo_font_weight.addItem(label, key)
            if key == self._font_weight:
                selected_idx = idx
        self.combo_font_weight.setCurrentIndex(selected_idx)
        h_font_weight.addWidget(self.combo_font_weight)
        layout.addLayout(h_font_weight)

        # 开机自动启动
        self.chk_autostart = QCheckBox("随 Windows 开机自动启动")
        self.chk_autostart.setChecked(current_autostart)
        layout.addWidget(self.chk_autostart)

        # 按钮
        h3 = QHBoxLayout()
        btn_min_w = max(72, int(round(72 * scale)))
        btn_ok = QPushButton("确认")
        btn_ok.setMinimumWidth(btn_min_w)
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("取消")
        btn_cancel.setMinimumWidth(btn_min_w)
        btn_cancel.clicked.connect(self.reject)
        h3.addStretch()
        h3.addWidget(btn_ok)
        h3.addWidget(btn_cancel)
        layout.addLayout(h3)

        self.setLayout(layout)
        dlg_w, dlg_h = _compute_scaled_dialog_size(320, 260, self._font_size, parent, min_w=300, min_h=240)
        hint = self.sizeHint()
        self.resize(max(dlg_w, hint.width()), max(dlg_h, hint.height()))

    def get_settings(self) -> tuple[int, int, bool, int, str]:
        weight_key = self.combo_font_weight.currentData() or DEFAULT_FONT_WEIGHT
        return (
            self.spin_n.value(),
            self.slider_op.value(),
            self.chk_autostart.isChecked(),
            self.spin_font_size.value(),
            weight_key,
        )


# ══════════════════════════════════════════════════════════════
# 成分股查询对话框
# ══════════════════════════════════════════════════════════════
class StockListDialog(_TopmostDialog):
    """显示行业成分股列表的对话框，异步加载，支持导出 CSV。"""

    def __init__(
        self,
        industry_name: str,
        industry_code: str,
        parent: QWidget | None = None,
        font_size: int | None = None,
        font_weight: str | None = None,
    ):
        super().__init__(parent)
        self.industry_name = industry_name
        self.industry_code = industry_code
        self.stock_data: list[dict] = []
        self._worker: StockFetchWorker | None = None

        raw_font_size = font_size if font_size is not None else getattr(parent, "font_size", DEFAULT_FONT_SIZE)
        raw_font_weight = font_weight if font_weight is not None else getattr(parent, "font_weight", DEFAULT_FONT_WEIGHT)
        self.font_size = clamp_font_size(raw_font_size)
        self.font_weight = (
            raw_font_weight.lower()
            if isinstance(raw_font_weight, str) and raw_font_weight.lower() in _FONT_WEIGHT_MAP
            else DEFAULT_FONT_WEIGHT
        )
        qt_weight = resolve_font_weight(self.font_weight)
        css_weight = int(qt_weight)
        scale = self.font_size / float(DEFAULT_FONT_SIZE)

        self.setWindowTitle(f"成分股 - {industry_name}")
        dlg_w, dlg_h = _compute_scaled_dialog_size(580, 480, self.font_size, parent, min_w=420, min_h=340)
        self.resize(dlg_w, dlg_h)

        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # 标题行
        header_layout = QHBoxLayout()
        title_pt = max(self.font_size + 1, int(round(self.font_size * 1.1)))
        self.title_label = QLabel(f"<b>{industry_name}</b>  加载中...")
        self.title_label.setFont(QFont("Microsoft YaHei", title_pt))
        self.title_label.setStyleSheet(f"font-size:{title_pt}pt; color:#ddd;")
        header_layout.addWidget(self.title_label)
        header_layout.addStretch()

        btn_pt = max(9, int(round(self.font_size * 0.95)))
        btn_font = QFont("Microsoft YaHei", btn_pt)

        self.btn_export = QPushButton("导出 CSV")
        self.btn_export.setFont(btn_font)
        self.btn_export.setMinimumWidth(max(90, int(round(90 * scale))))
        self.btn_export.clicked.connect(self._do_export)
        self.btn_export.setEnabled(False)
        header_layout.addWidget(self.btn_export)

        layout.addLayout(header_layout)

        # 表格
        table_font = QFont("Microsoft YaHei", self.font_size, qt_weight)
        header_font = QFont("Microsoft YaHei", self.font_size, QFont.Weight.Bold)
        self.table = QTableWidget()
        self.table.setFont(table_font)
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["代码", "名称", "现价", "涨跌额", "涨跌幅"])
        self.table.horizontalHeader().setFont(header_font)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        pad_v = max(4, int(round(4 * scale)))
        pad_h = max(6, int(round(6 * scale)))
        self.table.setStyleSheet(f"""
            QTableWidget {{ background:#1e2030; color:#e0e0e0; font-size:{self.font_size}pt; font-weight:{css_weight}; }}
            QTableWidget::item {{ padding:{pad_v}px {pad_h}px; }}
            QTableWidget::item:alternate {{ background:#252840; }}
            QHeaderView::section {{ background:#2a2d45; color:#aabbcc; padding:{pad_v}px {pad_h}px; font-size:{self.font_size}pt; font-weight:bold; border:none; }}
            QTableWidget::item:selected {{ background:#2a4a8a; color:#fff; }}
        """)
        layout.addWidget(self.table)

        # 按钮行
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_close = QPushButton("关闭")
        btn_close.setFont(btn_font)
        btn_close.setMinimumWidth(max(80, int(round(80 * scale))))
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
        self.top_n = max(1, min(50, int(self.settings.get("top_n", DEFAULT_TOP_N))))
        self.opacity = max(50, min(255, int(self.settings.get("opacity", DEFAULT_OPACITY))))
        self.font_size = clamp_font_size(self.settings.get("font_size", DEFAULT_FONT_SIZE))
        raw_weight = self.settings.get("font_weight", DEFAULT_FONT_WEIGHT)
        self.font_weight = (
            raw_weight.lower()
            if isinstance(raw_weight, str) and raw_weight.lower() in _FONT_WEIGHT_MAP
            else DEFAULT_FONT_WEIGHT
        )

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
        self.setMouseTracking(True)

        self.drag_pos: QPoint | None = None
        self._resize_edges: str = ""
        self._resize_start_global: QPoint | None = None
        self._resize_start_geo: QRect | None = None
        self._row_rects: list[tuple] = []

        self._restoring_position = False
        self._pending_target_restore = False
        self._power_notify_handle = 0
        self._power_notify_hwnd = 0
        self._geometry_initialized = False

        self._restore_timer = QTimer(self)
        self._restore_timer.setSingleShot(True)
        self._restore_timer.timeout.connect(self.restore_position)

        self._connect_screen_signals()
        self.update_flags()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._schedule_fetch)
        refresh_ms = int(self.settings.get("refresh_interval", DEFAULT_REFRESH_INTERVAL)) * 1000
        self.timer.start(refresh_ms)

        self._update_market_status()
        self._schedule_fetch()

        self._update_min_size()
        saved_w = self.settings.get("window_width")
        saved_h = self.settings.get("window_height")
        if (
            isinstance(saved_w, (int, float))
            and isinstance(saved_h, (int, float))
            and saved_w > 0
            and saved_h > 0
        ):
            self.resize(max(self.minimumWidth(), int(saved_w)), max(self.minimumHeight(), int(saved_h)))
        else:
            self.update_size()

        self.restore_position()
        self._geometry_initialized = True
        if self._pending_target_restore:
            self._schedule_position_restore()

    # ── 布局度量与公共方法 ────────────────────────────────────
    def _compute_layout_metrics(self) -> dict:
        """统一计算各区域几何参数，保证绘制、缩放与命中检测一致。"""
        bubble_font_pt = max(9, min(14, self.font_size))
        bubble_font = QFont("Microsoft YaHei", bubble_font_pt, QFont.Weight.Bold)
        fm_bubble = QFontMetrics(bubble_font)
        bubble_x = 8
        bubble_y = 2
        bubble_w = max(84, fm_bubble.horizontalAdvance("行业板块") + 24)
        bubble_h = max(24, fm_bubble.height() + 6)
        main_y_offset = bubble_y + bubble_h - 8

        header_font_pt = max(8, min(14, int(round(self.font_size * 0.9))))
        header_font = QFont("Microsoft YaHei", header_font_pt, QFont.Weight.Bold)
        fm_header = QFontMetrics(header_font)
        header_h = max(20, fm_header.height() + 4)
        header_y = main_y_offset + 12
        rows_top = header_y + header_h + 8

        bottom_margin = 8
        inner_bottom_pad = 12
        overhead = rows_top + bottom_margin + inner_bottom_pad

        return {
            "bubble_font": bubble_font,
            "bubble_x": bubble_x,
            "bubble_y": bubble_y,
            "bubble_w": bubble_w,
            "bubble_h": bubble_h,
            "main_y_offset": main_y_offset,
            "header_font_pt": header_font_pt,
            "header_y": header_y,
            "header_h": header_h,
            "rows_top": rows_top,
            "bottom_margin": bottom_margin,
            "inner_bottom_pad": inner_bottom_pad,
            "overhead": overhead,
        }

    def _update_min_size(self) -> None:
        m = self._compute_layout_metrics()
        min_row_h = 16 if self.top_n <= 20 else 12
        min_w = WINDOW_MIN_WIDTH
        min_h = max(WINDOW_MIN_HEIGHT, m["overhead"] + self.top_n * min_row_h)

        screen = self.screen() or QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            min_w = min(min_w, max(220, int(avail.width() * 0.85)))
            min_h = min(min_h, max(WINDOW_MIN_HEIGHT, int(avail.height() * 0.85)))

        self.setMinimumSize(min_w, min_h)

    def _clamp_to_screen_bounds(self, width: int, height: int) -> tuple[int, int]:
        min_w = self.minimumWidth()
        min_h = self.minimumHeight()
        max_w = 4096
        max_h = 4096
        screen = self.screen() or QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            max_w = max(min_w, int(avail.width() * 0.95))
            max_h = max(min_h, int(avail.height() * 0.95))
        return max(min_w, min(max_w, width)), max(min_h, min(max_h, height))

    def _connect_screen_signals(self) -> None:
        app = QGuiApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_screen_topology_changed)
            app.screenRemoved.connect(self._on_screen_topology_changed)
            app.primaryScreenChanged.connect(self._on_screen_topology_changed)

    def _disconnect_screen_signals(self) -> None:
        app = QGuiApplication.instance()
        if app is not None:
            for sig in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
                try:
                    sig.disconnect(self._on_screen_topology_changed)
                except (RuntimeError, TypeError):
                    pass

    def _on_screen_topology_changed(self, *_args) -> None:
        if not self._restoring_position:
            self._schedule_position_restore()

    def _schedule_position_restore(self, delay_ms: int = DISPLAY_RESTORE_DEBOUNCE_MS) -> None:
        if self._restoring_position or self.drag_pos is not None or self._resize_edges:
            return
        self._restore_timer.start(max(1, int(delay_ms)))

    def _ensure_power_notification(self) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
        except Exception:
            return
        if hwnd and hwnd != self._power_notify_hwnd:
            if self._power_notify_handle:
                unregister_power_notification(self._power_notify_handle)
                self._power_notify_handle = 0
            self._power_notify_handle = register_display_power_notification(hwnd)
            self._power_notify_hwnd = hwnd

    def nativeEvent(self, eventType, message):
        if (
            sys.platform == "win32"
            and eventType == b"windows_generic_MSG"
            and message
            and not self._restoring_position
            and self.drag_pos is None
            and not self._resize_edges
        ):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if should_restore_for_win32_message(msg.message, int(msg.wParam), int(msg.lParam)):
                    self._schedule_position_restore()
            except Exception as e:
                logger.debug("处理 Win32 消息异常: %s", e)
        return super().nativeEvent(eventType, message)

    def _get_desired_logical_size(self) -> tuple[int, int]:
        saved_w = self.settings.get("window_width")
        saved_h = self.settings.get("window_height")
        if (
            isinstance(saved_w, (int, float))
            and isinstance(saved_h, (int, float))
            and saved_w > 0
            and saved_h > 0
        ):
            w = max(self.minimumWidth(), int(saved_w))
            h = max(self.minimumHeight(), int(saved_h))
            return w, h
        return max(self.minimumWidth(), self.width()), max(self.minimumHeight(), self.height())

    def restore_position(self) -> bool:
        """
        根据硬件唯一标识定位目标显示器，结合相对比例坐标与目标显示器 WorkArea
        计算绝对坐标，并通过 Win32 SetWindowPos（Windows 下）直接落位。
        """
        monitors = enumerate_monitors()
        if not monitors:
            return False

        logical_w, logical_h = self._get_desired_logical_size()
        monitor_id = self.settings.get("monitor_id")
        device_id = self.settings.get("monitor_device_id")
        friendly_name = self.settings.get("monitor_name")
        is_primary = self.settings.get("monitor_is_primary")

        rel_x = self.settings.get("rel_x")
        rel_y = self.settings.get("rel_y")
        has_rel = isinstance(rel_x, (int, float)) and isinstance(rel_y, (int, float))

        target_mon = None
        if has_rel:
            target_mon, matched = find_target_monitor(
                monitors,
                monitor_id=monitor_id,
                device_id=device_id,
                friendly_name=friendly_name,
                is_primary=is_primary if isinstance(is_primary, bool) else None,
            )
            if target_mon is None:
                # 目标物理显示器暂未唤醒或未连接：保留原硬件标识不覆盖，临时在主屏可见区落位等待重连
                self._pending_target_restore = True
                target_mon = next((m for m in monitors if m.is_primary), monitors[0])
            else:
                self._pending_target_restore = False
                if monitor_id != target_mon.monitor_id:
                    self.settings["monitor_id"] = target_mon.monitor_id
        else:
            pos_x = self.settings.get("pos_x")
            pos_y = self.settings.get("pos_y")
            if isinstance(pos_x, (int, float)) and isinstance(pos_y, (int, float)):
                target_mon = get_monitor_for_window(
                    0,
                    monitors=monitors,
                    fallback_rect=(int(pos_x), int(pos_y), logical_w, logical_h),
                )
                if target_mon is not None:
                    rel_x, rel_y = compute_relative_position(int(pos_x), int(pos_y), target_mon)
                    self._pending_target_restore = False
            if target_mon is None or not isinstance(rel_x, (int, float)) or not isinstance(rel_y, (int, float)):
                target_mon = next((m for m in monitors if m.is_primary), monitors[0])
                wx, wy, _, _ = target_mon.work_area
                rel_x, rel_y = compute_relative_position(wx + 100, wy + 100, target_mon)
                self._pending_target_restore = False

        target_x, target_y, target_w, target_h = compute_restored_rect(
            float(rel_x),
            float(rel_y),
            logical_w,
            logical_h,
            target_mon,
        )

        self._restoring_position = True
        try:
            if sys.platform == "win32":
                hwnd = int(self.winId())
                if not apply_native_window_bounds(hwnd, target_x, target_y, target_w, target_h):
                    self.setGeometry(target_x, target_y, logical_w, logical_h)
            else:
                self.setGeometry(target_x, target_y, target_w, target_h)
        finally:
            self._restoring_position = False

        logger.debug(
            "窗口位置已恢复: monitor=%s (%s), rel=(%.4f, %.4f), rect=(%d, %d, %d, %d), pending=%s",
            target_mon.monitor_id,
            target_mon.device_name,
            float(rel_x),
            float(rel_y),
            target_x,
            target_y,
            target_w,
            target_h,
            self._pending_target_restore,
        )
        return not self._pending_target_restore

    def save_geometry(self, *, user_initiated: bool = False) -> None:
        # 若因目标显示器休眠/断开而处于临时回退状态，非用户主动拖拽时不覆盖已保存的目标显示器坐标
        if self._pending_target_restore and not user_initiated:
            self.settings["window_width"] = self.width()
            self.settings["window_height"] = self.height()
            if hasattr(self, "save_callback"):
                self.save_callback(self.settings)
            return

        if user_initiated:
            self._pending_target_restore = False

        hwnd = 0
        phys_rect = None
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                phys_rect = get_window_physical_rect(hwnd)
            except Exception:
                phys_rect = None

        if phys_rect is None:
            phys_rect = (self.x(), self.y(), max(1, self.width()), max(1, self.height()))

        win_x, win_y, win_w, win_h = phys_rect
        monitor = get_monitor_for_window(hwnd, fallback_rect=(win_x, win_y, win_w, win_h))
        if monitor is not None:
            rel_x, rel_y = compute_relative_position(win_x, win_y, monitor)
            self.settings["monitor_id"] = monitor.monitor_id
            self.settings["monitor_device_id"] = monitor.device_id
            self.settings["monitor_name"] = monitor.friendly_name
            self.settings["monitor_is_primary"] = monitor.is_primary
            self.settings["rel_x"] = rel_x
            self.settings["rel_y"] = rel_y

        self.settings["pos_x"] = win_x
        self.settings["pos_y"] = win_y
        self.settings["window_width"] = self.width()
        self.settings["window_height"] = self.height()
        if hasattr(self, "save_callback"):
            self.save_callback(self.settings)

    def save_position(self) -> None:
        self.save_geometry(user_initiated=True)

    def update_size(self) -> None:
        self._update_min_size()
        m = self._compute_layout_metrics()
        scale = self.font_size / float(DEFAULT_FONT_SIZE)
        ideal_row_h = max(22, int(round(self.font_size * 2.4)) + 6)
        ideal_w = int(round(DEFAULT_WINDOW_WIDTH * scale))
        ideal_h = m["overhead"] + self.top_n * ideal_row_h
        w, h = self._clamp_to_screen_bounds(ideal_w, ideal_h)
        self.resize(w, h)

    def update_flags(self) -> None:
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.always_on_top:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()
        self._ensure_power_notification()
        if self._geometry_initialized:
            self.restore_position()

    def closeEvent(self, event) -> None:
        self._restore_timer.stop()
        self._disconnect_screen_signals()
        if self._power_notify_handle:
            unregister_power_notification(self._power_notify_handle)
            self._power_notify_handle = 0
            self._power_notify_hwnd = 0
        super().closeEvent(event)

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
    def _compute_effective_row_font_size(
        self, row_height: float, col_width: float, qt_weight: QFont.Weight
    ) -> int:
        """根据行高与列宽自适应计算不溢出的最大行字体大小（不超过用户设定）。"""
        pt = self.font_size
        while pt > 6:
            fm_name = QFontMetrics(QFont("Microsoft YaHei", pt, qt_weight))
            fm_pct = QFontMetrics(QFont("Arial", pt, qt_weight))
            fits_v = fm_name.height() <= max(10.0, row_height - 1.0)
            min_needed_w = (
                fm_pct.horizontalAdvance("+99.99%")
                + fm_name.horizontalAdvance("↑")
                + fm_name.horizontalAdvance("中..")
                + 20
            )
            fits_h = min_needed_w <= col_width
            if fits_v and fits_h:
                break
            pt -= 1
        return pt

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        m = self._compute_layout_metrics()
        main_y_offset = m["main_y_offset"]
        main_rect_height = max(40, self.height() - main_y_offset - m["bottom_margin"])

        bg_brush = QBrush(QColor(20, 22, 30, self.opacity))
        painter.setBrush(bg_brush)
        pen = QPen(QColor(60, 65, 80, self.opacity))
        pen.setWidth(1)
        painter.setPen(pen)
        painter.drawRoundedRect(
            8, main_y_offset, self.width() - 16, main_rect_height, 10, 10
        )

        # 标题气泡
        bubble_x = m["bubble_x"]
        bubble_y = m["bubble_y"]
        bubble_width = m["bubble_w"]
        bubble_height = m["bubble_h"]

        bubble_path = QPainterPath()
        bubble_path.addRoundedRect(bubble_x, bubble_y, bubble_width, bubble_height, bubble_height / 2, bubble_height / 2)
        bubble_path.moveTo(bubble_x, bubble_y + bubble_height - 8)
        bubble_path.lineTo(bubble_x, bubble_y + bubble_height + 10)
        bubble_path.lineTo(bubble_x + 12, bubble_y + bubble_height - 4)
        bubble_path.closeSubpath()

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(43, 98, 203, self.opacity)))
        painter.drawPath(bubble_path)

        painter.setPen(QColor(240, 240, 240))
        painter.setFont(m["bubble_font"])
        painter.drawText(
            QRectF(bubble_x, bubble_y, bubble_width, bubble_height),
            Qt.AlignCenter,
            "行业板块",
        )

        # 版本号 + 市场状态（空间不足时自动省略）
        if is_trading_time() and self.last_fetch_time:
            status_text = f"v{APP_VERSION} | {format_last_fetch_time(self.last_fetch_time)}"
        elif self.last_fetch_time and not is_trading_time():
            status_text = f"v{APP_VERSION} | {format_last_fetch_time(self.last_fetch_time)} {self._market_status_text}"
        else:
            status_text = f"v{APP_VERSION} | {self._market_status_text}"

        status_font_pt = max(7, min(10, int(round(self.font_size * 0.8))))
        status_font = QFont("Arial", status_font_pt)
        painter.setFont(status_font)
        fm_status = painter.fontMetrics()
        status_x = bubble_x + bubble_width + 8
        avail_status_w = self.width() - status_x - 14
        if avail_status_w > 24:
            elided_status = fm_status.elidedText(status_text, Qt.ElideRight, int(avail_status_w))
            status_h = fm_status.height() + 4
            status_y = max(2.0, bubble_y + (bubble_height - status_h) / 2.0)
            status_w = fm_status.horizontalAdvance(elided_status)
            status_rect = QRectF(status_x - 5, status_y, status_w + 10, status_h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(0, 0, 0, 120)))
            painter.drawRoundedRect(status_rect, 4, 4)

            if is_trading_time():
                status_color = QColor(80, 220, 120)  # 绿色：交易中
            elif "休市" in self._market_status_text or "未" in self._market_status_text:
                status_color = QColor(200, 160, 60)   # 黄色：休市/未开盘
            else:
                status_color = QColor(200, 200, 200)  # 灰色：已收盘
            painter.setPen(status_color)
            painter.drawText(QRectF(status_x, status_y, status_w + 2, status_h), Qt.AlignVCenter | Qt.AlignLeft, elided_status)

        # 两列背景
        inner_y = main_y_offset + 6
        inner_h = max(20, main_rect_height - 12)
        main_w = self.width() - 16
        col_pad = 4
        col_gap = 8
        col_w = max(40.0, (main_w - col_pad * 2 - col_gap) / 2.0)
        left_col_x = 8.0 + col_pad
        right_col_x = left_col_x + col_w + col_gap

        painter.setPen(QPen(QColor(255, 255, 255, 10), 1))
        painter.setBrush(QBrush(QColor(255, 255, 255, 5)))
        painter.drawRoundedRect(QRectF(left_col_x, inner_y, col_w, inner_h), 6, 6)
        painter.drawRoundedRect(QRectF(right_col_x, inner_y, col_w, inner_h), 6, 6)

        # 判断是否有数据可以显示（提前判断，列头仅在有数据时绘制）
        has_data = bool(self.top_data or self.bottom_data)
        bottom_empty_with_top = bool(self.top_data and not self.bottom_data)

        if has_data:
            self.draw_column_header(painter, "涨幅", left_col_x, m["header_y"], col_w, True)
            self.draw_column_header(painter, "跌幅", right_col_x, m["header_y"], col_w, False)

        y_offset = float(m["rows_top"])
        rows_bottom = inner_y + inner_h - 4.0
        avail_rows_h = max(10.0, rows_bottom - y_offset)
        row_count = max(1, self.top_n)
        row_height = avail_rows_h / row_count
        self._row_rects.clear()

        if has_data:
            qt_weight = resolve_font_weight(self.font_weight)
            eff_pt = self._compute_effective_row_font_size(row_height, col_w, qt_weight)

            for idx, item in enumerate(self.top_data[:self.top_n]):
                ry = y_offset + idx * row_height
                self._row_rects.append((left_col_x, ry, col_w, row_height, item, True))
                self.draw_industry_row(
                    painter, item, left_col_x, ry, col_w, row_height, True, eff_pt, qt_weight
                )

            if bottom_empty_with_top:
                self._draw_no_decline_placeholder(
                    painter, right_col_x, y_offset, col_w, avail_rows_h
                )
            else:
                for idx, item in enumerate(self.bottom_data[:self.top_n]):
                    ry = y_offset + idx * row_height
                    self._row_rects.append((right_col_x, ry, col_w, row_height, item, False))
                    self.draw_industry_row(
                        painter, item, right_col_x, ry, col_w, row_height, False, eff_pt, qt_weight
                    )
        else:
            self._draw_no_data_placeholder(
                painter, y_offset, avail_rows_h
            )

        # 右下角拖拽缩放提示线
        grip_pen = QPen(QColor(180, 190, 210, min(140, max(50, int(self.opacity * 0.45)))), 1.2)
        painter.setPen(grip_pen)
        gx = self.width() - 12
        gy = self.height() - 12
        for offset in (4, 8, 12):
            painter.drawLine(gx - offset, gy, gx, gy - offset)

    def _draw_no_data_placeholder(self, painter: QPainter, y: float, h: float) -> None:
        """无数据时在数据区域居中绘制占位提示文字"""
        center_x = self.width() / 2.0
        center_y = y + h / 2.0
        avail_w = max(80.0, self.width() - 40.0)
        scale = max(0.7, min(1.3, min(avail_w / 380.0, h / 220.0)))

        # 图标圆圈
        icon_r = max(12.0, 20.0 * scale)
        icon_cy = center_y - 22.0 * scale
        painter.setPen(QPen(QColor(80, 90, 120, 180), 2))
        painter.setBrush(QBrush(QColor(40, 50, 70, 120)))
        painter.drawEllipse(
            QRectF(center_x - icon_r, icon_cy - icon_r, icon_r * 2, icon_r * 2)
        )
        painter.setPen(QColor(120, 140, 180))
        painter.setFont(QFont("Arial", max(9, int(round(14 * scale)))))
        painter.drawText(
            QRectF(center_x - icon_r, icon_cy - icon_r, icon_r * 2, icon_r * 2),
            Qt.AlignCenter,
            "—",
        )

        # 主提示文字
        status = self._market_status_text or "暂无数据"
        painter.setPen(QColor(160, 170, 200))
        main_pt = max(8, min(16, int(round(self.font_size * 1.1 * scale))))
        painter.setFont(QFont("Microsoft YaHei", main_pt, QFont.Weight.Medium))
        fm = painter.fontMetrics()
        status_draw = fm.elidedText(status, Qt.ElideRight, int(avail_w))
        main_y = icon_cy + icon_r + 6.0 * scale
        painter.drawText(
            QRectF(20.0, main_y, avail_w, fm.height() + 4),
            Qt.AlignCenter,
            status_draw,
        )

        # 副提示文字
        if not is_trading_time():
            sub_text = "开市后将自动刷新数据"
            painter.setPen(QColor(100, 110, 140))
            sub_pt = max(7, min(13, int(round(self.font_size * 0.9 * scale))))
            painter.setFont(QFont("Microsoft YaHei", sub_pt))
            fm2 = painter.fontMetrics()
            sub_draw = fm2.elidedText(sub_text, Qt.ElideRight, int(avail_w))
            painter.drawText(
                QRectF(20.0, main_y + fm.height() + 4, avail_w, fm2.height() + 4),
                Qt.AlignCenter,
                sub_draw,
            )

    def _draw_no_decline_placeholder(self, painter: QPainter, x: float, y: float, w: float, h: float) -> None:
        """右列占位提示：全市场上涨时，bottom 为空，显示\"今日无下跌板块\"。"""
        center_x = x + w / 2.0
        center_y = y + h / 2.0
        avail_w = max(40.0, w - 16.0)
        scale = max(0.7, min(1.3, min(w / 190.0, h / 200.0)))

        # 上涨图标（向上箭头圆圈，绿色调）
        icon_r = max(10.0, 16.0 * scale)
        icon_cy = center_y - 14.0 * scale
        painter.setPen(QPen(QColor(80, 180, 120, 180), 2))
        painter.setBrush(QBrush(QColor(40, 80, 60, 120)))
        painter.drawEllipse(
            QRectF(center_x - icon_r, icon_cy - icon_r, icon_r * 2, icon_r * 2)
        )
        painter.setPen(QColor(120, 220, 160))
        painter.setFont(QFont("Arial", max(9, int(round(13 * scale))), QFont.Weight.Bold))
        painter.drawText(
            QRectF(center_x - icon_r, icon_cy - icon_r, icon_r * 2, icon_r * 2),
            Qt.AlignCenter,
            "↑",
        )

        # 主提示文字
        main_text = "今日无下跌板块"
        painter.setPen(QColor(140, 200, 160))
        main_pt = max(8, min(15, int(round(self.font_size * scale))))
        painter.setFont(QFont("Microsoft YaHei", main_pt, QFont.Weight.Medium))
        fm = painter.fontMetrics()
        main_draw = fm.elidedText(main_text, Qt.ElideRight, int(avail_w))
        main_y = icon_cy + icon_r + 6.0 * scale
        painter.drawText(
            QRectF(x + 8.0, main_y, avail_w, fm.height() + 4),
            Qt.AlignCenter,
            main_draw,
        )

        # 副提示文字
        sub_text = "全市场上涨"
        painter.setPen(QColor(100, 130, 110))
        sub_pt = max(7, min(13, int(round(self.font_size * 0.9 * scale))))
        painter.setFont(QFont("Microsoft YaHei", sub_pt))
        fm2 = painter.fontMetrics()
        sub_draw = fm2.elidedText(sub_text, Qt.ElideRight, int(avail_w))
        painter.drawText(
            QRectF(x + 8.0, main_y + fm.height() + 4, avail_w, fm2.height() + 4),
            Qt.AlignCenter,
            sub_draw,
        )

    def draw_column_header(self, painter: QPainter, title_text: str, x: float, y: float, w: float, is_top: bool) -> None:
        color = QColor(65, 120, 255) if is_top else QColor(230, 130, 40)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)

        header_pt = max(8, min(14, int(round(self.font_size * 0.9))))
        header_font = QFont("Microsoft YaHei", header_pt, QFont.Weight.Bold)
        fm = QFontMetrics(header_font)
        top_text = f"Top{self.top_n}"

        # 若列宽较窄则自动缩小标题字号
        while header_pt > 7:
            header_font = QFont("Microsoft YaHei", header_pt, QFont.Weight.Bold)
            fm = QFontMetrics(header_font)
            needed = fm.horizontalAdvance(title_text) + fm.horizontalAdvance(top_text) + 26
            if needed <= w - 12:
                break
            header_pt -= 1

        header_h = max(20.0, float(fm.height() + 4))
        pill_w = float(fm.horizontalAdvance(title_text) + 8)
        top_w = float(fm.horizontalAdvance(top_text))
        ideal_w = pill_w + 8.0 + top_w + 16.0
        default_w = w - 48.0
        rect_w = max(min(w - 10.0, ideal_w), min(w - 10.0, default_w))
        rect_w = max(24.0, rect_w)
        rect_x = x + (w - rect_w) / 2.0

        painter.drawRoundedRect(QRectF(rect_x, y, rect_w, header_h), 5, 5)

        pill_h = max(12.0, header_h - 6.0)
        painter.setBrush(QBrush(QColor(40, 45, 55)))
        painter.drawRoundedRect(QRectF(rect_x + 4.0, y + 3.0, pill_w, pill_h), 3, 3)

        painter.setFont(header_font)
        painter.setPen(color)
        painter.drawText(QRectF(rect_x + 4.0, y + 3.0, pill_w, pill_h), Qt.AlignCenter, title_text)

        painter.setPen(QColor(255, 255, 255))
        top_x = rect_x + 4.0 + pill_w + 4.0
        avail_top_w = max(4.0, rect_x + rect_w - 4.0 - top_x)
        elided_top = fm.elidedText(top_text, Qt.ElideRight, int(avail_top_w))
        painter.drawText(QRectF(top_x, y, avail_top_w, header_h), Qt.AlignVCenter | Qt.AlignLeft, elided_top)

        if rect_x - x >= 4.0:
            painter.setBrush(QBrush(color))
            painter.setPen(Qt.NoPen)
            painter.drawPolygon([
                QPoint(int(rect_x - 3), int(y + header_h - 5)),
                QPoint(int(rect_x + 5), int(y + header_h - 5)),
                QPoint(int(rect_x + 5), int(y + header_h)),
            ])
            painter.drawPolygon([
                QPoint(int(rect_x + rect_w + 3), int(y + header_h - 5)),
                QPoint(int(rect_x + rect_w - 5), int(y + header_h - 5)),
                QPoint(int(rect_x + rect_w - 5), int(y + header_h)),
            ])

    def draw_industry_row(
        self,
        painter: QPainter,
        item: dict,
        x: float,
        y: float,
        w: float,
        h: float,
        is_top: bool,
        font_pt: int | None = None,
        font_weight: QFont.Weight | None = None,
    ) -> None:
        name = item.get("name", "")
        percent = float(item.get("change_percent", 0.0))

        if percent > 0:
            color = QColor(255, 85, 85)
        elif percent < 0:
            color = QColor(50, 220, 100)
        else:
            color = QColor(150, 150, 150)

        arrow = "↑" if percent > 0 else "↓" if percent < 0 else "-"
        pt = font_pt if font_pt is not None else self.font_size
        weight = font_weight if font_weight is not None else resolve_font_weight(self.font_weight)

        name_font = QFont("Microsoft YaHei", pt, weight)
        pct_font = QFont("Arial", pt, weight)
        fm_name = QFontMetrics(name_font)
        fm_pct = QFontMetrics(pct_font)

        sign = "+" if percent > 0 else ""
        text = f"{sign}{percent:.2f}%"
        t_w = float(fm_pct.horizontalAdvance(text))
        ref_pct_w = max(t_w, float(fm_pct.horizontalAdvance("+99.99%")))
        arrow_w = float(fm_name.horizontalAdvance(arrow))

        pad_x = max(6.0, min(12.0, w * 0.04))
        arrow_gap = max(2.0, pt * 0.25)
        name_gap = max(4.0, pt * 0.35)

        pct_right_x = x + w - pad_x
        arrow_x = pct_right_x - ref_pct_w - arrow_gap - arrow_w
        name_x = x + pad_x
        avail_name_w = max(8.0, arrow_x - name_gap - name_x)

        display_name = fm_name.elidedText(name, Qt.ElideRight, int(avail_name_w))

        painter.setPen(QColor(220, 225, 230))
        painter.setFont(name_font)
        painter.drawText(QRectF(name_x, y, avail_name_w, h), Qt.AlignLeft | Qt.AlignVCenter, display_name)

        painter.setPen(color)
        painter.drawText(QRectF(arrow_x, y, arrow_w + 2.0, h), Qt.AlignLeft | Qt.AlignVCenter, arrow)

        painter.setFont(pct_font)
        painter.drawText(QRectF(pct_right_x - t_w - 2.0, y, t_w + 2.0, h), Qt.AlignRight | Qt.AlignVCenter, text)

    # ── 鼠标交互（拖拽移动 + 边缘拖拽缩放 + 点击下钻） ────────
    def _detect_resize_edges(self, pos: QPoint) -> str:
        """检测鼠标是否处于可拖拽缩放的边框/角区域，返回 'l'/'r'/'t'/'b' 组合。"""
        m = self._compute_layout_metrics()
        left = 8
        top = m["main_y_offset"]
        right = self.width() - 8
        bottom = self.height() - m["bottom_margin"]
        hit = 6
        corner_hit = 14
        x, y = pos.x(), pos.y()

        # 右下角扩大热区，便于抓取缩放手柄
        if x >= right - corner_hit and y >= bottom - corner_hit:
            return "rb"

        edges = ""
        bubble_right = m["bubble_x"] + m["bubble_w"]
        if x <= left + hit and (y >= top or y <= m["bubble_y"] + 6):
            edges += "l"
        elif x >= right - hit and y >= top - 4:
            edges += "r"

        if (x > bubble_right and top - 4 <= y <= top + hit) or (x <= bubble_right and y <= m["bubble_y"] + 6):
            edges += "t"
        elif y >= bottom - hit:
            edges += "b"

        return edges

    @staticmethod
    def _cursor_for_edges(edges: str) -> Qt.CursorShape:
        if edges in ("lt", "rb"):
            return Qt.SizeFDiagCursor
        if edges in ("rt", "lb"):
            return Qt.SizeBDiagCursor
        if edges in ("l", "r"):
            return Qt.SizeHorCursor
        if edges in ("t", "b"):
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def _is_over_row(self, pos: QPoint) -> bool:
        for rx, ry, rw, rh, _, _ in self._row_rects:
            if rx <= pos.x() <= rx + rw and ry <= pos.y() <= ry + rh:
                return True
        return False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            gp = event.globalPosition().toPoint()
            lp = self.mapFromGlobal(gp)

            edges = self._detect_resize_edges(lp)
            if edges:
                self._resize_edges = edges
                self._resize_start_global = gp
                self._resize_start_geo = self.geometry()
                self.setCursor(self._cursor_for_edges(edges))
                event.accept()
                return

            for rx, ry, rw, rh, item, _ in self._row_rects:
                if rx <= lp.x() <= rx + rw and ry <= lp.y() <= ry + rh:
                    code = item.get("code", "")
                    name = item.get("name", "")
                    if code:
                        dlg = StockListDialog(
                            name,
                            code,
                            self,
                            font_size=self.font_size,
                            font_weight=self.font_weight,
                        )
                        dlg.exec()
                    event.accept()
                    return

            self.drag_pos = gp - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        gp = event.globalPosition().toPoint()
        if (event.buttons() & Qt.LeftButton) and self._resize_edges and self._resize_start_geo is not None and self._resize_start_global is not None:
            dx = gp.x() - self._resize_start_global.x()
            dy = gp.y() - self._resize_start_global.y()
            orig = self._resize_start_geo
            min_w = self.minimumWidth()
            min_h = self.minimumHeight()

            new_x = orig.x()
            new_y = orig.y()
            new_w = orig.width()
            new_h = orig.height()

            if "r" in self._resize_edges:
                new_w = max(min_w, orig.width() + dx)
            elif "l" in self._resize_edges:
                new_w = max(min_w, orig.width() - dx)
                new_x = orig.x() + orig.width() - new_w

            if "b" in self._resize_edges:
                new_h = max(min_h, orig.height() + dy)
            elif "t" in self._resize_edges:
                new_h = max(min_h, orig.height() - dy)
                new_y = orig.y() + orig.height() - new_h

            self.setGeometry(new_x, new_y, new_w, new_h)
            self.update()
            event.accept()
            return

        if (event.buttons() & Qt.LeftButton) and self.drag_pos is not None:
            self.move(gp - self.drag_pos)
            event.accept()
            return

        lp = self.mapFromGlobal(gp)
        edges = self._detect_resize_edges(lp)
        if edges:
            self.setCursor(self._cursor_for_edges(edges))
        elif self._is_over_row(lp):
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        was_interacting = bool(self._resize_edges or self.drag_pos is not None)
        self._resize_edges = ""
        self._resize_start_global = None
        self._resize_start_geo = None
        self.drag_pos = None
        if was_interacting:
            self.save_geometry(user_initiated=True)

    def leaveEvent(self, event) -> None:
        if not self._resize_edges and self.drag_pos is None:
            self.setCursor(Qt.ArrowCursor)
        super().leaveEvent(event)

    # ── 右键菜单 ──────────────────────────────────────────────
    def _apply_settings(
        self,
        new_n: int,
        new_op: int,
        new_autostart: bool,
        new_font_size: int | None = None,
        new_font_weight: str | None = None,
    ) -> None:
        """统一应用设置变更，消除 contextMenuEvent 与 contextMenuEvent_settings 的重复"""
        old_n = self.top_n
        old_font_size = self.font_size
        old_w = self.width()
        old_h = self.height()
        old_metrics = self._compute_layout_metrics()

        n_changed = new_n != self.top_n
        if n_changed:
            self.top_n = new_n
            self.settings["top_n"] = self.top_n

        if new_op != self.opacity:
            self.opacity = new_op
            self.settings["opacity"] = self.opacity

        font_size_changed = False
        if new_font_size is not None:
            clamped_fs = clamp_font_size(new_font_size)
            if clamped_fs != self.font_size:
                self.font_size = clamped_fs
                self.settings["font_size"] = self.font_size
                font_size_changed = True

        if new_font_weight is not None and new_font_weight.lower() in _FONT_WEIGHT_MAP:
            norm_fw = new_font_weight.lower()
            if norm_fw != self.font_weight:
                self.font_weight = norm_fw
                self.settings["font_weight"] = self.font_weight

        autostart_set(new_autostart)
        self.settings["autostart"] = new_autostart

        if n_changed or font_size_changed:
            self._update_min_size()
            new_metrics = self._compute_layout_metrics()
            old_avail_h = max(old_n * 16.0, float(old_h - old_metrics["overhead"]))
            old_row_h = old_avail_h / max(1, old_n)

            if font_size_changed:
                scale = self.font_size / float(old_font_size)
                target_w = int(round(old_w * scale))
                target_h = int(round(new_metrics["overhead"] + self.top_n * old_row_h * scale))
            else:
                target_w = old_w
                target_h = int(round(new_metrics["overhead"] + self.top_n * old_row_h))

            clamped_w, clamped_h = self._clamp_to_screen_bounds(target_w, target_h)
            self.resize(clamped_w, clamped_h)
            self.settings["window_width"] = self.width()
            self.settings["window_height"] = self.height()

        if hasattr(self, "save_callback"):
            self.save_geometry(user_initiated=n_changed or font_size_changed)

        if n_changed:
            self._schedule_fetch()
        self.update()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        top_action = menu.addAction("取消置顶" if self.always_on_top else "置顶")
        hide_action = menu.addAction("最小化到托盘")
        btn_settings = menu.addAction("设置...")
        btn_about = menu.addAction("关于")
        close_action = menu.addAction("退出")
        apply_menu_font(menu, self.font_size, self.font_weight)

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
            self.save_geometry()
            sys.exit(0)

    def contextMenuEvent_settings(self) -> None:
        """供系统托盘菜单直接调起设置对话框"""
        self._open_settings()

    def _open_settings(self) -> None:
        dlg = SettingsDialog(
            self.top_n,
            self.opacity,
            autostart_is_enabled(),
            self.font_size,
            self.font_weight,
            self,
        )
        if dlg.exec():
            new_n, new_op, new_autostart, new_font_size, new_font_weight = dlg.get_settings()
            self._apply_settings(new_n, new_op, new_autostart, new_font_size, new_font_weight)

    # ── 关于对话框 ────────────────────────────────────────────
    def show_about(self) -> None:
        dlg = _TopmostDialog(self)
        dlg.setWindowTitle("关于")
        ui_font = build_ui_font(self.font_size, self.font_weight)
        dlg.setFont(ui_font)
        scale = self.font_size / float(DEFAULT_FONT_SIZE)

        layout = QVBoxLayout()
        layout.setSpacing(max(10, int(round(10 * scale))))
        margin = max(20, int(round(20 * scale)))
        layout.setContentsMargins(margin, margin, margin, margin)

        title_label = QLabel("ITGeeker Industry Widget")
        title_label.setAlignment(Qt.AlignCenter)
        title_pt = max(self.font_size + 3, int(round(self.font_size * 1.3)))
        title_label.setFont(QFont("Microsoft YaHei", title_pt, QFont.Weight.Bold))

        ver_label = QLabel(f"版本：v{APP_VERSION}")
        ver_label.setAlignment(Qt.AlignCenter)

        copy_label = QLabel("Copyright © 2024 ITGeeker技术奇客")
        copy_label.setAlignment(Qt.AlignCenter)

        url_label = QLabel('<a href="https://www.itgeeker.net">https://www.itgeeker.net</a>')
        url_label.setAlignment(Qt.AlignCenter)
        url_label.setOpenExternalLinks(True)

        btn_ok = QPushButton("确定")
        btn_ok.setMinimumWidth(max(80, int(round(80 * scale))))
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
        dlg_w, dlg_h = _compute_scaled_dialog_size(320, 180, self.font_size, self, min_w=300, min_h=170)
        hint = dlg.sizeHint()
        dlg.resize(max(dlg_w, hint.width()), max(dlg_h, hint.height()))
        dlg.exec()
