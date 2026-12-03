from datetime import datetime
import mmap
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

DIST_DIR = "dist"
BUILD_DIR = "build"
SPEC_FILE = "ITGeekerIndustryWidget.spec"
EXE_NAME = "ITGeekerIndustryWidget"

_VS_VERSION_INFO_MARKER = "VS_VERSION_INFO".encode("utf-16-le") + b"\x00\x00"
_VS_FIXEDFILEINFO_SIGNATURE = 0xFEEF04BD


def _normalize_version(version: str) -> str:
    """规范化版本号字符串，去除前导 v/V 与不安全文件名字符。"""
    cleaned = version.replace("\x00", "").strip()
    if "," in cleaned and "." not in cleaned:
        cleaned = re.sub(r"\s*,\s*", ".", cleaned)
    cleaned = cleaned.lstrip("vV").strip()
    cleaned = re.sub(r'[<>:"/\\|?*\s]+', "_", cleaned)
    return cleaned.strip("._")


def _extract_string_version(block: bytes, key_name: str) -> str | None:
    """从 VS_VERSION_INFO 原始块中提取 StringStruct 字符串值（如 FileVersion）。"""
    key_bytes = key_name.encode("utf-16-le") + b"\x00\x00"
    search_pos = 0
    while True:
        idx = block.find(key_bytes, search_pos)
        if idx == -1:
            return None
        search_pos = idx + 2
        if idx < 6:
            continue
        s_start = idx - 6
        s_len, s_val_len, s_type = struct.unpack_from("<3H", block, s_start)
        if s_type != 1 or s_val_len == 0 or s_start + s_len > len(block):
            continue
        val_rel = ((idx - s_start + len(key_bytes)) + 3) & ~3
        val_start = s_start + val_rel
        val_end = min(s_start + s_len, val_start + s_val_len * 2)
        if val_start >= val_end:
            continue
        raw_val = block[val_start:val_end].decode("utf-16-le", errors="ignore")
        normalized = _normalize_version(raw_val)
        if normalized:
            return normalized


def _get_exe_version_from_pe(exe_path: Path) -> str | None:
    """直接解析 PE 文件中的 VS_VERSION_INFO 资源获取版本号（跨平台）。"""
    try:
        if not exe_path.is_file() or exe_path.stat().st_size < 46:
            return None
        with exe_path.open("rb") as f:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                search_pos = 0
                while True:
                    idx = mm.find(_VS_VERSION_INFO_MARKER, search_pos)
                    if idx == -1:
                        return None
                    search_pos = idx + 2
                    if idx < 6:
                        continue
                    block_start = idx - 6
                    w_len, w_val_len, w_type = struct.unpack_from("<3H", mm, block_start)
                    if w_type != 0 or w_len < 40 or w_val_len not in (0, 52):
                        continue
                    if block_start + w_len > len(mm):
                        continue
                    block = mm[block_start : block_start + w_len]

                    fixed_version: str | None = None
                    if w_val_len == 52:
                        ffi_offset = (6 + len(_VS_VERSION_INFO_MARKER) + 3) & ~3
                        if ffi_offset + 52 > len(block):
                            continue
                        ffi = struct.unpack_from("<13I", block, ffi_offset)
                        if ffi[0] != _VS_FIXEDFILEINFO_SIGNATURE:
                            continue
                        ms, ls = ffi[2], ffi[3]
                        fixed_version = f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"

                    for key_name in ("FileVersion", "ProductVersion"):
                        str_ver = _extract_string_version(block, key_name)
                        if str_ver:
                            return str_ver

                    if fixed_version:
                        return fixed_version
    except OSError:
        return None


