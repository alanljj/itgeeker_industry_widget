import subprocess
import os
import shutil

DIST_DIR = "dist"
BUILD_DIR = "build"
SPEC_FILE = "ITGeekerIndustryWidget.spec"
EXE_NAME = "ITGeekerIndustryWidget"


def build():
    # 清理旧构建产物
    if os.path.exists(DIST_DIR):
        shutil.rmtree(DIST_DIR)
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
        cmd = [
            "pyinstaller",
            "--noconsole",
            "--onefile",
            f"--name={EXE_NAME}",
            "--add-data=icon.ico;.",
            "--add-data=icon.png;.",
            icon_arg,
            version_arg,
            "main.py",
        ]
        cmd = [c for c in cmd if c]

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=False)


if __name__ == "__main__":
    build()
