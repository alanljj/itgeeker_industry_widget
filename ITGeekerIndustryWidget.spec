# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec file for ITGeekerIndustryWidget
# 解决打包后网络请求失败的问题：添加 SSL、certifi、charset_normalizer 等隐藏依赖

import sys
import os

# PyInstaller >= 6.0 需要使用 collect_all
from PyInstaller.utils.hooks import collect_all, collect_data_files

# ── 收集 requests 相关依赖 ─────────────────────────────────────
# requests 需要这些隐藏模块才能正常工作
datas_requests = collect_data_files("requests")
datas_certifi = collect_data_files("certifi")  # SSL CA 证书（关键！）
datas_charset = collect_data_files("charset_normalizer")
datas_idna = collect_data_files("idna")
datas_urllib3 = collect_data_files("urllib3")

hiddenimports_requests = [
    "requests",
    "requests.utils",
    "requests.models",
    "requests.api",
    "requests.adapters",
    "requests.sessions",
    "requests.exceptions",
    "requests.structures",
    "urllib3",
    "urllib3.util",
    "urllib3.util.retry",
    "urllib3.util.url",
    "urllib3.util.util",
    "urllib3.util.timeout",
    "urllib3.exceptions",
    "urllib3.poolmanager",
    "urllib3.response",
    "urllib3.connection",
    "urllib3.connectionpool",
    "charset_normalizer",
    "charset_normalizer.models",
    "charset_normalizer.utils",
    "charset_normalizer.constant",
    "idna",
    "idna.core",
    "certifi",
]

# ── 收集 PySide6 相关依赖 ──────────────────────────────────────
datas_pyside6 = collect_data_files("PySide6")
hiddenimports_pyside6 = [
    "PySide6",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('icon.ico', '.'),
        ('icon.png', '.'),
    ] + datas_requests + datas_certifi + datas_charset + datas_idna + datas_urllib3 + datas_pyside6,
    hiddenimports=(
        hiddenimports_requests +
        hiddenimports_pyside6 +
        [
            # 应用模块
            "constants",
            "logger",
            "data_service",
            "market_schedule",
            "async_workers",
            "industry_widget_window",
        ]
    ),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "pandas",
        "PIL",
        "cv2",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='ITGeekerIndustryWidget',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='version_info.txt',
    icon=['icon.ico'],
)
