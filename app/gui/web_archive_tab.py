"""网页存档标签页：URL 存档 + 本地全文搜索（ArchiveBox 搜索/下载能力）。

布局：
  上半：URL 输入 + 加入存档；存档任务列表（复用 WorkerManager）
  中部：搜索框 + 结果表格（双击打开本地存档）
  底部：运行日志 + 打开存档目录 / 清空结果
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from ..core.config import SIZE_FILTERS, config_path, load_config, save_config
from ..core.local_open import open_folder
from ..core.pending_links import table_rows
from ..core.platform_detect import detect_platform, split_urls
from ..core.task import (
    PLATFORM_WEBARCHIVE, STATUS_CANCELLED, STATUS_FAILED, STATUS_RUNNING,
    STATUS_SUCCESS, STATUS_WAITING, Task,
)
from ..core.worker_manager import WorkerManager
from ..core import web_archive
from ..core.web_archive import ARCHIVE_ELEMENTS, ELEMENT_ORDER, default_archive_elements
from .theme import PRIMARY_DARK, card_header

STATUS_COLORS = {
    STATUS_WAITING: "#F5A623", STATUS_RUNNING: "#2F6FED",
    STATUS_SUCCESS: "#00A878", STATUS_FAILED: "#E8574F", STATUS_CANCELLED: "#8C93A0",
}


def _human_size(n: int) -> str:
    n = int(n or 0)
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def resolve_archive_dir(cfg: dict, last_dir: str = "") -> Path:
    """「打开存档目录」打开网页标题子文件夹，而不是存档根目录。"""
    root = web_archive.archive_root(cfg)
    if last_dir:
        p = Path(last_dir).expanduser()
        if p.is_dir():
            return p
    if root.is_dir():
        subs = [p for p in root.iterdir() if p.is_dir()]
        if subs:
            try:
                return max(subs, key=lambda p: p.stat().st_mtime)
            except OSError:
                pass
    return root


class WebArchiveTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cfg = load_config()
        self.manager = WorkerManager(self)
        self.manager.task_updated.connect(self.on_task_updated)
        self.manager.log_message.connect(self.on_log)
        self.manager.all_finished.connect(self.on_all_finished)
        self._rows: dict[str, int] = {}
        self._build_ui()
        self.refresh_search()

    # ---------- UI ----------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        # 存档输入（卡片）
        in_card = QFrame()
        in_card.setObjectName("card")
        ic_l = QVBoxLayout(in_card)
        ic_l.setContentsMargins(16, 14, 16, 14)
        ic_l.setSpacing(10)
        ic_l.addWidget(card_header("新建存档任务"))

        inp = QHBoxLayout()
        self.size_combo = QComboBox()
        self.size_combo.addItems(list(SIZE_FILTERS))
        self.size_combo.setToolTip("只保留大于该大小的资源文件，小于阈值的本次下载文件会被移除")
        self.url_edit = QTextEdit()
        self.url_edit.setPlaceholderText("粘贴要存档的网页链接，多条请换行（任意 http/https 网页）")
        self.url_edit.setMaximumHeight(64)
        self.add_btn = QPushButton("加入存档")
        self.add_btn.setObjectName("primary")
        self.add_btn.clicked.connect(self.on_add)
        inp.setSpacing(10)
        inp.addWidget(QLabel("大小："))
        inp.addWidget(self.size_combo)
        inp.addWidget(self.url_edit, 1)
        inp.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignBottom)
        ic_l.addLayout(inp)

        # 元素选择（可多选）：只下载勾选类型的资源
        el = QHBoxLayout()
        el.addWidget(QLabel("下载元素："))
        self.element_boxes: dict[str, QCheckBox] = {}
        defaults = default_archive_elements()
        elements_cfg = self.cfg.get("archive_elements", {}) or {}
        for key in ELEMENT_ORDER:
            cb = QCheckBox(ARCHIVE_ELEMENTS[key][0])
            cb.setChecked(bool(elements_cfg.get(key, defaults.get(key, False))))
            cb.setToolTip(f"勾选则下载「{ARCHIVE_ELEMENTS[key][0]}」类资源，取消则不下载")
            self.element_boxes[key] = cb
            el.addWidget(cb)
        el.addStretch()
        el.addWidget(QLabel("（只下载勾选类型 + 文稿.txt）"))
        ic_l.addLayout(el)
        root.addWidget(in_card)

        # 存档任务 + 日志（卡片）
        list_card = QFrame()
        list_card.setObjectName("card")
        lc_l = QVBoxLayout(list_card)
        lc_l.setContentsMargins(16, 14, 16, 14)
        lc_l.setSpacing(10)
        lc_l.addWidget(card_header("存档队列"))

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.task_table = QTableWidget(0, 6)
        self.task_table.setHorizontalHeaderLabels(["状态", "进度", "标题", "网址", "本地路径", ""])
        self.task_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.task_table.setColumnWidth(0, 72)
        self.task_table.setColumnWidth(1, 60)
        self.task_table.setColumnWidth(2, 200)
        self.task_table.setColumnWidth(3, 240)
        self.task_table.setColumnWidth(5, 72)
        self.task_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.task_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setShowGrid(False)
        self.task_table.setAlternatingRowColors(True)
        self.task_table.verticalHeader().setDefaultSectionSize(34)
        self.task_table.horizontalHeader().setFixedHeight(38)
        self.task_table.horizontalHeader().setHighlightSections(False)
        self.task_table.cellClicked.connect(self.on_task_cell_clicked)
        split.addWidget(self.task_table)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(400)
        self.log_view.setPlaceholderText("存档日志…")
        split.addWidget(self.log_view)
        split.setSizes([280, 140])
        lc_l.addWidget(split, 1)
        root.addWidget(list_card, 1)

        # 搜索（卡片）
        search_card = QFrame()
        search_card.setObjectName("card")
        sc_l = QVBoxLayout(search_card)
        sc_l.setContentsMargins(16, 14, 16, 14)
        sc_l.setSpacing(10)
        sc_l.addWidget(card_header("全文搜索 · 已存档内容"))

        search_box = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索已存档内容：标题 / 网址 / 正文关键词")
        self.search_edit.returnPressed.connect(self.on_search)
        self.search_btn = QPushButton("搜索")
        self.search_btn.setObjectName("primary")
        self.search_btn.clicked.connect(self.on_search)
        self.open_btn = QPushButton("打开存档目录")
        self.open_btn.clicked.connect(self.on_open_archive_dir)
        self.clear_btn = QPushButton("清除记录")
        self.clear_btn.setToolTip("清除全部网页存档记录及其本地文件夹（会先确认）")
        self.clear_btn.clicked.connect(self.on_clear_records)
        search_box.addWidget(QLabel("关键词："))
        search_box.addWidget(self.search_edit, 1)
        search_box.addWidget(self.search_btn)
        search_box.addWidget(self.open_btn)
        search_box.addWidget(self.clear_btn)
        sc_l.addLayout(search_box)

        self.result_table = QTableWidget(0, 5)
        self.result_table.setHorizontalHeaderLabels(["标题", "网址", "摘要", "大小", "存档时间"])
        self.result_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.result_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.result_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.result_table.setColumnWidth(3, 80)
        self.result_table.setColumnWidth(4, 140)
        self.result_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.result_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.result_table.verticalHeader().setVisible(False)
        self.result_table.setShowGrid(False)
        self.result_table.setAlternatingRowColors(True)
        self.result_table.verticalHeader().setDefaultSectionSize(34)
        self.result_table.horizontalHeader().setFixedHeight(38)
        self.result_table.horizontalHeader().setHighlightSections(False)
        self.result_table.doubleClicked.connect(self.on_open_result)
        self.result_table.setToolTip("双击某行用浏览器打开该存档")
        sc_l.addWidget(self.result_table, 1)
        root.addWidget(search_card, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("muted")
        root.addWidget(self.status_label)

    # ---------- 元素选择 ----------
    def _persist_elements(self) -> None:
        """把当前勾选写入配置，worker 通过 --settings 读取同一份配置。"""
        self.cfg = load_config()
        self.cfg["archive_elements"] = {
            key: cb.isChecked() for key, cb in self.element_boxes.items()
        }
        save_config(self.cfg)

    def showEvent(self, event) -> None:
        """切回本标签页时同步配置（用户在「设置」中可能改过元素勾选/路径）。"""
        super().showEvent(event)
        self.cfg = load_config()
        elements_cfg = self.cfg.get("archive_elements", {}) or {}
        defaults = default_archive_elements()
        for key, cb in self.element_boxes.items():
            cb.setChecked(bool(elements_cfg.get(key, defaults.get(key, False))))

    def unfinished_rows(self) -> list[tuple[str, str]]:
        """供主窗口退出时保存未完成链接：网页任务表状态在第 0 列，网址在第 3 列。"""
        return table_rows(self.task_table, 0, 3)

    # ---------- 存档任务 ----------
    @Slot()
    def on_add(self) -> None:
        urls = split_urls(self.url_edit.toPlainText())
        if not urls:
            QMessageBox.warning(self, "提示", "没有识别到有效链接（需以 http:// 或 https:// 开头）")
            return
        selected = [ARCHIVE_ELEMENTS[k][0] for k, cb in self.element_boxes.items() if cb.isChecked()]
        if not selected:
            QMessageBox.warning(self, "提示", "请至少勾选一种要下载的元素类型")
            return
        self._persist_elements()
        min_size = SIZE_FILTERS.get(self.size_combo.currentText(), 0)
        tasks = [Task(url=u, platform=PLATFORM_WEBARCHIVE, min_size=min_size) for u in urls]
        for t in tasks:
            self._add_row(t)
        self.url_edit.clear()
        self.log_view.appendPlainText(
            f"[信息] 本次下载元素：{'、'.join(selected)}"
            + (f"（大于 {self.size_combo.currentText()}）" if min_size else "")
        )
        self.manager.enqueue(tasks)

    def _add_row(self, t: Task) -> None:
        row = self.task_table.rowCount()
        self.task_table.insertRow(row)
        self._rows[t.id] = row
        self.task_table.setItem(row, 0, QTableWidgetItem(t.status))
        self.task_table.setItem(row, 1, QTableWidgetItem("0%"))
        self.task_table.setItem(row, 2, QTableWidgetItem(t.title))
        self.task_table.setItem(row, 3, QTableWidgetItem(t.url))
        self.task_table.setItem(row, 4, QTableWidgetItem(""))
        open_item = QTableWidgetItem("打开")
        open_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        open_item.setForeground(QColor(PRIMARY_DARK))
        open_item.setToolTip("点击打开该存档所在文件夹")
        self.task_table.setItem(row, 5, open_item)

    @Slot(object)
    def on_task_updated(self, t: Task) -> None:
        row = self._rows.get(t.id)
        if row is None or row >= self.task_table.rowCount():
            return
        self.task_table.setItem(row, 0, QTableWidgetItem(t.status))
        self.task_table.item(row, 0).setForeground(QColor(STATUS_COLORS.get(t.status, "#1F2733")))
        self.task_table.setItem(row, 1, QTableWidgetItem(f"{t.progress}%"))
        if t.title:
            self.task_table.setItem(row, 2, QTableWidgetItem(t.title))
        if t.files or t.download_root:
            local = str(Path(t.files[0]).parent) if t.files else t.download_root
            item = QTableWidgetItem(local)
            item.setToolTip("\n".join(t.files) if t.files else local)
            self.task_table.setItem(row, 4, item)
            open_item = self.task_table.item(row, 5)
            if open_item is not None:
                open_item.setData(Qt.ItemDataRole.UserRole, local)
        self.status_label.setText(f"{t.status} · {t.progress}%")
        if t.status == STATUS_SUCCESS:
            if t.download_root:
                try:
                    cfg = load_config()
                    cfg["last_archive_dir"] = t.download_root
                    save_config(cfg)
                except Exception:
                    pass
            self.refresh_search()

    @Slot(int, int)
    def on_task_cell_clicked(self, row: int, col: int) -> None:
        """点击存档队列最右列「打开」：打开该任务所在文件夹。"""
        if col != 5:
            return
        item = self.task_table.item(row, 5)
        folder = item.data(Qt.ItemDataRole.UserRole) if item is not None else ""
        if not folder:
            local = self.task_table.item(row, 4)
            folder = local.text().strip() if local is not None else ""
        if not folder:
            self.log_view.appendPlainText("[提示] 任务尚未完成，暂无可打开的文件夹")
            return
        path = Path(str(folder))
        if not path.exists():
            self.log_view.appendPlainText(f"[提示] 文件夹不存在：{path}")
            return
        if open_folder(path):
            self.log_view.appendPlainText(f"[信息] 已打开：{path}")

    @Slot(str, str)
    def on_log(self, level: str, message: str) -> None:
        prefix = {"info": "[信息]", "warn": "[警告]", "error": "[错误]"}.get(level, "[信息]")
        self.log_view.appendPlainText(f"{prefix} {message}")

    @Slot()
    def on_all_finished(self) -> None:
        self.status_label.setText("存档完成")

    # ---------- 搜索 ----------
    @Slot()
    def refresh_search(self) -> None:
        self._fill_results(web_archive.search(""))

    @Slot()
    def on_search(self) -> None:
        q = self.search_edit.text().strip()
        rows = web_archive.search(q)
        self._fill_results(rows)
        self.status_label.setText(f"找到 {len(rows)} 条存档" + (f"（关键词：{q}）" if q else ""))

    def _fill_results(self, rows: list[dict]) -> None:
        self.result_table.setRowCount(0)
        for r in rows:
            row = self.result_table.rowCount()
            self.result_table.insertRow(row)
            self.result_table.setItem(row, 0, QTableWidgetItem(r.get("title", "")))
            self.result_table.setItem(row, 1, QTableWidgetItem(r.get("url", "")))
            self.result_table.setItem(row, 2, QTableWidgetItem(r.get("summary", "")))
            self.result_table.setItem(row, 3, QTableWidgetItem(_human_size(r.get("size", 0))))
            self.result_table.setItem(row, 4, QTableWidgetItem(r.get("created_at", "")))
            self.result_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, r.get("id"))
            self.result_table.item(row, 1).setToolTip(r.get("url", ""))
            self.result_table.item(row, 2).setToolTip(r.get("summary", ""))

    @Slot()
    def on_open_result(self, index) -> None:
        row = index.row()
        rid = self.result_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if not rid:
            return
        con = web_archive.init_index()
        con.row_factory = __import__("sqlite3").Row
        rec = con.execute("SELECT html_path, folder, url FROM archives WHERE id=?", (rid,)).fetchone()
        con.close()
        if not rec:
            return
        target = rec["html_path"] or rec["folder"]
        if target and Path(target).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        elif rec["url"]:
            QDesktopServices.openUrl(QUrl(rec["url"]))

    @Slot()
    def on_clear_records(self) -> None:
        """清除全部网页存档记录（连同对应存档文件夹），操作前确认。"""
        try:
            count = int(web_archive.stats().get("count", 0))
        except Exception as exc:
            self.log_view.appendPlainText(f"[错误] 读取存档记录失败：{exc}")
            return
        if count <= 0:
            self.log_view.appendPlainText("[信息] 没有可清除的存档记录")
            self.status_label.setText("没有可清除的存档记录")
            return
        ans = QMessageBox.question(
            self,
            "清除记录",
            f"确定清除全部 {count} 条网页存档记录吗？\n"
            "对应的本地存档文件夹也会一并删除，操作不可恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        removed = web_archive.clear_all(remove_files=True)
        try:
            cfg = load_config()
            cfg["last_archive_dir"] = ""
            save_config(cfg)
            self.cfg = cfg
        except Exception:
            pass
        self.search_edit.clear()
        self.refresh_search()
        self.log_view.appendPlainText(f"[信息] 已清除 {removed} 条存档记录及对应文件夹")
        self.status_label.setText(f"已清除 {removed} 条存档记录")

    @Slot()
    def on_open_archive_dir(self) -> None:
        # 关键：每次实时读取配置，打开网页标题子文件夹（不是存档根目录）
        self.cfg = load_config()
        target = resolve_archive_dir(self.cfg, self.cfg.get("last_archive_dir", ""))
        self.log_view.appendPlainText(f"[信息] 打开存档目录：{target}")
        target.mkdir(parents=True, exist_ok=True)
        open_folder(target)
