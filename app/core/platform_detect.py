"""小红书链接识别。"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .task import PLATFORM_WEBARCHIVE, PLATFORM_XHS

XHS_HOSTS = ("xiaohongshu.com", "xhslink.com", "xhs.cn")


def detect_platform(url: str) -> str | None:
    """识别链接：小红书返回 xhs；其他 http(s) 链接返回 webarchive（网页存档）。"""
    u = url.strip()
    if not u:
        return None
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    try:
        host = (urlparse(u).hostname or "").lower()
    except Exception:
        return None
    if not host:
        return None
    if any(host == h or host.endswith("." + h) for h in XHS_HOSTS):
        return PLATFORM_XHS
    return PLATFORM_WEBARCHIVE


def split_urls(text: str) -> list[str]:
    """从多行/空白分隔文本中提取 URL 列表。"""
    urls = re.findall(r"https?://[^\s\u4e00-\u9fff]+", text.strip())
    return [u.rstrip("，,。；;）)") for u in urls]
