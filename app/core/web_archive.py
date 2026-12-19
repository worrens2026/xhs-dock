"""网页存档存储层：SQLite 索引 + 全文搜索。

这是 ArchiveBox「搜索 / 存档索引」能力的轻量实现：
- 普通表 archives 保存每条存档的元数据；
- FTS5 虚拟表 archives_fts（trigram 分词，支持中文子串）保存可检索文本；
- search() 同时用 FTS MATCH 与 LIKE 兜底，短词（<3 字）也能命中。

不依赖 Django / abx 全家桶，仅用标准库，体积与现有程序一致。
"""
from __future__ import annotations

import html as _html
import json
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from .config import config_dir, load_config


# ---------------------------------------------------------------- paths
def archive_root(cfg: dict | None = None) -> Path:
    """网页存档根目录：优先用配置项 archive_root，否则在下载根目录下建「网页存档」。"""
    cfg = cfg or load_config()
    root = cfg.get("archive_root")
    if root:
        return Path(root).expanduser()
    return (Path(cfg["download_root"]).expanduser() / "网页存档")


def index_path() -> Path:
    """索引库放在用户配置目录，避免打包目录只读或升级时被清掉。"""
    return config_dir() / "web_archive.sqlite3"


# ---------------------------------------------------------------- schema
def init_index() -> sqlite3.Connection:
    p = index_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    con.execute(
        """CREATE TABLE IF NOT EXISTS archives (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '',
            domain TEXT NOT NULL DEFAULT '',
            folder TEXT NOT NULL DEFAULT '',
            html_path TEXT NOT NULL DEFAULT '',
            file_path TEXT NOT NULL DEFAULT '',
            size INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )"""
    )
    # 兼容旧库：缺 content 列时补上
    cols = {r[1] for r in con.execute("PRAGMA table_info(archives)").fetchall()}
    if "content" not in cols:
        con.execute("ALTER TABLE archives ADD COLUMN content TEXT NOT NULL DEFAULT ''")
    try:
        con.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS archives_fts "
            "USING fts5(title, url, summary, content, tokenize='trigram')"
        )
    except sqlite3.Error:
        # 极老 SQLite 无 trigram 时退化为 unicode61
        try:
            con.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS archives_fts "
                "USING fts5(title, url, summary, content)"
            )
        except sqlite3.Error:
            pass
    con.commit()
    return con


