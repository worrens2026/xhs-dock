"""主窗口：链接输入、任务列表、日志、设置与关于。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QPointF, Slot
from PySide6.QtGui import QAction, QColor, QIcon, QPixmap, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from ..core.config import SIZE_FILTERS, config_path, load_config, save_config
from ..core.local_open import open_folder
from ..core.pending_links import load_pending_links, save_pending_links, table_rows
from ..core.platform_detect import detect_platform, split_urls
from ..core.task import (
    STATUS_CANCELLED, STATUS_FAILED, STATUS_RUNNING,
    STATUS_SUCCESS, STATUS_WAITING, Task,
)
from ..core.worker_manager import WorkerManager
from ..workers._common import safe_folder_name
from .about_dialog import AboutDialog
from .settings_dialog import SettingsDialog
from .theme import PRIMARY_DARK, apply as apply_theme, card_header


# 小红书「下载内容」：key -> (显示名, options.xhs 字段, 默认值)
XHS_CONTENT_FIELDS = {
    "image": ("图片", "image_download", True),
    "video": ("视频", "video_download", True),
    "live": ("动图", "live_download", False),
    "cover": ("视频封面", "video_cover_download", False),
    "text": ("文案", "save_note_text", True),
}

STATUS_COLORS = {
    STATUS_WAITING: "#F5A623",
    STATUS_RUNNING: "#2F6FED",
    STATUS_SUCCESS: "#00A878",
    STATUS_FAILED: "#E8574F",
    STATUS_CANCELLED: "#8C93A0",
}


def make_icon() -> QIcon:
    """应用图标：优先加载随程序分发的图标资源，缺失时自绘兜底。"""
    try:
        from ..core.config import resource_path
        icon_path = resource_path("assets/app.ico")
        if icon_path.is_file():
            return QIcon(str(icon_path))
    except Exception:
        pass
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2F6FED"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 12, 12)
    p.setBrush(QColor("#FFFFFF"))
    p.drawRect(28, 14, 8, 24)
    p.drawPolygon([QPointF(20, 32), QPointF(44, 32), QPointF(32, 48)])
    p.end()
    return QIcon(pm)


def resolve_download_dir(cfg: dict, last_dir: str = "") -> Path:
    """「打开下载目录」要打开的子文件夹，而不是下载根目录。

    优先级：最近一次成功下载的子文件夹 → 自定义名称子文件夹 → 根目录下最新子文件夹 → 根目录兜底。
    """
    root = Path(cfg.get("download_root") or (Path.home() / "Downloads" / "xhs-dock")).expanduser()
    if last_dir:
        p = Path(last_dir).expanduser()
        if p.is_dir():
            return p
    if cfg.get("folder_mode", "author") == "custom":
        cand = root / safe_folder_name(cfg.get("folder_name") or "Download", "Download")
        if cand.is_dir():
            return cand
    if root.is_dir():
        subs = []
        for p in root.iterdir():
            if p.is_dir() and p.name != "网页存档":
                try:
                    subs.append((p.stat().st_mtime, p))
                except OSError:
                    pass
        if subs:
            return max(subs, key=lambda x: x[0])[1]
    return root


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("xhs-dock · 小红书下载 / 网页存档")
        self.setWindowIcon(make_icon())
        self.resize(1040, 700)
        self.setMinimumSize(900, 620)
        self.cfg = load_config()
        self._last_download_dir = ""
        self.manager = WorkerManager(self)
        self.manager.task_updated.connect(self.on_task_updated)
        self.manager.log_message.connect(self.on_log)
        self.manager.all_finished.connect(self.on_all_finished)
        self._rows: dict[str, int] = {}

        self._build_ui()
        self._build_menu()
        self._check_disclaimer()
        self._restore_pending()

    # ---------- UI ----------
    def _build_ui(self) -> None:
        # ===== 外壳：左侧导航 + 右侧内容（顶部标题条 + 功能标签页）=====
        shell = QWidget()
        shell_l = QHBoxLayout(shell)
        shell_l.setContentsMargins(0, 0, 0, 0)
        shell_l.setSpacing(0)

        # ---- 左侧导航栏 ----
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(184)
        nav_l = QVBoxLayout(sidebar)
        nav_l.setContentsMargins(14, 18, 10, 14)
        nav_l.setSpacing(4)

        # 品牌：红色圆角标记 + 两行文字（文字自适应宽度，避免挤压）
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(9)
        brand_mark = QLabel("X")
        brand_mark.setObjectName("brandMark")
        brand_mark.setFixedSize(30, 30)
        brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(0)
        brand = QLabel("xhs-dock")
        brand.setObjectName("brand")
        brand_sub = QLabel("DOWNLOAD MANAGER")
        brand_sub.setObjectName("brandSub")
        brand_text.addWidget(brand)
        brand_text.addWidget(brand_sub)
        brand_row.addWidget(brand_mark)
        brand_row.addLayout(brand_text, 1)
        nav_l.addLayout(brand_row)
        nav_l.addSpacing(20)

        nav_cap = QLabel("工作台")
        nav_cap.setObjectName("navSection")
        nav_l.addWidget(nav_cap)

        self.nav_buttons: list[QPushButton] = []
        self.nav_xhs = QPushButton("小红书下载")
        self.nav_web = QPushButton("网页存档")
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)   # 两个导航项互斥，同一时刻只有一个高亮
        for i, b in enumerate((self.nav_xhs, self.nav_web)):
            b.setObjectName("nav")
            b.setCheckable(True)
            self.nav_group.addButton(b, i)
            nav_l.addWidget(b)
            self.nav_buttons.append(b)
        self.nav_xhs.clicked.connect(lambda: self._switch_tab(0))
        self.nav_web.clicked.connect(lambda: self._switch_tab(1))

        nav_l.addStretch(1)
        sys_cap = QLabel("系统")
        sys_cap.setObjectName("navSection")
        nav_l.addWidget(sys_cap)
        self.nav_settings = QPushButton("设置")
        self.nav_about = QPushButton("关于")
        for b in (self.nav_settings, self.nav_about):
            b.setObjectName("nav")
            nav_l.addWidget(b)
        nav_l.addSpacing(8)
        version = QLabel("v3.0  ·  Win10 / Win11")
        version.setObjectName("muted")
        nav_l.addWidget(version)
        nav_l.addWidget(self._muted_label("仅下载你有权获取的内容"))

        self.nav_settings.clicked.connect(self.on_settings)
        self.nav_about.clicked.connect(self.on_about)

        # ---- 右侧内容区 ----
        content = QWidget()
        content_l = QVBoxLayout(content)
        content_l.setContentsMargins(18, 16, 18, 16)
        content_l.setSpacing(14)

        topbar = QFrame()
        topbar.setObjectName("topbar")
        top_l = QHBoxLayout(topbar)
        top_l.setContentsMargins(18, 12, 16, 12)
        top_l.setSpacing(12)
        # 标题与面包屑竖排：标题独占一行，面包屑在其下方，永不重叠
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        self.page_title = QLabel("小红书下载")
        self.page_title.setObjectName("pageTitle")
        self.page_crumb = QLabel("工作台  /  小红书下载")
        self.page_crumb.setObjectName("crumb")
        title_col.addWidget(self.page_title)
        title_col.addWidget(self.page_crumb)
        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("badge")
        top_l.addLayout(title_col, 1)
        top_l.addWidget(self.status_label)
        content_l.addWidget(topbar)

        # ===== 小红书下载页（原界面，卡片化）=====
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        input_card = QFrame()
        input_card.setObjectName("card")
        ic_l = QVBoxLayout(input_card)
        ic_l.setContentsMargins(16, 14, 16, 14)
        ic_l.setSpacing(10)
        ic_l.addWidget(card_header("新建下载任务"))

        input_box = QHBoxLayout()
        self.size_combo = QComboBox()
        self.size_combo.addItems(list(SIZE_FILTERS))
        self.size_combo.setToolTip("只保留大于该大小的文件，小于阈值的本次下载文件会被移除")
        self.url_edit = QTextEdit()
        self.url_edit.setPlaceholderText("粘贴小红书笔记链接，多条请换行（图片 / 视频 / 文案）")
        self.url_edit.setMaximumHeight(76)
        self.add_btn = QPushButton("加入队列")
        self.add_btn.setObjectName("primary")
        self.add_btn.clicked.connect(self.on_add)
        input_box.setSpacing(10)
        input_box.addWidget(QLabel("大小："))
        input_box.addWidget(self.size_combo)
        input_box.addWidget(self.url_edit, 1)
        input_box.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignBottom)
        ic_l.addLayout(input_box)

        # 下载内容选择（可多选，样式与网页存档的「下载元素」一致；不删除大小选择）
        content_row = QHBoxLayout()
        content_row.setSpacing(6)
        content_row.addWidget(QLabel("下载内容："))
        self.content_boxes: dict[str, QCheckBox] = {}
        opts_xhs = self.cfg.get("options", {}).get("xhs", {}) or {}
        for key, (label, opt_key, default) in XHS_CONTENT_FIELDS.items():
            cb = QCheckBox(label)
            cb.setChecked(bool(opts_xhs.get(opt_key, default)))
            cb.setToolTip(f"勾选则下载「{label}」，取消则不下载")
            self.content_boxes[key] = cb
            content_row.addWidget(cb)
        content_row.addStretch(1)
        content_row.addWidget(QLabel("（只下载勾选内容）"))
        ic_l.addLayout(content_row)
        lay.addWidget(input_card)

        list_card = QFrame()
        list_card.setObjectName("card")
        lc_l = QVBoxLayout(list_card)
        lc_l.setContentsMargins(16, 14, 16, 14)
        lc_l.setSpacing(10)
        lc_l.addWidget(card_header("任务队列"))

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["平台", "状态", "进度", "标题", "网址", "本地路径", "打开"])
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 72)
        self.table.setColumnWidth(1, 72)
        self.table.setColumnWidth(2, 64)
        self.table.setColumnWidth(3, 200)
        self.table.setColumnWidth(5, 250)
        self.table.setColumnWidth(6, 56)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)          # 去掉左侧行号空列
        self.table.setShowGrid(False)                          # 只留横向细分隔
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.horizontalHeader().setFixedHeight(38)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.cellClicked.connect(self.on_task_cell_clicked)
        splitter.addWidget(self.table)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.log_view.setPlaceholderText("运行日志…")
        splitter.addWidget(self.log_view)
        splitter.setSizes([420, 220])
        lc_l.addWidget(splitter, 1)
        lay.addWidget(list_card, 1)

        btns = QHBoxLayout()
        self.cancel_btn = QPushButton("取消当前")
        self.cancel_btn.clicked.connect(self.manager.cancel_current)
        self.open_dir_btn = QPushButton("打开下载目录")
        self.open_dir_btn.clicked.connect(self.on_open_dir)
        self.clear_btn = QPushButton("清空日志")
        self.clear_btn.clicked.connect(self.log_view.clear)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.open_dir_btn)
        btns.addWidget(self.clear_btn)
        btns.addStretch()
        lay.addLayout(btns)

        # ===== 两个功能标签页 =====
        self.tabs = QTabWidget()
        self.tabs.addTab(central, "小红书下载")
        try:
            from .web_archive_tab import WebArchiveTab
            self.web_tab = WebArchiveTab(self)
            self.tabs.addTab(self.web_tab, "网页存档")
        except Exception as exc:  # 存档模块异常时不影响主功能
            self.web_tab = None
            self.nav_web.setEnabled(False)
            self.on_log("error", f"网页存档模块加载失败：{exc}")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        content_l.addWidget(self.tabs, 1)

        shell_l.addWidget(sidebar)
        shell_l.addWidget(content, 1)
        self.setCentralWidget(shell)
        self.nav_xhs.setChecked(True)
        self._apply_style()

    @staticmethod
    def _muted_label(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setObjectName("muted")
        return lab

    @Slot(int)
    def _on_tab_changed(self, index: int) -> None:
        """导航按钮、页面标题与标签页保持同步（纯视觉联动，不改业务逻辑）。"""
        titles = ["小红书下载", "网页存档"]
        title = titles[index] if 0 <= index < len(titles) else titles[0]
        self.page_title.setText(title)
        self.page_crumb.setText(f"工作台  /  {title}")
        self._sync_nav(index)
        if index == 0:
            self._sync_content()

    def _persist_content(self) -> None:
        """把「下载内容」勾选写入配置，worker 通过 --settings 读取同一份配置。"""
        self.cfg = load_config()
        opts = self.cfg.setdefault("options", {}).setdefault("xhs", {})
        for key, (_label, opt_key, _default) in XHS_CONTENT_FIELDS.items():
            cb = self.content_boxes.get(key)
            if cb is not None:
                opts[opt_key] = bool(cb.isChecked())
        save_config(self.cfg)

    def _sync_content(self) -> None:
        """从配置同步「下载内容」勾选（用户在设置里改动后回到本页生效）。"""
        try:
            self.cfg = load_config()
        except Exception:
            return
        opts = self.cfg.get("options", {}).get("xhs", {}) or {}
        for key, (_label, opt_key, default) in XHS_CONTENT_FIELDS.items():
            cb = self.content_boxes.get(key)
            if cb is not None:
                cb.setChecked(bool(opts.get(opt_key, default)))

    def _sync_nav(self, index: int) -> None:
        """只让当前页对应的导航项处于选中态（其余自动取消）。"""
        for i, b in enumerate(self.nav_buttons):
            if i == index:
                b.setChecked(True)
            else:
                b.setChecked(False)

    def _switch_tab(self, index: int) -> None:
        """点击左侧导航时切换标签页，并确保只有一个导航项高亮。"""
        if 0 <= index < self.tabs.count():
            self.tabs.setCurrentIndex(index)
        self._sync_nav(self.tabs.currentIndex())

    def _apply_style(self) -> None:
        apply_theme(self)

    def _build_menu(self) -> None:
        bar = self.menuBar()
        settings_act = QAction("设置", self)
        settings_act.triggered.connect(self.on_settings)
        about_act = QAction("关于", self)
        about_act.triggered.connect(self.on_about)
        bar.addAction(settings_act)
        bar.addAction(about_act)

    def _check_disclaimer(self) -> None:
        if not self.cfg.get("disclaimer_accepted"):
            msg = QMessageBox(self)
            msg.setWindowTitle("使用须知")
            msg.setIcon(QMessageBox.Icon.Information)
            msg.setText(
                "欢迎使用 xhs-dock —— 小红书笔记下载工具。\n\n"
                "• 下载图片、视频、动图，并将文案保存为 文案.txt。\n"
                "• 请仅下载你有权获取的内容，遵守平台服务条款；本工具不绕过登录、风控或付费墙。\n"
                "• Cookie 由使用者自行提供，仅保存在本机配置文件中。"
            )
            msg.setStandardButtons(QMessageBox.StandardButton.Ok)
            msg.exec()
            self.cfg["disclaimer_accepted"] = True
            save_config(self.cfg)

    # ---------- slots ----------
    @Slot()
    def on_add(self) -> None:
        text = self.url_edit.toPlainText()
        urls = split_urls(text)
        if not urls:
            QMessageBox.warning(self, "提示", "没有识别到有效链接（需以 http:// 或 https:// 开头）")
            return
        selected = [label for key, (label, _ok, _d) in XHS_CONTENT_FIELDS.items()
                    if self.content_boxes[key].isChecked()]
        if not selected:
            QMessageBox.warning(self, "提示", "请至少勾选一种要下载的内容")
            return
        self._persist_content()
        min_size = SIZE_FILTERS.get(self.size_combo.currentText(), 0)
        tasks = []
        for u in urls:
            platform = detect_platform(u)
            if platform != "xhs":
                self.on_log("warn", f"不是小红书笔记链接，跳过：{u}")
                continue
            tasks.append(Task(url=u, platform=platform, min_size=min_size))
        if not tasks:
            return
        for t in tasks:
            self._add_row(t)
        self.url_edit.clear()
        self.log_view.appendPlainText(
            f"[信息] 本次下载内容：{'、'.join(selected)}"
            + (f"（大于 {self.size_combo.currentText()}）" if min_size else "")
        )
        self.manager.enqueue(tasks)

    def _add_row(self, t: Task) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._rows[t.id] = row
        self.table.setItem(row, 0, QTableWidgetItem(t.platform_label))
        self.table.setItem(row, 1, QTableWidgetItem(t.status))
        self.table.setItem(row, 2, QTableWidgetItem("0%"))
        self.table.setItem(row, 3, QTableWidgetItem(t.title))
        self.table.setItem(row, 4, QTableWidgetItem(t.url))
        self.table.setItem(row, 5, QTableWidgetItem(""))
        open_item = QTableWidgetItem("打开")
        open_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        open_item.setForeground(QColor(PRIMARY_DARK))
        open_item.setToolTip("点击打开该任务所在子文件夹")
        self.table.setItem(row, 6, open_item)

    @Slot(object)
    def on_task_updated(self, t: Task) -> None:
        row = self._rows.get(t.id)
        if row is None or row >= self.table.rowCount():
            return
        self.table.setItem(row, 1, QTableWidgetItem(t.status))
        self.table.item(row, 1).setForeground(QColor(STATUS_COLORS.get(t.status, "#1F2733")))
        self.table.setItem(row, 2, QTableWidgetItem(f"{t.progress}%"))
        if t.title:
            self.table.setItem(row, 3, QTableWidgetItem(t.title))
        if t.files or t.download_root:
            if t.files:
                local = str(Path(t.files[0]).parent)
                tip = "\n".join(t.files)
            else:
                local = t.download_root
                tip = local
            path_item = QTableWidgetItem(local)
            path_item.setToolTip(tip)
            self.table.setItem(row, 5, path_item)
            open_item = self.table.item(row, 6)
            if open_item is not None:
                open_item.setData(Qt.ItemDataRole.UserRole, local)
        # 记录最近一次成功下载的子文件夹，供「打开下载目录」定位
        if t.status == STATUS_SUCCESS and t.download_root:
            self._last_download_dir = t.download_root
            try:
                cfg = load_config()
                cfg["last_download_dir"] = t.download_root
                save_config(cfg)
            except Exception:
                pass
        self.status_label.setText(f"{t.platform_label} · {t.status} · {t.progress}%")

    @Slot(int, int)
    def on_task_cell_clicked(self, row: int, col: int) -> None:
        """点击小红书任务表最右列「打开」：打开该任务文件所在子文件夹。"""
        if col != 6:
            return
        item = self.table.item(row, 6)
        folder = item.data(Qt.ItemDataRole.UserRole) if item is not None else ""
        if not folder:
            path_cell = self.table.item(row, 5)
            folder = path_cell.text().strip() if path_cell is not None else ""
        if not folder:
            self.log_view.appendPlainText("[提示] 任务尚未完成，暂无可打开的子文件夹")
            return
        path = Path(str(folder))
        if not path.exists():
            self.log_view.appendPlainText(f"[提示] 子文件夹不存在：{path}")
            return
        if open_folder(path):
            self.log_view.appendPlainText(f"[信息] 已打开：{path}")

    @Slot(str, str)
    def on_log(self, level: str, message: str) -> None:
        prefix = {"info": "[信息]", "warn": "[警告]", "error": "[错误]"}.get(level, "[信息]")
        self.log_view.appendPlainText(f"{prefix} {message}")

    @Slot()
    def on_all_finished(self) -> None:
        self.status_label.setText("全部完成")
        self.log_view.appendPlainText("[信息] 所有任务已处理完毕")

    @Slot()
    def on_settings(self) -> None:
        dlg = SettingsDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.cfg = load_config()
            self._sync_content()

    @Slot()
    def on_about(self) -> None:
        AboutDialog(self).exec()

    @Slot()
    def on_open_dir(self) -> None:
        # 打开实际存放下载文件的子文件夹（账号/自定义名/帖子标题），不是下载根目录
        self.cfg = load_config()
        last = self._last_download_dir or self.cfg.get("last_download_dir") or ""
        target = resolve_download_dir(self.cfg, last)
        target.mkdir(parents=True, exist_ok=True)
        self.log_view.appendPlainText(f"[信息] 打开下载目录：{target}")
        if sys.platform == "win32":
            subprocess.run(["explorer", str(target)])
        elif sys.platform == "darwin":
            subprocess.run(["open", str(target)])
        else:
            subprocess.run(["xdg-open", str(target)])

    # ---------- 未完成链接：启动恢复 / 退出保存 ----------
    def _restore_pending(self) -> None:
        """启动时把上次未完成的链接填回输入框，让用户能看到并继续下载。"""
        try:
            groups = load_pending_links()
        except Exception:
            return
        xhs = groups.get("小红书下载", [])
        web = groups.get("网页存档", [])
        if not xhs and not web:
            return
        if xhs:
            self.url_edit.setPlainText("\n".join(xhs))
        if web and getattr(self, "web_tab", None) is not None:
            self.web_tab.url_edit.setPlainText("\n".join(web))
        total = len(xhs) + len(web)
        self.status_label.setText(f"已恢复 {total} 条未完成链接")
        self.log_view.appendPlainText(
            f"[信息] 已恢复上次未完成的 {total} 条链接（小红书 {len(xhs)} / 网页存档 {len(web)}），"
            "已填入输入框，点「加入队列」即可继续下载"
        )

    def closeEvent(self, event) -> None:
        """关闭软件时保存未完成链接：任务表中未完成项 + 输入框中尚未提交的链接。"""
        groups: dict[str, list] = {}
        try:
            # 小红书任务表：状态在第 1 列，网址在第 4 列
            xhs_rows = table_rows(self.table, 1, 4)
            # 输入框里未点「加入队列」的链接也算未完成，避免恢复后被再次关闭时丢失
            for url in split_urls(self.url_edit.toPlainText()):
                xhs_rows.append(("等待", url))
            groups["小红书下载"] = xhs_rows
            if getattr(self, "web_tab", None) is not None:
                web_rows = self.web_tab.unfinished_rows()
                for url in split_urls(self.web_tab.url_edit.toPlainText()):
                    web_rows.append(("等待", url))
                groups["网页存档"] = web_rows
            path = save_pending_links(groups)
            if path is not None:
                self.log_view.appendPlainText(f"[信息] 已保存未完成链接：{path}")
        except Exception:
            # 保存失败不应阻止退出
            pass
        super().closeEvent(event)
