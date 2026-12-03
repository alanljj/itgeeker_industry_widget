<div align="center">

# ITGeeker Industry Widget

[![Version](https://img.shields.io/badge/version-v1.3.6.0-blue)](#)
[![Python](https://img.shields.io/badge/python-3.14-blue)](#)
[![Platform](https://img.shields.io/badge/platform-Windows-blue)](#)
[![License](https://img.shields.io/badge/license-Mulan%20PSL%20v2-blue)](#)
[![PySide6](https://img.shields.io/badge/UI-PySide6-green)](#)

</div>

> 适用版本：**v1.3.6.0** · 仅 Windows · 木兰宽松许可证第 2 版

## 项目简介

**ITGeeker Industry Widget**（ITGeeker 技术奇客）是一款专为 Windows 桌面设计的 A 股行业涨跌悬浮窗。它常驻系统托盘，按 **涨幅榜 / 跌幅榜** 双列展示行业板块，点击任一行业可下钻成分股并一键导出 CSV。当前版本仅在 Windows 上运行，依赖 PySide6 与 requests，数据源为东方财富（Eastmoney）公开接口的备用节点。

它不追求大而全的交易终端，只解决「扫一眼行情」这件小事。放在副屏角落或者主屏边缘，办公时余光扫一下，无需切换窗口。

> 仓库根目录的 `pyproject.toml` 中 `0.1.0` 为 Python 包元数据占位版本，不表示应用版本号，请以 `constants.py` 中 `APP_VERSION = "1.3.6.0"` 为准。

## 核心特性

- **A 股行业涨跌幅双列展示**：左列涨幅榜 Top N，右列跌幅榜 Top N，同屏对比市场冷热。
- **可配置 Top N（1~50）**：默认 10，可在设置对话框调成 1 到 50 任意值。
- **可调背景不透明度（50~255）**：默认值 220，半透明效果让悬浮窗不遮挡下方窗口。
- **10 秒自动刷新，受交易日历门控**：定时器每 10 秒触发一次，但非 A 股交易时段直接跳过拉取。
- **异步后台线程拉取**：`QThread` 处理 HTTP 请求，主线程 UI 不卡顿。
- **点击行业下钻成分股**：弹出对话框显示代码、名称、现价、涨跌额、涨跌幅五列。
- **CSV 一键导出**：默认目录是 Windows 的 `Downloads\ITGeekerWidgetExport`。
- **窗口位置记忆**：拖动释放即保存坐标，下次启动恢复。
- **开机自启动**：通过 `HKEY_CURRENT_USER\...Run` 注册表实现，开关可随时取消。

## Demo

运行效果截图：

![ITGeeker Industry Widget 运行截图](./screenshot.png)

> 动图占位：实际演示 GIF 待补充，可由 `python main.py` 启动后自行录屏。

## 快速上手

环境要求：Windows 10/11、Python 3.14（见 `.python-version`）。

### 从源码运行（Windows PowerShell / CMD）

```powershell
# 进入项目目录
cd path\to\itgeeker_industry_widget

# 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # PowerShell
# 或 .\.venv\Scripts\activate.bat   # CMD

# 安装依赖
pip install -r requirements.txt

# 启动应用
python main.py
```

启动后窗口会立即显示，并在系统托盘出现一个小图标。左键单击托盘图标可切换窗口显隐；右键托盘图标可进入设置、关于、退出等菜单。

### 依赖一览

`requirements.txt` 内容如下：

```text
pyinstaller>=6.20.0
PySide6>=6.11.0
requests>=2.33.1
Pillow>=12.1.1
certifi>=2024.0.0
urllib3>=2.0.0
charset-normalizer>=3.3.0
idna>=3.6
```

> 测试提示：`tests/` 目录包含测试代码，但 `pytest` 不在 `requirements.txt` 中。如需本地执行测试，请单独安装：`pip install pytest`，再运行 `python -m pytest -q`。本文不声称这些测试在所有环境已通过，请开发者自行核对。

## 配置说明

应用在当前用户主目录下创建独立的配置目录，与源码目录完全隔离，不会污染仓库：

```text
%USERPROFILE%\itgeeker_widget_config\
├── config_industry.json   # 运行时窗体设置（Top N、不透明度、窗口位置等）
├── api_config.json        # API 节点与超时配置（可热更新，无需重打包）
├── cache_industry.json    # 最近一次行业数据缓存（启动时暖启动用）
└── logs\                  # 按日切分的滚动日志
```

### `config_industry.json`

窗体设置文件，仅在第一次保存设置时落盘。结构示例：

```json
{
  "refresh_interval": 10,
  "top_n": 10,
  "opacity": 220,
  "pos_x": 100,
  "pos_y": 100,
  "autostart": false
}
```

### `api_config.json`

API 节点与超时配置。修改后下次启动或下一次拉取时生效，无需重新打包：

```json
{
  "api_nodes": [
    "push2delay.eastmoney.com",
    "push2delay2.eastmoney.com"
  ],
  "request_timeout": 8
}
```

> 当前版本仅配置了东方财富的备用节点（同一供应商的两个冗余主机），不是多家独立行情商。如默认节点被运营商限速，可按上述结构自定义。

### `cache_industry.json`

最近一次成功的行业数据缓存。正常退出（托盘菜单「退出」路径）会写入；强杀进程等异常路径不会写缓存。启动时优先读取用于暖启动，展示前一日收盘数据。

## 打包成 Windows EXE

推荐使用仓库自带的 `build.py`，它会自动保留 `dist\` 中上一版本的 EXE（按嵌入式版本号重命名为 `ITGeekerIndustryWidget_v<版本号>.exe`），清理 `build\` 临时目录后再调用 PyInstaller：

```powershell
python build.py
```

等效直接命令：

```powershell
pyinstaller --noconfirm --clean ITGeekerIndustryWidget.spec
```

打包完成后新产物在 `dist\ITGeekerIndustryWidget.exe`（历史版本会以 `ITGeekerIndustryWidget_v<版本号>.exe` 保留在 `dist\` 目录中），是单文件、可双击、无控制台窗口的桌面程序。右键查看「属性 → 详细信息」可看到 `version_info.txt` 中的版本、公司名、官网等元数据。

> 默认仓库打包出的 `ITGeekerIndustryWidget.exe` 未做数字签名，部分杀软可能误报。建议优先确认下载来源，或按本文档自行从源码本地构建；如确需在企业内部分发，建议为产物配置代码签名证书后再行分发，避免简单地把杀软告警当成误报忽略。

## 贡献指南

欢迎通过 Issue 与 Pull Request 参与改进。基础流程：

1. **Fork** 本仓库到你的账号。
2. **创建特性分支**：`git checkout -b feature/your-feature-name`。
3. **本地开发**：保持单次提交的职责单一，遵循仓库现有的模块划分（如 `data_service.py`、`async_workers.py`、`industry_widget_window.py`）。
4. **运行检查**：在动手前确认 `python main.py` 能正常启动；如修改了数据接口，请补充或更新 `tests/` 中的用例。
5. **提交（Commit）**：使用中文或英文撰写清晰的提交信息，说明改动动机与影响面。
6. **推送并发起 PR（Pull Request）**：将分支推送到你的 Fork，然后在主仓库发起 PR，描述问题背景、解决方案与测试情况。

代码风格遵循仓库现有约定（PEP 8、类型注解优先、模块边界清晰）。重大变更请先开 Issue 讨论方向，再提交代码。

## 限制与免责声明

为了对使用者负责，必须把当前的边界说清楚。

- **仅 Windows**：通过 `winreg` 写注册表实现自启动，通过 Windows Shell API 解析 Downloads 路径，无法直接在 macOS / Linux 运行。
- **依赖第三方 API**：行情来自东方财富公开接口，服务方变更字段或下线接口时，应用可能暂时拿不到数据，此时会保留最后一次成功的结果而不是显示空白。
- **数据延迟与精度**：行情来自第三方公开接口，存在抓取与分发延迟，时点与精度可能与交易所撮合数据不一致，重大决策请以交易所公告为准。
- **非交易时段不拉取**：受 `market_schedule.py` 控制，A 股节假日表内建 2024 到 2027 年数据。**2026 与 2027 年的节假日与调休日期仍为预估**，遇到国务院办公厅更新发布时，需要维护者手动同步，否则可能出现「明明是工作日却被认为休市」的情况。
- **未签名 EXE**：见上文「打包成 Windows EXE」一节。
- **非投资建议**：本工具仅展示公开行情，不构成任何买卖建议。详情请阅读仓库内 `ITGeekerIndustryWidget免责声明_2026-07-26.md`。

## 开源协议

本项目采用 **木兰宽松许可证第 2 版（Mulan PSL v2）** 开源，允许商业使用、修改、私有 fork。依据许可证第 4 条，分发时须随附本许可证副本，并保留软件中的版权、专利、商标及免责声明。完整文本见仓库根目录 `LICENSE` 文件。
