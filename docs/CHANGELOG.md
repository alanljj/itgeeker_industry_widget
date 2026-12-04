# 更新日志 (Changelog)

本文档记录 **ITGeeker Industry Widget** 的版本变更历史，版本号以 `constants.py` 中的 `APP_VERSION` 为准。

## [1.3.7.0] - 2026-12-04

### 问题修复与多屏增强 (Fixes & Improvements)
- **彻底解决多显示器休眠唤醒或重启后的窗口漂移问题**（新增 [display_manager.py](../display_manager.py)）：
  - **硬件唯一标识识别**：Windows 下通过 `EnumDisplayMonitors`、`GetMonitorInfoW`、`EnumDisplayDevicesW` 与注册表 EDID（厂商、产品码、序列号）及 PnP 实例路径识别物理显示器，不再受 `\\.\DISPLAY1` / `\\.\DISPLAY2` 编号重排影响。
  - **相对 WorkArea 比例坐标**：保存时基于原生 `GetWindowRect` 物理坐标计算窗口左上角相对于当前显示器工作区（`WorkArea`）的归一化比例 `rel_x`、`rel_y`；恢复时先按硬件标识定位目标显示器当前 `WorkArea` 与 DPI，再按比例还原绝对坐标与物理尺寸，并自动兼容迁移旧版仅含 `pos_x`/`pos_y` 的配置（移除原有主屏范围限制）。
  - **休眠断屏保护**：目标外接显示器暂未唤醒或未连接时，临时在主屏可见区落位并保留原 `monitor_id`、`rel_x`、`rel_y` 不被覆盖，待外接屏恢复连接后自动归位。
  - **系统消息拦截与防抖延迟恢复**：在 `IndustryWidget.nativeEvent()` 中拦截 `WM_DISPLAYCHANGE`、`WM_DPICHANGED`、`WM_SETTINGCHANGE (SPI_SETWORKAREA)` 与 `WM_POWERBROADCAST`（含系统休眠唤醒及 `RegisterPowerSettingNotification` 显示电源唤醒通知），配合 Qt 屏幕拓扑信号与 `800ms` 防抖定时器（`DISPLAY_RESTORE_DEBOUNCE_MS`），待操作系统完成多屏布局后再统一执行还原。
  - **原生 Win32 API 定位**：Windows 下直接调用 `SetWindowPos(..., SWP_NOZORDER | SWP_NOACTIVATE)` 落位，并在跨 DPI 切换触发 `WM_DPICHANGED` 后二次校准，绕过框架边界吸附与跨屏弹回主屏问题。
- **启动与托盘恢复流程统一**：移除 `main.py` 启动时冗余的 `widget.move(pos_x, pos_y)` 覆盖调用；切换托盘显隐、更改置顶状态及正常退出时统一复用 `restore_position()` / `save_geometry()`；`_update_min_size()` 改用当前所在显示器而非固定主屏计算可用空间。

## [1.3.6.0] - 2026-12-03

### 新增功能 (Features)
- **可配置字体大小与字重**：支持在设置对话框中自定义字体大小（`8` ~ `24`，默认 `10`）与字重（细体 / 常规 / 适中 / 半粗 / 粗体 / 特粗，默认适中），并持久化保存至配置文件。
- **窗口边缘拖拽缩放与尺寸记忆**：支持拖拽悬浮窗边缘或角落调整窗口宽高（最小宽度 `280`、最小高度 `150`，默认宽度 `428`），退出或调整后自动保存 `window_width` 与 `window_height`，内容排版随窗口尺寸自适应缩放。
- **统一全局界面字体缩放**：右键菜单、托盘菜单（`apply_menu_font`）、设置对话框、成分股弹窗及「关于」对话框均同步应用主窗口的字体大小与字重设置。

### 问题修复 (Fixes)
- **Windows 置顶窗口遮挡弹窗问题**：新增 `_TopmostDialog` 对话框基类，确保设置、成分股列表及「关于」弹窗在主窗口置顶时同步保持置顶并激活到前台；同时优化表头与列表区域的垂直间距。
- **成分股弹窗缩放适配**：修复 `StockListDialog` 未随主窗口字体配置缩放的问题，表格、表头与按钮布局同步适配。

### 打包与工程优化 (Build & Chores)
- **打包自动保留历史版本 EXE**：更新 `build.py`，打包前不再删除 `dist\` 目录，而是自动读取已有 `ITGeekerIndustryWidget.exe` 内嵌的版本信息（Windows `version.dll` + 跨平台 PE `VS_VERSION_INFO` 解析，异常时回退到 `constants.py` / `version_info.txt` / 文件修改时间），重命名为 `ITGeekerIndustryWidget_v<版本号>.exe` 归档保留。
- **精简 PyInstaller 单文件体积**：新增并跟踪 `ITGeekerIndustryWidget.spec`，排除未使用的 `PySide6` 子模块（`QtQuick`、`QtQml`、`QtPdf`、`QtNetwork`、`QtWebEngine*`、`QtMultimedia`、`Qt3D*`、`QtCharts` 等）、离线/测试依赖（`PIL`、`pytest`、`setuptools`、`tkinter` 等）、冗余 Qt 插件（虚拟键盘、`qpdf`、`sqldrivers` 等）、非简体中文翻译文件以及 Windows 软件 OpenGL/ANGLE 回退 DLL，并开启字节码 `optimize=1` 与 `upx=True`（存在 UPX 时自动压缩）。
- **依赖与文档调整**：在 `pyproject.toml` 中声明项目依赖以支持 `uv` 管理；将 `Disclaimer.md` 移至 `docs/Disclaimer.md`；同步更新 `README.md` 版本号与打包说明。

## [1.3.5.0] - 2026-07-20

- 初始发布版本：提供 Windows 桌面 A 股行业涨跌幅双列悬浮窗、系统托盘菜单、交易日历门控自动刷新、成分股下钻与 CSV 导出、窗口位置记忆、开机自启与外部 `api_config.json` 热配置支持。
