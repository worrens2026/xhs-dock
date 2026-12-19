"""网页存档 worker：把任意网页抓取到本地并建立全文索引。

目录结构与小红书下载一致（保留网页标题作为子文件夹）：
    <网页存档目录>/<网页标题>/
        <勾选类型的资源文件...>     # 图片/视频/音乐/PDF/Word/其它，直接平铺
        文稿.txt                    # 标题、网址、抓取时间与正文
        index.html                  # 页面快照（双击搜索结果用浏览器打开）
        meta.json                   # 索引元数据

只下载元素勾选中勾选的类型 + 文稿；未勾选的类型不下载。
沿用现有 JSON 行协议（status/log/progress/result/error）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

try:
    from ._common import emit, error, read_settings, log
except ImportError:  # 直接脚本运行
    from app.workers._common import emit, error, read_settings, log

# 保证能 import app.core.*
_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.core.web_archive import (  # noqa: E402
    ARCHIVE_ELEMENTS, ELEMENT_ORDER, add_record, archive_root, default_archive_elements,
    domain_of, extract_resource_urls, extract_text, init_index,
)

MAX_RESOURCES = 300         # 单页最多下载资源数
RESOURCE_TIMEOUT = 20
PAGE_TIMEOUT = 30

# 按服务器返回的 Content-Type 决定真实扩展名（如百度图片 CDN 返回 webp，URL 却以 .jpeg@f_auto 结尾）
CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/pjpeg": ".jpg",
    "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp",
    "image/svg+xml": ".svg", "image/bmp": ".bmp", "image/x-ms-bmp": ".bmp",
    "image/avif": ".avif", "image/x-icon": ".ico", "image/vnd.microsoft.icon": ".ico",
    "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov",
    "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/wav": ".wav",
    "audio/x-wav": ".wav", "audio/ogg": ".ogg", "audio/flac": ".flac",
    "application/pdf": ".pdf",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}


def _enabled_elements(settings: dict) -> set[str]:
    """读取勾选的资源类型；配置缺失/全空时按默认（图片/视频/音乐/PDF/Word）。"""
    defaults = default_archive_elements()
    fallback = {k for k, v in defaults.items() if v}
    raw = settings.get("archive_elements") or {}
    if not isinstance(raw, dict):
        return fallback
    enabled = {k for k in ELEMENT_ORDER if bool(raw.get(k, defaults.get(k, False)))}
    return enabled or fallback


def _safe_name(name: str, fallback: str = "网页") -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:80] or fallback


# ---- 反爬与动态页面兼容 ----
_CHALLENGE_ARG1_RE = re.compile(r"arg1\s*=\s*['\"]([0-9A-Fa-f]{16,})['\"]")
_BOT_UA = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
# 阿里云 WAF acw_sc__v2 挑战：arg1 -> unsbox -> hexXor 固定密钥得到 Cookie
_ACW_POS = [
    0xF, 0x23, 0x1D, 0x18, 0x21, 0x10, 0x1, 0x26, 0xA, 0x9, 0x13, 0x1F, 0x28, 0x1B,
    0x16, 0x17, 0x19, 0xD, 0x6, 0xB, 0x27, 0x12, 0x14, 0x8, 0xE, 0x15, 0x20, 0x1A,
    0x2, 0x1E, 0x7, 0x4, 0x11, 0x5, 0x3, 0x1C, 0x22, 0x25, 0xC, 0x24,
]
_ACW_KEY = "3000176000856006061501533003690027800375"
# 模板占位图（文章真实图片由接口/懒加载替换后才出现），下载时跳过
_PLACEHOLDER_MARKERS = ("/resource/default.png", "/asset/image/default/")
# 羊城派文章正文由 getArticleContent 接口动态填充，HTML 里是占位图
_YCPAI_CONTENT_API = (
    "https://6nis.ycwb.com/app_if/getArticleContent"
    "?articleId={article_id}&page=0&showStatusType=1&siteId=2&appID=1&siteid=2"
)


def _acw_sc_v2(arg1: str) -> str:
    """由挑战脚本中的 arg1 计算 acw_sc__v2 Cookie 值。"""
    arr = [""] * len(_ACW_POS)
    for i, ch in enumerate(arg1):
        for j, pos in enumerate(_ACW_POS):
            if pos == i + 1:
                arr[j] = ch
    s1 = "".join(arr)
    out = []
    for i in range(0, min(len(s1), len(_ACW_KEY)), 2):
        out.append("{:02x}".format(int(s1[i:i + 2], 16) ^ int(_ACW_KEY[i:i + 2], 16)))
    return "".join(out)


def _looks_challenge(html: str) -> bool:
    """判断返回的是否为反爬 JS 挑战页（内容少、无正文标题、只含校验脚本）。"""
    if not html:
        return True
    text = html[:3000]
    compact = text.replace(" ", "")
    marker = "arg1=" in compact or "acw_sc__v2" in text
    if not marker:
        return False
    if len(html) < 6000:
        return True
    return len(html) < 15000 and "<title" not in html.lower()


def _http_request(url: str, settings: dict, headers: dict | None = None,
                  cookies: dict | None = None):
    from curl_cffi.requests import get as http_get
    kwargs = dict(
        impersonate="chrome",
        timeout=PAGE_TIMEOUT,
        verify=False,
        allow_redirects=True,
    )
    proxy = (settings.get("proxy") or "").strip()
    if proxy:
        kwargs["proxies"] = {"http": proxy, "https": proxy}
    if headers:
        kwargs["headers"] = headers
    if cookies:
        kwargs["cookies"] = cookies
    return http_get(url, **kwargs)


def _enrich_ycpai(final_url: str, raw_html: str, settings: dict) -> str:
    """羊城派（ycpai.ycwb.com）正文/图片由接口异步注入：取回接口内容替换占位正文。

    仅在该站点命中；接口失败时原样返回，不影响其他网页。
    """
    host = (urlparse(final_url).hostname or "").lower()
    if "ycwb.com" not in host:
        return raw_html
    m = re.search(r"/content/[^/]+/content_(\d+)\.html", urlparse(final_url).path or "")
    if not m:
        return raw_html
    article_id = m.group(1)
    try:
        resp = _http_request(_YCPAI_CONTENT_API.format(article_id=article_id), settings)
        data = resp.json()
    except Exception:
        return raw_html
    if not isinstance(data, dict):
        return raw_html
    content = str(data.get("content") or "")
    if not content.strip():
        return raw_html

    # 1) 逐张图片占位符替换为 <img>；2) 整个图片组占位符替换
    for group in data.get("images") or []:
        if not isinstance(group, dict):
            continue
        for img in group.get("imagearray") or []:
            ref = str(img.get("ref") or "")
            url = str(img.get("imageUrl") or "")
            if ref and url:
                content = content.replace(ref, f'<img src="{url}">')
        g_ref = str(group.get("ref") or "")
        arr = group.get("imagearray") or []
        if g_ref and arr:
            tags = "".join(f'<img src="{i.get("imageUrl")}">' for i in arr if i.get("imageUrl"))
            content = content.replace(g_ref, tags)
    # 视频占位符替换为 <video>（供「视频」元素勾选时下载）
    for group in data.get("videos") or []:
        if not isinstance(group, dict):
            continue
        arr = group.get("videoarray") or []
        for video in arr:
            ref = str(video.get("ref") or "")
            vurl = str(video.get("videoUrl") or video.get("videoUrlWeb") or "")
            if ref and vurl:
                content = content.replace(ref, f'<video src="{vurl}"></video>')
        g_ref = str(group.get("ref") or "")
        if g_ref and arr:
            tags = "".join(
                f'<video src="{v.get("videoUrl") or v.get("videoUrlWeb")}"></video>'
                for v in arr if (v.get("videoUrl") or v.get("videoUrlWeb"))
            )
            content = content.replace(g_ref, tags)

    block = f'<div class="DetailContent xhs-dock-api-content">{content}</div>'
    # 替换原 HTML 里的占位正文（DetailContent 到 to-bottom-target 之前）
    new_html, n = re.subn(
        r'<div class="DetailContent[^"]*">.*?(?=<div class="to-bottom-target")',
        block,
        raw_html,
        count=1,
        flags=re.S | re.I,
    )
    if n == 0:
        if "</body>" in raw_html.lower():
            i = raw_html.lower().rfind("</body>")
            new_html = raw_html[:i] + block + raw_html[i:]
        else:
            new_html = raw_html + block
    return new_html


def _fetch(url: str, settings: dict) -> tuple[str, str]:
    """抓取页面，返回 (最终URL, HTML文本)。

    依次处理：普通请求 → 阿里云 WAF 挑战页（计算 acw_sc__v2 Cookie 重试）
    → 搜索引擎 UA 兜底 → 羊城派动态正文接口补全。
    """
    resp = _http_request(url, settings)
    final_url, html = str(resp.url), resp.text

    if _looks_challenge(html):
        m = _CHALLENGE_ARG1_RE.search(html)
        if m:
            try:
                cookie_val = _acw_sc_v2(m.group(1))
                resp2 = _http_request(url, settings, cookies={"acw_sc__v2": cookie_val})
                if resp2.status_code < 400 and not _looks_challenge(resp2.text):
                    final_url, html = str(resp2.url), resp2.text
            except Exception:
                pass

    if _looks_challenge(html) or len(html) < 500:
        # 搜索引擎 UA 兜底（很多站点的反爬脚本对爬虫 UA 放行）
        try:
            resp3 = _http_request(url, settings, headers={"User-Agent": _BOT_UA})
            if resp3.status_code < 400 and len(resp3.text) > len(html) and not _looks_challenge(resp3.text):
                final_url, html = str(resp3.url), resp3.text
        except Exception:
            pass

    if _looks_challenge(html):
        raise RuntimeError("页面被网站反爬脚本拦截，无法获取正文")

    html = _enrich_ycpai(final_url, html, settings)
    return final_url, html


def _url_ext(url: str) -> str:
    """从 URL 路径取扩展名；去掉 ?query 与 @f_auto 之类 CDN 后缀。"""
    try:
        name = urlparse(url).path.rsplit("/", 1)[-1]
    except Exception:
        return ""
    name = name.split("@", 1)[0]
    m = re.search(r"\.([A-Za-z0-9]{1,5})$", name)
    return ("." + m.group(1).lower()) if m else ""


def _pick_ext(kind: str, url: str, content_type: str) -> str:
    """优先按 Content-Type 定扩展名，其次按 URL 扩展名；保证得到合法可打开的后缀。"""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype in CONTENT_TYPE_EXT:
        return CONTENT_TYPE_EXT[ctype]
    uext = _url_ext(url)
    allowed = ARCHIVE_ELEMENTS.get(kind, ("", set()))[1]
    if uext and uext in allowed:
        return uext
    if uext and uext not in {".php", ".asp", ".aspx", ".html", ".htm", ".jsp"}:
        return uext
    return ".bin"


def _orig_stem(url: str) -> str:
    """取 URL 文件名（不含扩展名/@后缀）作为可读文件名主干。"""
    try:
        name = urlparse(url).path.rsplit("/", 1)[-1]
    except Exception:
        name = ""
    name = name.split("@", 1)[0]
    if "." in name:
        name = name.rsplit(".", 1)[0]
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return stem[:48]


def _save_resources(
    raw_html: str, final_url: str, folder: Path, settings: dict, min_size: int = 0
) -> tuple[list[str], dict[str, int], dict[str, int]]:
    """按勾选类型下载页面资源，直接保存到网页标题文件夹，返回 (文件列表, 成功数, 跳过数)。

    只下载在「元素选择」中勾选的类型：图片 / 视频 / 音乐 / PDF / Word / 其它。
    min_size > 0 时，文件小于阈值的不保存（与小红书下载的大小筛选一致）。
    """
    saved: list[str] = []
    ok: dict[str, int] = {k: 0 for k in ELEMENT_ORDER}
    skipped: dict[str, int] = {k: 0 for k in ELEMENT_ORDER}
    enabled = _enabled_elements(settings)
    candidates = extract_resource_urls(raw_html, final_url)
    log(f"页面识别到 {len(candidates)} 个资源候选，启用类型：{'、'.join(ARCHIVE_ELEMENTS[k][0] for k in ELEMENT_ORDER if k in enabled)}")
    proxy = (settings.get("proxy") or "").strip()
    small_skipped = 0

    for item in candidates:
        if len(saved) >= MAX_RESOURCES:
            log(f"已达到单页资源上限 {MAX_RESOURCES}，停止下载", "warn")
            break
        kind = item["kind"]
        if kind not in enabled:
            skipped[kind] += 1
            continue
        full = item["url"]
        if any(mark in full.lower() for mark in _PLACEHOLDER_MARKERS):
            continue  # 模板占位图不是真实图片，跳过
        try:
            from curl_cffi.requests import get as http_get
            kwargs = dict(
                impersonate="chrome",
                timeout=RESOURCE_TIMEOUT,
                verify=False,
                headers={"Referer": final_url},   # 带上来源页，避免图片防盗链拒绝
            )
            if proxy:
                kwargs["proxies"] = {"http": proxy, "https": proxy}
            r = http_get(full, **kwargs)
            if r.status_code >= 400 or not r.content:
                skipped[kind] += 1
                continue
            ctype_raw = r.headers.get("content-type") or ""
            ctype = ctype_raw.split(";", 1)[0].strip().lower()
            # 资源类型要求的是媒体/文档，却返回 HTML（防盗链/404 页面）→ 跳过
            if ctype in {"text/html", "application/xhtml+xml"} and kind != "other":
                skipped[kind] += 1
                continue
            if min_size > 0 and len(r.content) < min_size:
                small_skipped += 1
                skipped[kind] += 1
                continue
            ext = _pick_ext(kind, full, ctype_raw)
            digest = hashlib.md5(full.encode("utf-8")).hexdigest()[:6]
            stem = _orig_stem(full)
            if not stem or stem.isdigit():
                stem = hashlib.md5(full.encode("utf-8")).hexdigest()[:12]
            out = folder / f"{stem}_{digest}{ext}"
            folder.mkdir(parents=True, exist_ok=True)
            out.write_bytes(r.content)
            if str(out) not in saved:
                saved.append(str(out))
            ok[kind] += 1
        except Exception:
            skipped[kind] += 1
            continue
    if small_skipped:
        log(f"按大小筛选，已跳过 {small_skipped} 个小于阈值的文件")
    summary = "，".join(f"{ARCHIVE_ELEMENTS[k][0]} {ok[k]}" for k in ELEMENT_ORDER if ok[k])
    log(f"资源下载完成：{summary or '无'}" + (f"（跳过 {sum(skipped.values())} 个）" if skipped else ""))
    return saved, ok, skipped


def archive(url: str, settings: dict, min_size: int = 0) -> dict:
    started = time.time()
    emit("status", stage="抓取页面")
    log(f"开始存档：{url}")
    final_url, raw_html = _fetch(url, settings)
    if not raw_html or len(raw_html) < 200:
        raise RuntimeError("页面内容为空或过小，可能无法访问")

    emit("progress", percent=25)
    emit("status", stage="解析正文")
    title, desc, text = extract_text(raw_html)
    if not title:
        title = final_url.split("//")[-1][:60]
    domain = domain_of(final_url)
    summary = desc or (text[:200] if text else "")

    # 与小红书下载一致的归档方式：网页标题直接作为子文件夹
    root = archive_root(settings)
    root.mkdir(parents=True, exist_ok=True)
    base = _safe_name(title, "网页")
    folder = root / base
    # 同名但不同网址：追加序号避免覆盖前一条存档
    if folder.exists() and (folder / "meta.json").exists():
        try:
            old = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            old_url = str(old.get("url") or "")
            if old_url and old_url != final_url:
                i = 2
                while (root / f"{base}_{i}").exists():
                    i += 1
                folder = root / f"{base}_{i}"
        except Exception:
            pass
    folder.mkdir(parents=True, exist_ok=True)

    html_path = folder / "index.html"
    html_path.write_text(raw_html, encoding="utf-8", errors="replace")
    txt_path = folder / "文稿.txt"
    txt_path.write_text(
        f"标题：{title}\n网址：{final_url}\n抓取时间：{datetime.now()}\n\n{text}",
        encoding="utf-8",
        errors="replace",
    )

    emit("progress", percent=55)
    emit("status", stage="保存资源")
    resources, resource_ok, resource_skipped = _save_resources(
        raw_html, final_url, folder, settings, min_size=min_size
    )
    log(f"已保存 {len(resources)} 个页面资源到：{folder}")

    emit("progress", percent=80)
    emit("status", stage="写入索引")
    enabled = _enabled_elements(settings)
    meta = {
        "title": title,
        "url": final_url,
        "source_url": url,
        "domain": domain,
        "description": desc,
        "crawled_at": datetime.now().isoformat(timespec="seconds"),
        "folder": str(folder),
        "resources": len(resources),
        "files": [Path(p).name for p in resources],
        "elements_downloaded": {ARCHIVE_ELEMENTS[k][0]: v for k, v in resource_ok.items() if v},
        "elements_enabled": [ARCHIVE_ELEMENTS[k][0] for k in ELEMENT_ORDER if k in enabled],
    }
    (folder / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    con = init_index()
    size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    rid = add_record(con, {
        "url": final_url,
        "title": title,
        "summary": summary,
        "domain": domain,
        "folder": str(folder),
        "html_path": str(html_path),
        "file_path": str(folder),
        "size": size,
        "content": text,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    con.close()
    emit("progress", percent=100)
    log(f"存档完成，用时 {time.time() - started:.1f}s，索引 #{rid}")
    return {
        "title": title,
        "folder": str(folder),
        "html_path": str(html_path),
        "txt_path": str(txt_path),
        "domain": domain,
        "size": size,
        "files": resources + [str(txt_path), str(html_path)],
        "root": str(root),
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="网页存档 worker")
    p.add_argument("--url", required=True)
    p.add_argument("--settings", default="")
    p.add_argument("--min-size", type=int, default=0)
    p.add_argument("--platform", default="webarchive")
    return p


def main() -> int:
    args = _build_parser().parse_args()
    settings = read_settings(args.settings)
    if not settings.get("download_root"):
        from app.core.config import load_config
        settings = load_config()
    emit("status", stage="准备")
    try:
        result = archive(args.url, settings, args.min_size)
        emit("result", title=result["title"], download_root=result["folder"],
             files=result.get("files", []),
             archive_root=result.get("root") or str(archive_root(settings)))
        return 0
    except Exception as exc:
        error(f"存档失败：{exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
