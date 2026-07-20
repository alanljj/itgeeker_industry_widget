# 行业板块微件增强及打包装包方案

此计划旨在实现应用程序的以下关键目标，增强应用功能并交付最终的 Windows 可执行文件。

## Proposed Changes

---

### [功能 1] 位置记忆与窗口控制
增加应用的位置记忆和最小化相关支持。

#### [MODIFY] main.py
- 将应用图标设置到全局 `QApplication` 对象。
- 修改主入口，引入 `QSystemTrayIcon`，创建系统托盘，并绑定左键显示/隐藏逻辑，右键退出菜单。
- 移除固定位置 `widget.move(100, 100)`，改为从 `settings` 中读取位置。
- 设置 `app.setQuitOnLastWindowClosed(False)` 使得隐藏窗口时应用不在后台自动退出。

#### [MODIFY] industry_widget_window.py
- 在 `mouseReleaseEvent` 中，记录窗口拖动结束后的最终坐标，并调用 `save_callback` 保存设置。
- 在右键菜单中增加“最小化到托盘”选项，触发窗口 `hide()`。
- 当 `__init__` 中存在 `pos_x` 和 `pos_y` 且都在屏幕可见范围内时，恢复到对应位置，否则默认居中或给默认坐标。

---

### [功能 2] 生成应用图标并适配
程序尚未具有图标，需要添加统一图标。

#### [NEW] icon.ico
- 使用 AI 图像生成工具创建一枚科技财务风格的方形图标（深蓝色底色+K线/上涨趋势元素），并将其转换为 `.ico` 格式，不仅用于代码中的任务栏、托盘，更用于最终打包出的 PE 文件本身（资源）。

---

### [功能 3] 打包与元数据(Version Info)
需要将 Python 脚本打包为标准 `.exe`。

#### [NEW] version_info.txt
创建一个 PyInstaller 可用的版本信息文件，定义以下元数据信息：
- 版本号: 1.0.0.0
- 内部和外部名称: Geeker Industry Widget
- 公司/开发者名: ITGeeker技术奇客
- 公司网站或相关引用: https://www.itgeeker.net

#### [NEW] build.py (或 build.bat)
创建一个自动化打包脚本，执行 `pyinstaller` 的打包指令，带上 `--noconsole`，`--onefile`，指定 `--icon=icon.ico` 与 `--version-file=version_info.txt` 以满足所有需求。

## User Review Required

> [!CAUTION]  
> 将程序打包成 `.exe` 时，可能会遇到部分杀毒软件误报的问题，这是由于单纯的 PyInstaller 不包含有效的数字签名（Code Signing Certificate）。如果遇到这一情况需要加入白名单运行。

## Open Questions

> [!IMPORTANT] 
> 1. 您是否偏好某一种图标风格？刚才我让 AI 自动生成了一版的预览图（见下文），如果没有特殊需求，将使用该图来转换格式。
> 2. PyInstaller 打包出来的 `.exe` 会在 `dist/` 文件夹下方，您稍后是否需要我在您的机器上自动为您执行此打包命令？

## Verification Plan

### Automated Tests
1. 通过 `python main.py` 进行局部测试，验证拖动退出是否保持位置。
2. 验证系统托盘能否呼出/隐藏，进程是否存留。

### Manual Verification
1. 观察生成好的 `dist/Geeker Industry Widget.exe` 属性->详细信息 中，是否按要求注明了全部版权信息与开发者链接。
