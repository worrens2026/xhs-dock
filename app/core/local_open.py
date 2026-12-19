"""用系统文件管理器打开本地文件夹（跨平台，GUI 共用）。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def open_folder(path: str | Path) -> bool:
    """打开指定文件夹；路径不存在返回 False。传入文件路径时打开其所在文件夹。"""
    p = Path(str(path)).expanduser()
    if not p.exists():
        return False
    if p.is_file():
        p = p.parent
    if sys.platform == "win32":
        subprocess.run(["explorer", str(p)])
    elif sys.platform == "darwin":
        subprocess.run(["open", str(p)])
    else:
        subprocess.run(["xdg-open", str(p)])
    return True
