"""打包 xhs-dock v3.0 为 Win10/Win11 独立目录（onedir，精简版）。

产物：dist/xhs-dock-v3/
  ├── xhs-dock-v3.exe      主程序（第一层，双击即用）
  ├── _internal/           Python 运行时 + 精简 PySide6 GUI
  ├── workers/             下载 workers
  │   ├── xhs_worker.exe        小红书
  │   ├── web_archive_worker.exe 网页存档
  │   └── _internal/
  ├── runtime/             内置下载模块
  └── README.md
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
_STAMP = str(int(time.time()))
STAGE = ROOT / "dist" / f"_stage_{_STAMP}"
DIST = ROOT / "dist" / "xhs-dock-v3"

PYSIDE6_DROP = [
    "opengl32sw.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6QmlMeta.dll",
    "Qt6QmlModels.dll", "Qt6QmlWorkerScript.dll", "Qt6OpenGL.dll",
    "Qt6VirtualKeyboard.dll", "Qt6Svg.dll", "Qt63DRender.dll",
    "Qt6DataVisualization.dll", "Qt6Charts.dll", "Qt6Sensors.dll",
    "Qt6SerialPort.dll", "Qt6Test.dll", "Qt6Quick3DRuntimeRender.dll",
    "Qt6Quick3DPhysics.dll",
]


def run_pyinstaller(script: Path, name: str) -> None:
    stamp = f"{name}_{int(time.time() * 1000)}"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(STAGE),
        "--workpath", str(BUILD / stamp),
        "--specpath", str(BUILD / stamp),
        "--name", name,
        "--paths", str(ROOT / "runtime" / "core"),
        "--hidden-import", "source",
    ]
    if name == "xhs-dock-v3":
        cmd += ["--windowed", "--icon", str(ROOT / "assets" / "app.ico")]
    for mod in [
        "curl_cffi", "aiofiles", "aiosqlite", "lxml", "emoji", "openpyxl",
        "rich", "click", "pyperclip", "pydantic", "fastapi", "uvicorn",
        "websockets", "anyio", "lxml.etree", "lxml.html",
    ]:
        cmd += ["--hidden-import", mod]
    for mod in [
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    ]:
        cmd += ["--exclude-module", mod]
    cmd += ["--collect-all", "curl_cffi", str(script)]
    print("RUN:", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=str(ROOT))


def slim_main_runtime(main_dir: Path) -> None:
    p6 = main_dir / "_internal" / "PySide6"
    if not p6.is_dir():
        return
    for name in PYSIDE6_DROP:
        f = p6 / name
        if f.exists():
            f.unlink()
    # 翻译文件保留：整批删除会触发沙箱的批量删除保护，收益仅约 6MB


def _sync_tree(src: Path, dst: Path, skip=None) -> None:
    skip = skip or (lambda rel: False)
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        if skip(rel):
            continue
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            if (
                not target.exists()
                or target.suffix.lower() == ".exe"
                or target.stat().st_size != item.stat().st_size
            ):
                shutil.copy2(item, target)


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    run_pyinstaller(ROOT / "app" / "main.py", "xhs-dock-v3")
    slim_main_runtime(STAGE / "xhs-dock-v3")
    run_pyinstaller(ROOT / "app" / "worker_launcher.py", "xhs_worker")
    run_pyinstaller(ROOT / "app" / "worker_launcher_web.py", "web_archive_worker")

    _sync_tree(STAGE / "xhs-dock-v3", DIST)
    _sync_tree(STAGE / "xhs_worker", DIST / "workers")
    _sync_tree(STAGE / "web_archive_worker", DIST / "workers")

    vol = DIST / "workers" / "Volume"
    if vol.is_dir():
        for p in vol.rglob("*"):
            if p.is_file() and (p.suffix.lower() in {".db", ".log"} or p.parent.name == "Log"):
                p.unlink()

    for d in ["app", "runtime", "assets"]:
        _sync_tree(ROOT / d, DIST / d,
                   skip=lambda rel: "__pycache__" in rel.parts or rel.suffix == ".pyc")
    shutil.copy2(ROOT / "README.md", DIST / "README.md")

    total = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file())
    print(f"打包完成：{DIST}（{total/1024/1024:.1f} MB，stage: {STAGE}）", flush=True)


if __name__ == "__main__":
    main()
