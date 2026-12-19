"""小红书下载 worker。

下载内容：图片 / 视频 / 文案（文案单独落盘为 文案.txt）。
下载模块是单例且有全局状态，放在独立 worker 进程中运行以隔离。
"""
from __future__ import annotations

import argparse
import asyncio
import io
import shutil
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

try:
    from ._common import (
        collect_media_files, emit, error, filter_small_files,
        inject_runtime, log, read_settings, relocate_to_author,
        relocate_to_subfolder, safe_folder_name,
    )
except ImportError:
    from _common import (
        collect_media_files, emit, error, filter_small_files,
        inject_runtime, log, read_settings, relocate_to_author,
        relocate_to_subfolder, safe_folder_name,
    )


def _write_note_text(data: dict, target_dir: Path) -> Path | None:
    """把作品文案（标题 + 描述 + 作者 + 链接）写成 文案.txt。"""
    title = str(data.get("作品标题") or "").strip()
    desc = str(data.get("作品描述") or "").strip()
    author = str(data.get("作者昵称") or "").strip()
    note_id = str(data.get("作品ID") or "").strip()
    link = str(data.get("作品链接") or "").strip()
    tags = str(data.get("作品标签") or "").strip()
    if not (title or desc):
        return None
    target_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "小红书笔记文案",
        "=" * 40,
        f"标题：{title}",
        f"作者：{author}",
        f"作品ID：{note_id}",
        f"链接：{link}",
    ]
    if tags:
        lines.append(f"标签：{tags}")
    lines += ["", "—— 正文 ——", desc, ""]
    path = target_dir / "文案.txt"
    if path.exists():
        i = 2
        while True:
            cand = target_dir / f"文案_{i}.txt"
            if not cand.exists():
                path = cand
                break
            i += 1
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


async def run_download(url: str, cfg: dict, min_size: int = 0) -> None:
    inject_runtime()

    from source import XHS

    cookies = cfg.get("cookies", {})
    options = cfg.get("options", {}).get("xhs", {})
    record = cfg.get("record", {})
    download_root = cfg.get("download_root") or str(Path.home() / "Downloads" / "xhs-dock")
    Path(download_root).mkdir(parents=True, exist_ok=True)
    start_time = time.time()

    def on_progress(info: dict) -> None:
        try:
            total = info.get("total_bytes") or 0
            done = info.get("completed_bytes") or 0
            percent = int(done * 100 / total) if total else 0
        except Exception:
            percent = 0
        emit("progress", percent=percent, state=info.get("state", ""))
        if info.get("filename"):
            log(f"{info.get('state')} {info['filename']}")

    # 独立临时暂存目录：下载完成后统一归档到
    #   download_root/<账号昵称|自定义名称>/[<帖子标题>/]
    # 这样下载根目录不会残留 Download 临时文件夹，单个链接也同样进入子文件夹。
    stage = Path(tempfile.mkdtemp(prefix="xhs-dock-"))
    noise = io.StringIO()
    try:
        with redirect_stdout(noise):
            async with XHS(
                work_path=str(stage),
                folder_name="Download",
                cookie=cookies.get("xhs", ""),
                proxy=cfg.get("proxy") or None,
                proxy_download=bool(cfg.get("proxy")),
                timeout=cfg.get("timeout", 10),
                avg_delay=cfg.get("avg_delay", 2.0),
                image_format=options.get("image_format", "JPEG"),
                image_download=bool(options.get("image_download", True)),
                video_download=bool(options.get("video_download", True)),
                video_cover_download=bool(options.get("video_cover_download", False)),
                live_download=bool(options.get("live_download", False)),
                video_preference=options.get("video_preference", "resolution"),
                folder_mode=False,
                download_record=bool(record.get("download_record", True)),
                record_data=bool(record.get("record_data", False)),
                note_format="",
                language="zh_CN",
                script_server=False,
            ) as xhs:
                result = await xhs.extract(
                    url,
                    download=True,
                    check_record=bool(record.get("download_record", True)),
                    progress_callback=on_progress,
                )
        for line in noise.getvalue().splitlines():
            if line.strip():
                log(line.strip())

        if not result:
            raise RuntimeError("解析失败：未获取到作品数据（检查链接与 Cookie）")
        first = result[0] if isinstance(result, list) else result
        if not isinstance(first, dict):
            first = {}
        if "message" in first and len(first) <= 2:
            emit("result", success=True, title=first["message"], files=[], download_root=download_root)
            return
        if not first.get("作品ID") and not first.get("下载地址"):
            raise RuntimeError("获取数据失败：检查链接是否有效、Cookie 是否正确配置")

        title = str(first.get("作品标题") or first.get("作品描述") or "")[:80]
        files = collect_media_files(stage, start_time)
        files, removed = filter_small_files(files, min_size)
        if removed:
            log(f"按大小筛选，已移除 {removed} 个小于阈值的小文件")

        author = str(first.get("作者昵称") or "").strip()
        if cfg.get("folder_mode", "author") == "author":
            # 按账号昵称；账号缺失时仍归入子文件夹，不落到下载根目录
            sub_name = safe_folder_name(author or "未知作者", "未知作者")
        else:
            sub_name = safe_folder_name(cfg.get("folder_name") or "Download", "Download")

        files, dest_root = relocate_to_author(files, sub_name, download_root)
        actual_root = dest_root
        log(f"已归档到子文件夹：{actual_root}")

        if cfg.get("note_subfolder", True):
            note_name = safe_folder_name(
                title or str(first.get("作品ID") or "").strip(),
                fallback="未命名帖子",
            )[:60]
            files, actual_root = relocate_to_subfolder(files, note_name, actual_root)
            log(f"已按帖子「{note_name}」归档到 {actual_root}")

        if options.get("save_note_text", True):
            txt = _write_note_text(first, Path(actual_root))
            if txt:
                files.append(str(txt))
                log(f"文案已保存：{txt.name}")

        emit("result", success=True, title=title, files=files[-200:], download_root=actual_root)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--platform", default="xhs")
    ap.add_argument("--settings", default="")
    ap.add_argument("--min-size", type=int, default=0)
    args = ap.parse_args()
    try:
        cfg = read_settings(args.settings)
        asyncio.run(run_download(args.url, cfg, args.min_size))
        return 0
    except Exception as exc:
        error(f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
