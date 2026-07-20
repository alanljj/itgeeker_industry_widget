# MEMORY.md - 项目长期记忆

## 项目基本信息

- **项目名称**：ITGeeker Industry Widget
- **当前目录**：`d:\git_geeker\geeker_dev\python_dev\py_fin\itgeeker_industry_widget`
- **EXE 名称**：`ITGeekerIndustryWidget.exe`（所有打包均用此名，不再使用旧名 `Geeker Industry Widget.exe`）
- **spec 文件**：`ITGeekerIndustryWidget.spec`
- **当前版本**：v1.3.4.0（`version_info.txt` 版本号 1.3.4.0）

## 技术栈

- Python 3.14 / PySide6 / PyInstaller 6.x
- **虚拟环境**：`D:\git_nas\pyenv\pyenv_geekerDev_314\Scripts\python.exe`
- **依赖文件**：`requirements.txt`（PySide6、requests、Pillow 三个直接依赖）
- 系统托盘：`QSystemTrayIcon`
- 数据来源：东方财富行业板块 API

## 工作流程约定

- **打包规则**：修改代码后 → 只修改 Python 源文件 + lint 检查 + 写记忆文件，**不自动打包 exe**。等用户测试 Python 版本确认没问题后，再按需打包
- `APP_VERSION` 常量在 `main.py` 和 `industry_widget_window.py` 中分别定义，需保持同步
- 打包图标资源通过 `resource_path()` 兼容 `sys._MEIPASS` 和开发环境
- spec 文件 `datas` 须包含 `('icon.ico', '.')` 和 `('icon.png', '.')`
- 打包命令：`pyinstaller --noconfirm --clean ITGeekerIndustryWidget.spec`，或运行 `python build.py`
- PyInstaller 有时在最后写 build timestamp 阶段报 `PermissionError`，但 EXE 实际已生成，不影响结果
- **PyInstaller bug**：`PyInstaller\utils\win32\versioninfo.py` 的 `load_version_info_from_text_file()` 中 `eval(text)` 缺少 globals，导致 `NameError`。修复：`eval(text)` → `eval(text, globals())`
- **非交易时段停止拉取**：`market_schedule.py` 判断 A 股开市时间，内置 2024-2027 法定节假日。`_schedule_fetch()` 在非交易时段跳过网络请求，休市时保持最后一帧数据
- **PyInstaller 打包注意**：spec 需 `collect_data_files("certifi")` 确保打包后 HTTPS 正常；logger.py 的 `_check_color_available()` 必须是模块级函数（不能用 `@classmethod`）
- **v1.3.4.0 新增功能**：非交易时段占位提示（`_draw_no_data_placeholder()`）、数据持久化缓存（退出保存 `cache_industry.json` / 启动恢复）、标题栏三段式状态逻辑
- **v1.3.4.0 修复 bottom 排序 bug**：原逻辑升序取前 N 个 = 涨幅最低，但用户期望"跌幅最大"。新逻辑：优先取 `change_percent < 0` 的板块按升序排列，不足 10 个用涨幅最低的正值补齐；全市场上涨时 bottom 返回空列表，UI 显示"今日无下跌板块"提示（`_draw_no_decline_placeholder()`）。**关键**：`main.py` 的 `save_data_cache` / `load_data_cache` 与 `industry_widget_window.py` 的 `_on_fetch_success` / `fetch_data` / `__init__` 缓存恢复逻辑均需放宽判断为 `if top_data:`，bottom 可为空列表

## 历史目录

- 旧目录：`stock_widget_industry_antigravity`（2026-04-09 迁移，内容已完整复制到新目录）
