"""worker 公共工具：JSON 行协议输出、配置读取、内置模块路径注入。"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict

# 保存进程真实 stdout：即使下载模块内部重定向打印，
# 协议输出也必须走这里，否则 GUI 收不到消息。
_REAL_STDOUT = sys.stdout
# 直接写二进制流，避免 Windows GBK 控制台把中文消息编码成乱码
_REAL_BUFFER = getattr(sys.stdout, "buffer", None)


def emit(msg_type: str, **kwargs) -> None:
    """向 stdout 输出一行 UTF-8 JSON（GUI 侧按 utf-8 解析）。"""
    line = json.dumps({"type": msg_type, **kwargs}, ensure_ascii=False) + "\n"
    if _REAL_BUFFER is not None:
        _REAL_BUFFER.write(line.encode("utf-8"))
        _REAL_BUFFER.flush()
    else:
        _REAL_STDOUT.write(line)
        _REAL_STDOUT.flush()


def log(message: str, level: str = "info") -> None:
    emit("log", level=level, message=message)


def error(message: str) -> None:
    emit("error", message=message)


def app_root() -> Path:
    # 开发态：_common.py -> workers -> app -> 项目根
    # 打包态：sys._MEIPASS 或 exe 所在目录的 _internal
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def find_runtime_core() -> Path:
    """查找内置运行模块目录，兼容开发态与打包态。"""
    import sys
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for base in [exe_dir] + list(exe_dir.parents)[:3]:
            cand = base / "runtime" / "core"
            if cand.is_dir():
                return cand
        return exe_dir / "runtime" / "core"
    return app_root() / "runtime" / "core"


def inject_runtime() -> Path:
    """把内置运行模块目录加入 sys.path 并返回该路径。"""
    root = find_runtime_core()
    if not root.is_dir():
        raise RuntimeError(f"runtime module missing: {root}")
    sys.path.insert(0, str(root))
    return root


MEDIA_SUFFIXES = {".mp4", ".mov", ".webm", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".avif", ".gif"}


def collect_media_files(root: str | Path, since_mtime: float = 0) -> list[str]:
    """只统计作品媒体文件，排除 SQLite/db/日志等非作品文件。"""
    out: list[str] = []
    for p in Path(root).rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in MEDIA_SUFFIXES:
            continue
        if p.stat().st_mtime < since_mtime - 2:
            continue
        out.append(str(p))
    return out


def filter_small_files(files: list[str], min_size: int) -> tuple[list[str], int]:
    """删除小于阈值的新下载文件，返回（保留文件, 删除数量）。

    min_size <= 0 时不做过滤。仅作用于 worker 本次任务产出的文件列表，
    不会触碰用户已有的其他文件。
    """
    if min_size <= 0:
        return files, 0
    kept: list[str] = []
    removed = 0
    for f in files:
        try:
            p = Path(f)
            if p.is_file() and p.stat().st_size < min_size:
                p.unlink()
                removed += 1
                continue
        except OSError:
            pass
        kept.append(f)
    return kept, removed


def safe_folder_name(name: str, fallback: str = "未知作者") -> str:
    """把平台账号昵称转成安全的 Windows 文件夹名。"""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:80] or fallback


def relocate_to_author(files: list[str], author: str, download_root: str) -> tuple[list[str], str]:
    """把本次下载文件移动到 download_root/<作者昵称>/，返回（新路径列表, 目标目录）。

    只处理传入的本次任务文件；同名文件自动追加序号，不覆盖已有文件。
    """
    target_dir = Path(download_root) / safe_folder_name(author)
    target_dir.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    for f in files:
        src = Path(f)
        if not src.is_file():
            continue
        dst = target_dir / src.name
        if dst.exists():
            i = 2
            while True:
                cand = target_dir / f"{src.stem}_{i}{src.suffix}"
                if not cand.exists():
                    dst = cand
                    break
                i += 1
        try:
            shutil.move(str(src), str(dst))
            moved.append(str(dst))
        except OSError:
            moved.append(str(src))
    return moved, str(target_dir)


def relocate_to_subfolder(
    files: list[str], subfolder: str, parent_dir: str | Path
) -> tuple[list[str], str]:
    """把本次下载文件移动到 parent_dir/<子文件夹>/，返回（新路径列表, 目标目录）。"""
    return relocate_to_author(files, subfolder, str(parent_dir))


def read_settings(path: str | None) -> Dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.is_absolute():
        p = app_root() / p
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8-sig"))