def _get_exe_version_win32(exe_path: Path) -> str | None:
    """在 Windows 上优先通过 version.dll 读取 EXE 文件版本信息。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        version_dll = ctypes.windll.version
        path_str = str(exe_path)
        handle = wintypes.DWORD(0)
        size = version_dll.GetFileVersionInfoSizeW(path_str, ctypes.byref(handle))
        if not size:
            return None

        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(path_str, 0, size, buf):
            return None

        ptr = ctypes.c_void_p()
        length = wintypes.UINT(0)
        if version_dll.VerQueryValueW(
            buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(length)
        ) and length.value >= 4:
            lang, codepage = struct.unpack_from("<2H", ctypes.string_at(ptr.value, 4))
            for key_name in ("FileVersion", "ProductVersion"):
                sub_block = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\{key_name}"
                str_ptr = ctypes.c_void_p()
                str_len = wintypes.UINT(0)
                if version_dll.VerQueryValueW(
                    buf, sub_block, ctypes.byref(str_ptr), ctypes.byref(str_len)
                ) and str_len.value:
                    val = ctypes.wstring_at(str_ptr.value, str_len.value)
                    normalized = _normalize_version(val)
                    if normalized:
                        return normalized

        if version_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) and length.value >= 52:
            ffi = struct.unpack_from("<13I", ctypes.string_at(ptr.value, 52))
            if ffi[0] == _VS_FIXEDFILEINFO_SIGNATURE:
                ms, ls = ffi[2], ffi[3]
                return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return None
    return None


def get_exe_version(exe_path: Path) -> str | None:
    """读取已有 EXE 内嵌的版本号，失败返回 None。"""
    return _get_exe_version_win32(exe_path) or _get_exe_version_from_pe(exe_path)


def get_fallback_version(exe_path: Path) -> str:
    """当 EXE 无内嵌版本信息时，依次回退到 constants.py、version_info.txt、文件修改时间。"""
    constants_file = Path("constants.py")
    if constants_file.is_file():
        match = re.search(
            r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']',
            constants_file.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if match:
            normalized = _normalize_version(match.group(1))
            if normalized:
                return normalized

    version_file = Path("version_info.txt")
    if version_file.is_file():
        content = version_file.read_text(encoding="utf-8", errors="ignore")
        match = re.search(r"FileVersion['\"]\s*,\s*u?['\"]([^'\"]+)['\"]", content)
        if match:
            normalized = _normalize_version(match.group(1))
            if normalized:
                return normalized

    mtime = exe_path.stat().st_mtime
    return datetime.fromtimestamp(mtime).strftime("%Y%m%d_%H%M%S")


def archive_previous_exe(dist_dir: str = DIST_DIR, exe_name: str = EXE_NAME) -> Path | None:
    """保留前一版本的 EXE，并将其重命名为 `<原文件名>_v<版本号>.exe`。"""
    exe_path = Path(dist_dir) / f"{exe_name}.exe"
    if not exe_path.is_file():
        return None

    version = get_exe_version(exe_path) or get_fallback_version(exe_path)
    archive_path = Path(dist_dir) / f"{exe_name}_v{version}.exe"
    os.replace(exe_path, archive_path)
    print(f"Archived previous exe: {exe_path} -> {archive_path}")
    return archive_path


def build() -> int:
    # 归档上一版本 EXE（不清理 dist 目录，以保留历史版本）
    archive_previous_exe(DIST_DIR, EXE_NAME)

    # 清理 PyInstaller 临时构建目录
    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)

    icon_arg = ""
    if os.path.exists("icon.ico"):
        icon_arg = "--icon=icon.ico"

    version_arg = ""
    if os.path.exists("version_info.txt"):
        version_arg = "--version-file=version_info.txt"

    # 优先使用 spec 文件，保证打包配置一致
    if os.path.exists(SPEC_FILE):
        cmd = [
            "pyinstaller",
            "--noconfirm",
            "--clean",
            SPEC_FILE,
        ]
    else:
        # 备用：直接从 main.py 生成
        exclude_modules = [
            "PIL",
            "Pillow",
            "pytest",
            "setuptools",
            "tkinter",
            "unittest",
            "PySide6.QtQml",
            "PySide6.QtQuick",
            "PySide6.QtPdf",
            "PySide6.QtNetwork",
            "PySide6.QtOpenGL",
            "PySide6.QtWebEngineCore",
        ]
        cmd = [
            "pyinstaller",
            "--noconsole",
            "--onefile",
            "--optimize=1",
            f"--name={EXE_NAME}",
            "--add-data=icon.ico;.",
            "--add-data=icon.png;.",
            *(f"--exclude-module={m}" for m in exclude_modules),
            icon_arg,
            version_arg,
            "main.py",
        ]
        cmd = [c for c in cmd if c]

    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, check=False)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(build())
