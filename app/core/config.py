"""配置读写：JSON 配置存放于用户目录。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict


APP_NAME = "xhs-dock-v3"

# 下载内容大小筛选（字节）；小于阈值的本次下载文件会被移除/跳过。
# 小红书下载与网页存档共用同一套选项。
SIZE_FILTERS = {
    "不限大小": 0,
    ">100K": 100 * 1024,
    ">1000K": 1000 * 1024,
    ">10M": 10 * 1024 * 1024,
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "download_root": str(Path.home() / "Downloads" / "xhs-dock"),
    # 网页存档根目录；留空则在 download_root 下建「网页存档」子目录
    "archive_root": "",
    # 网页存档时要下载的元素类型（可多选）；未勾选的类型不下载
    "archive_elements": {
        "image": True, "video": True, "audio": True,
        "pdf": True, "word": True, "other": False,
    },
    # 子文件夹命名：custom=使用 folder_name；author=按小红书账号昵称
    "folder_mode": "author",
    "folder_name": "Download",
    # 一级目录下再按帖子标题建立二级目录，同一帖子的图片/视频/文案放一起
    "note_subfolder": True,
    "cookies": {"xhs": ""},
    "proxy": "",
    "options": {
        "xhs": {
            "image_format": "JPEG",
            "video_download": True,
            "image_download": True,
            "live_download": False,
            "video_cover_download": False,
            "video_preference": "resolution",
            "save_note_text": True,   # 文案内容保存为 .txt
        },
    },
    "record": {"download_record": True, "record_data": False},
    "disclaimer_accepted": False,
    "avg_delay": 2.0,
}


def config_dir() -> Path:
    """Windows: %APPDATA%/xhs-dock-v3；其他: ~/.config/xhs-dock-v3。"""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    d = base / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return config_dir() / "config.json"


def resource_path(relative: str) -> Path:
    """定位随程序分发的应用资源（开发态与打包态兼容）。"""
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parents[2]
    p = base / relative
    if not p.exists() and getattr(sys, "_MEIPASS", None):
        p = Path(sys._MEIPASS) / relative
    return p


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    p = config_path()
    if not p.exists():
        save_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        return _deep_merge(DEFAULT_CONFIG, data)
    except Exception:
        return dict(DEFAULT_CONFIG)


def save_config(cfg: Dict[str, Any]) -> None:
    p = config_path()
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def runtime_root() -> Path:
    """返回内置运行模块目录（开发态与打包态兼容）。"""
    here = Path(__file__).resolve()
    root = here.parent.parent.parent
    r = root / "runtime" / "core"
    if r.is_dir():
        return r
    import sys
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    for cand in [base] + list(base.parents)[:3]:
        r = cand / "runtime" / "core"
        if r.is_dir():
            return r
    return base / "runtime" / "core"