# ---------------------------------------------------------------- write
def add_record(con: sqlite3.Connection, rec: dict[str, Any]) -> int:
    cur = con.execute(
        """INSERT INTO archives
           (url,title,summary,content,domain,folder,html_path,file_path,size,created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            rec.get("url", ""),
            rec.get("title", ""),
            rec.get("summary", ""),
            rec.get("content", ""),
            rec.get("domain", ""),
            rec.get("folder", ""),
            rec.get("html_path", ""),
            rec.get("file_path", ""),
            int(rec.get("size", 0) or 0),
            rec.get("created_at") or _now(),
        ),
    )
    rid = int(cur.lastrowid)
    try:
        con.execute(
            "INSERT INTO archives_fts(rowid,title,url,summary,content) VALUES (?,?,?,?,?)",
            (
                rid,
                rec.get("title", ""),
                rec.get("url", ""),
                rec.get("summary", ""),
                rec.get("content", ""),
            ),
        )
    except sqlite3.Error:
        pass
    con.commit()
    return rid


def delete_record(record_id: int, remove_files: bool = True) -> bool:
    con = init_index()
    row = con.execute("SELECT folder,html_path,file_path FROM archives WHERE id=?", (record_id,)).fetchone()
    if not row:
        con.close()
        return False
    con.execute("DELETE FROM archives WHERE id=?", (record_id,))
    try:
        con.execute("DELETE FROM archives_fts WHERE rowid=?", (record_id,))
    except sqlite3.Error:
        pass
    con.commit()
    con.close()
    if remove_files and row[0]:
        import shutil
        folder = Path(row[0])
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
    return True


def clear_all(remove_files: bool = True) -> int:
    con = init_index()
    n = int(con.execute("SELECT COUNT(*) FROM archives").fetchone()[0])
    folders = [r[0] for r in con.execute("SELECT folder FROM archives").fetchall()]
    con.execute("DELETE FROM archives")
    try:
        con.execute("DELETE FROM archives_fts")
    except sqlite3.Error:
        pass
    con.commit()
    con.close()
    if remove_files:
        import shutil
        for f in folders:
            if f:
                shutil.rmtree(f, ignore_errors=True)
    return n


# ---------------------------------------------------------------- search
def search(query: str, limit: int = 100) -> list[dict[str, Any]]:
    """全文搜索：FTS5 MATCH（>=3 字）+ LIKE 兜底（短词/精确片段），按时间倒序。"""
    con = init_index()
    con.row_factory = sqlite3.Row
    q = (query or "").strip()
    try:
        if not q:
            rows = con.execute(
                "SELECT * FROM archives ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        found: dict[int, dict] = {}
        # LIKE：对任意长度（含 1-2 字中文）都能命中标题/网址/摘要/正文/域名
        for r in con.execute(
            """SELECT * FROM archives
               WHERE title LIKE ? ESCAPE '\\' OR url LIKE ? ESCAPE '\\'
                  OR summary LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\'
                  OR domain LIKE ? ESCAPE '\\'
               ORDER BY created_at DESC LIMIT ?""",
            (like, like, like, like, like, limit),
        ).fetchall():
            found[int(r["id"])] = dict(r)
        # FTS5：>=3 字时做真正的全文匹配（含正文），trigram 支持中文子串
        if len(q) >= 3:
            try:
                for r in con.execute(
                    """SELECT a.* FROM archives_fts f
                       JOIN archives a ON a.id = f.rowid
                       WHERE archives_fts MATCH ?
                       ORDER BY a.created_at DESC LIMIT ?""",
                    (q, limit),
                ).fetchall():
                    found[int(r["id"])] = dict(r)
            except sqlite3.Error:
                pass
        result = sorted(found.values(), key=lambda d: d.get("created_at", ""), reverse=True)
        return result[:limit]
    finally:
        con.close()


def stats() -> dict[str, Any]:
    con = init_index()
    row = con.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS s FROM archives"
    ).fetchone()
    con.close()
    return {"count": int(row[0]), "size": int(row[1])}


# ---------------------------------------------------------------- element types
# 网页可下载元素分类：key -> (显示名, 常见扩展名)。顺序即界面展示顺序。
ARCHIVE_ELEMENTS: dict[str, tuple[str, set[str]]] = {
    "image": ("图片", {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico",
                       ".bmp", ".avif", ".tif", ".tiff", ".heic", ".apng"}),
    "video": ("视频", {".mp4", ".webm", ".mov", ".m4v", ".avi", ".mkv", ".flv",
                       ".wmv", ".ogv", ".mpg", ".mpeg", ".3gp"}),
    "audio": ("音乐", {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".oga",
                       ".opus", ".wma", ".aiff", ".mid", ".midi"}),
    "pdf": ("PDF", {".pdf"}),
    "word": ("Word", {".doc", ".docx", ".dot", ".dotx", ".docm", ".dotm", ".wps"}),
    "other": ("其它", set()),  # 兜底：css/js/压缩包/表格/演示文稿等
}

ELEMENT_ORDER = list(ARCHIVE_ELEMENTS)


def default_archive_elements() -> dict[str, bool]:
    """默认勾选：图片、视频、音乐、PDF、Word；其它（css/js 等）默认关闭。"""
    return {k: (k != "other") for k in ELEMENT_ORDER}


def element_of(url: str, tag_hint: str = "") -> str:
    """按 URL 扩展名优先、HTML 标签次之判断资源属于哪一类。

    兼容 CDN 后缀参数（如百度图片 xxx.jpeg@f_auto?token=…）：取扩展名时先去掉 @ 之后的部分。
    """
    name = ""
    try:
        path = urlparse(url).path.lower().split("?", 1)[0]
        name = path.rsplit("/", 1)[-1].split("@", 1)[0]
    except Exception:
        name = ""
    ext = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    for key, (_label, exts) in ARCHIVE_ELEMENTS.items():
        if key != "other" and ext in exts:
            return key
    hint = (tag_hint or "").lower()
    if hint in {"img", "image", "picture"}:
        return "image"
    if hint == "video":
        return "video"
    if hint == "audio":
        return "audio"
    return "other"


def _srcset_urls(value: str) -> list[str]:
    """拆分 srcset：'a.jpg 1x, b.jpg 2x' -> ['a.jpg', 'b.jpg']。"""
    out: list[str] = []
    for part in (value or "").split(","):
        token = part.strip().split(" ", 1)[0].strip()
        if token:
            out.append(token)
    return out


# 页面源码（含脚本 / JSON）中出现的图片地址；兼容协议相对地址与 @f_auto 这类 CDN 后缀
_IMG_URL_RE = re.compile(
    r'(?:https?:)?//[^\s"\'<>()\\]+?\.(?:jpe?g|png|gif|webp|bmp|avif|svg|tiff?|heic)'
    r'(?:@[A-Za-z0-9_]+)?(?:\?[^\s"\'<>()\\]*)?',
    re.I,
)


def extract_resource_urls(raw_html: str, final_url: str) -> list[dict[str, str]]:
    """从 HTML 提取全部候选资源，返回 [{'url': 绝对URL, 'kind': 类型}]，按出现顺序去重。

    覆盖 img（含懒加载 data-* 属性）/source/video/audio/a/embed/object/meta og:image，
    style 背景图，以及脚本/JSON 中直接出现的图片地址；lxml 不可用时用正则兜底。
    """
    found: list[tuple[str, str]] = []  # (原始 URL, 标签提示)

    def add(value: str, hint: str) -> None:
        value = _html.unescape((value or "").strip()).strip("\"'").strip()
        if not value or value.lower().startswith(("data:", "javascript:", "#", "mailto:", "blob:")):
            return
        if any(c in value for c in ("{", "}", "{{")):  # 模板占位符，跳过
            return
        parts = _srcset_urls(value) if (" " in value or "," in value) else [value]
        for token in parts:
            token = token.strip().strip("\"'")
            if token:
                found.append((token, hint))

    try:
        from lxml import html as LH
        doc = LH.fromstring(raw_html)
        for el in doc.iter():
            tag = getattr(el, "tag", None)
            if not isinstance(tag, str):
                continue
            tag = tag.lower()
            parent_tag = getattr(el.getparent(), "tag", "") or ""
            parent_tag = parent_tag.lower() if isinstance(parent_tag, str) else ""
            if tag in {"img", "source", "input"}:
                hint = "image"
                if parent_tag in {"video", "audio"}:
                    hint = parent_tag
                for attr in (
                    "src", "data-src", "data-original", "data-original-src",
                    "data-lazy-src", "data-lazyload", "data-echo", "data-url",
                    "data-img", "data-image", "data-backsrc", "srcset", "data-srcset",
                ):
                    add(el.get(attr, ""), hint)
            elif tag in {"video", "audio"}:
                for attr in ("src", "poster", "data-src", "data-original"):
                    add(el.get(attr, ""), tag)
            elif tag == "a":
                for attr in ("href", "data-href"):
                    add(el.get(attr, ""), "")
            elif tag in {"embed", "object", "iframe"}:
                for attr in ("src", "data"):
                    add(el.get(attr, ""), "")
            elif tag == "link":
                rel = (el.get("rel", "") or "").lower()
                if any(x in rel for x in ("stylesheet", "icon", "preload", "manifest", "image_src")):
                    add(el.get("href", ""), "")
            elif tag == "script":
                add(el.get("src", ""), "")
            # 内联样式 background-image
            style = el.get("style") if hasattr(el, "get") else ""
            if style and "url(" in style.lower():
                for m in re.findall(r"url\(\s*([^)]+?)\s*\)", style, re.I):
                    add(m, "")
        # OpenGraph / Twitter 卡片主图、image_src
        for v in doc.xpath(
            '//meta[@property="og:image" or @name="og:image" '
            'or @name="twitter:image" or @property="twitter:image"]/@content'
        ):
            add(v, "image")
        for v in doc.xpath('//link[@rel="image_src"]/@href'):
            add(v, "image")
    except Exception:
        # 正则兜底：覆盖常见媒体/链接标签
        pattern = re.compile(
            r'<(img|video|audio|source|a|embed|object)[^>]*?'
            r'(?:src|href|data|poster|srcset|data-src|data-original)\s*=\s*["\']([^"\']+)["\']',
            re.I,
        )
        for tag, value in pattern.findall(raw_html):
            add(value, tag.lower())

    # 脚本 / JSON / noscript 中出现的图片地址（含协议相对地址与 \/ 转义）
    flat = raw_html.replace("\\/", "/")
    for m in _IMG_URL_RE.findall(flat):
        add(m, "image")

    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for src, hint in found:
        full = urljoin(final_url, src)
        if full in seen:
            continue
        seen.add(full)
        out.append({"url": full, "kind": element_of(full, hint)})
    return out


# ---------------------------------------------------------------- helpers
def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def domain_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def extract_text(raw_html: str) -> tuple[str, str, str]:
    """从 HTML 提取 (标题, 摘要/meta描述, 正文文本)。用 lxml，缺失时正则兜底。"""
    title, desc, text = "", "", ""
    try:
        from lxml import html as LH
        doc = LH.fromstring(raw_html)
        t = doc.xpath("//title/text()")
        if t:
            title = t[0].strip()
        d = doc.xpath('//meta[@name="description"]/@content | //meta[@property="og:description"]/@content')
        if d:
            desc = d[0].strip()
        for bad in doc.xpath("//script | //style | //noscript | //svg"):
            bad.getparent().remove(bad)
        text = " ".join(x.strip() for x in doc.xpath("//body//text()") if x.strip())
    except Exception:
        m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
        if m:
            title = _html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        text = _html.unescape(re.sub(r"<[^>]+>", " ", raw_html))
        text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"[ \t]+", " ", text)[:200000]
    return title, (desc or "")[:500], text
