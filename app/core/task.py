"""任务数据模型。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import List

PLATFORM_XHS = "xhs"              # 小红书笔记（图片/视频/文案）
PLATFORM_WEBARCHIVE = "webarchive"  # 网页存档（HTML/资源/索引）

PLATFORM_LABELS = {
    PLATFORM_XHS: "小红书",
    PLATFORM_WEBARCHIVE: "网页存档",
}

STATUS_WAITING = "等待"
STATUS_RUNNING = "下载中"
STATUS_SUCCESS = "完成"
STATUS_FAILED = "失败"
STATUS_CANCELLED = "已取消"


@dataclass
class Task:
    url: str
    platform: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: str = STATUS_WAITING
    title: str = ""
    message: str = ""
    progress: int = 0
    files: List[str] = field(default_factory=list)
    min_size: int = 0
    download_root: str = ""

    @property
    def platform_label(self) -> str:
        return PLATFORM_LABELS.get(self.platform, self.platform)
