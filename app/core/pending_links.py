"""退出时保存未完成下载的链接。

关闭软件时把任务表中「未成功完成」的链接写入配置目录的 未完成链接.txt，
下次打开可复制回去重新加入队列。仅本模块负责该文件，不影响其它功能。

判定：状态不是「完成」即视为未完成（等待 / 下载中 / 失败 / 已取消）。
同组内按 URL 去重，保留首次出现及其状态。
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import config_dir

PENDING_FILE = "未完成链接.txt"
DONE_STATUS = "完成"


def pending_links_path() -> Path:
    """未完成链接文件：与配置同目录（%APPDATA%\\xhs-dock-v3）。"""
    return config_dir() / PENDING_FILE


def collect_unfinished(rows: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """从 (状态, URL) 行中筛出未完成链接，按 URL 去重，保序。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for status, url in rows:
        status = (status or "").strip()
        url = (url or "").strip()
        if not url or url in seen:
            continue
        if status == DONE_STATUS:
            continue
        seen.add(url)
        out.append((status or "等待", url))
    return out


def table_rows(table, status_col: int, url_col: int) -> list[tuple[str, str]]:
    """从 QTableWidget 读取 (状态, URL)；供两个标签页共用，避免各自重复实现。"""
    rows: list[tuple[str, str]] = []
    try:
        for r in range(table.rowCount()):
            st = table.item(r, status_col)
            ul = table.item(r, url_col)
            rows.append((
                st.text() if st is not None else "",
                ul.text() if ul is not None else "",
            ))
    except Exception:
        pass
    return rows


def load_pending_links() -> dict[str, list[str]]:
    """读取未完成链接文件，返回 {分组名: [URL, ...]}。文件不存在或解析失败返回 {}。

    解析「【分组】」标题行与「[状态] URL」链接行，兼容普通 URL 行。
    """
    path = pending_links_path()
    if not path.exists():
        return {}
    groups: dict[str, list[str]] = {}
    current = ""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^【(.+?)】", line)
        if m:
            current = m.group(1).strip()
            groups.setdefault(current, [])
            continue
        urls = re.findall(r"https?://[^\s]+", line)
        if not urls:
            continue
        key = current or "未分组"
        bucket = groups.setdefault(key, [])
        for u in urls:
            u = u.rstrip("，,。；;）)")
            if u not in bucket:
                bucket.append(u)
    return {k: v for k, v in groups.items() if v}


def save_pending_links(groups: dict[str, list[tuple[str, str]]]) -> Path | None:
    """按分组写入未完成链接文件；没有任何未完成链接时删除旧文件。

    groups: {分组标题: [(状态, URL), ...]}，例如
      {"小红书下载": [("下载中", "...")], "网页存档": [("等待", "...")]}
    返回写入的文件路径；若无未完成链接则返回 None。
    """
    cleaned = {name: collect_unfinished(rows) for name, rows in groups.items()}
    cleaned = {name: rows for name, rows in cleaned.items() if rows}
    path = pending_links_path()

    if not cleaned:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
        return None

    lines = [
        "xhs-dock 未完成下载链接",
        f"保存时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "重新打开软件后，可复制下面的链接重新加入队列。",
        "",
    ]
    total = 0
    for name, rows in cleaned.items():
        total += len(rows)
        lines.append(f"【{name}】{len(rows)} 条")
        for status, url in rows:
            lines.append(f"[{status}] {url}")
        lines.append("")
    lines.append(f"合计 {total} 条未完成链接。")

    try:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    except OSError:
        return None
    return path
