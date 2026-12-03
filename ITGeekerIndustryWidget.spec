# -*- mode: python ; coding: utf-8 -*-
import os
import sys

_DATAS = []
for _asset in ("icon.ico", "icon.png"):
    if os.path.exists(_asset):
        _DATAS.append((_asset, "."))

_EXCLUDES = [
    # 仅离线脚本 / 测试 / 打包期依赖，运行时无需打入
    "PIL",
    "Pillow",
    "pytest",
    "_pytest",
    "pluggy",
    "pygments",
    "setuptools",
    "pkg_resources",
    "distutils",
    "wheel",
    "pip",
    # 未使用的标准库模块
    "tkinter",
    "_tkinter",
    "unittest",
    "pydoc",
    "doctest",
    "pdb",
    "ensurepip",
    "venv",
    "idlelib",
    # 未使用的 PySide6 子模块（本应用仅使用 QtCore / QtGui / QtWidgets）
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtCharts",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtDataVisualization",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtXml",
    "PySide6.QtPrintSupport",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtHttpServer",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtTest",
    "PySide6.QtUiTools",
    "PySide6.QtConcurrent",
    "PySide6.QtAxContainer",
]

_DROP_QT_SUBDIRS = (
    "qml/",
    "resources/",
    "metatypes/",
    "plugins/platforminputcontexts/",
    "plugins/sqldrivers/",
    "plugins/multimedia/",
    "plugins/tls/",
    "plugins/networkinformation/",
    "plugins/networkaccess/",
    "plugins/qmltooling/",
    "plugins/sceneparsers/",
    "plugins/assetimporters/",
    "plugins/renderers/",
    "plugins/geoservices/",
    "plugins/position/",
    "plugins/texttospeech/",
    "plugins/sensors/",
    "plugins/canbus/",
    "plugins/geometryloaders/",
    "plugins/designer/",
    "plugins/webview/",
    "plugins/printsupport/",
    "plugins/iconengines/",
)

_DROP_QT_LIB_PREFIXES = (
    "qt6quick",
    "libqt6quick",
    "qt6qml",
    "libqt6qml",
    "qt6pdf",
    "libqt6pdf",
    "qt6network",
    "libqt6network",
    "qt6svg",
    "libqt6svg",
    "qt6opengl",
    "libqt6opengl",
    "qt6multimedia",
    "libqt6multimedia",
    "qt6sql",
    "libqt6sql",
    "qt63d",
    "libqt63d",
    "qt6charts",
    "libqt6charts",
    "qt6webengine",
    "libqt6webengine",
    "qt6printsupport",
    "libqt6printsupport",
    "qt6virtualkeyboard",
    "libqt6virtualkeyboard",
)

_DROP_IMAGEFORMATS = {
    "qpdf",
    "libqpdf",
    "qsvg",
    "libqsvg",
    "qtiff",
    "libqtiff",
    "qwebp",
    "libqwebp",
    "qtga",
    "libqtga",
    "qicns",
    "libqicns",
    "qwbmp",
    "libqwbmp",
}

_DROP_WIN_OPENGL_EXTRAS = {
    "opengl32sw.dll",
    "libegl.dll",
    "libglesv2.dll",
}


def _should_keep_bundled_file(dest_name: str, platform: str = sys.platform) -> bool:
    """过滤未使用的 Qt 插件、动态库、翻译文件与软件 OpenGL 回退库，减小单文件体积。"""
    norm = dest_name.replace("\\", "/").lower()
    base = norm.rsplit("/", 1)[-1]

    qt_sub = None
    if norm.startswith("pyside6/qt/"):
        qt_sub = norm[len("pyside6/qt/") :]
    elif norm.startswith("pyside6/"):
        qt_sub = norm[len("pyside6/") :]

    if qt_sub is not None:
        if qt_sub.startswith("translations/"):
            return base in ("qtbase_zh_cn.qm", "qt_zh_cn.qm")

        if any(qt_sub.startswith(prefix) for prefix in _DROP_QT_SUBDIRS):
            return False

        if qt_sub.startswith("plugins/imageformats/"):
            stem = base.split(".", 1)[0]
            if stem in _DROP_IMAGEFORMATS:
                return False

    if base.startswith(_DROP_QT_LIB_PREFIXES):
        return False

    if platform == "win32" and (
        base in _DROP_WIN_OPENGL_EXTRAS or base.startswith("d3dcompiler_")
    ):
        return False

    return True


a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=_DATAS,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=_EXCLUDES,
    noarchive=False,
    optimize=1,
)

a.binaries = [entry for entry in a.binaries if _should_keep_bundled_file(entry[0])]
a.datas = [entry for entry in a.datas if _should_keep_bundled_file(entry[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ITGeekerIndustryWidget",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=["vcruntime140.dll", "vcruntime140_1.dll"],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="icon.ico" if os.path.exists("icon.ico") else None,
    version="version_info.txt" if os.path.exists("version_info.txt") else None,
)
