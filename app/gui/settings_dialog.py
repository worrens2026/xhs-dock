"""设置对话框：小红书 Cookie / 路径 / 代理 / 下载选项。"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from ..core.config import load_config, save_config
from ..core.web_archive import ARCHIVE_ELEMENTS, ELEMENT_ORDER, default_archive_elements
from .theme import apply as apply_theme


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(560)
        apply_theme(self)
        cfg = load_config()
        self.cfg = cfg

        tabs = QTabWidget()
        tabs.addTab(self._general_tab(cfg), "通用")
        tabs.addTab(self._cookie_tab(cfg), "Cookie")
        tabs.addTab(self._options_tab(cfg), "下载选项")
        tabs.addTab(self._about_note_tab(), "说明")

        btns = QHBoxLayout()
        save = QPushButton("保存")
        cancel = QPushButton("取消")
        save.clicked.connect(self._save)
        cancel.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(save)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addLayout(btns)

    def _general_tab(self, cfg) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.root_edit = QLineEdit(cfg["download_root"])

        self.folder_mode = QComboBox()
        self.folder_mode.addItem("按小红书账号名字", "author")
        self.folder_mode.addItem("自定义名称", "custom")
        idx = self.folder_mode.findData(cfg.get("folder_mode", "author"))
        self.folder_mode.setCurrentIndex(idx if idx >= 0 else 0)
        self.folder_edit = QLineEdit(cfg["folder_name"])
        self.folder_edit.setPlaceholderText("仅「自定义名称」时填写，例如 Download")
        self.folder_mode.currentIndexChanged.connect(self._on_folder_mode_changed)
        self._general_form = f

        self.note_subfolder = QCheckBox("按帖子名字建立二级目录")
        self.note_subfolder.setChecked(cfg.get("note_subfolder", True))
        self.note_subfolder.setToolTip(
            "勾选后：下载根目录/子文件夹/帖子名字/（图片、视频、文案.txt）"
        )

        self.archive_edit = QLineEdit(cfg.get("archive_root", ""))
        self.archive_edit.setPlaceholderText("留空则在下载根目录下建「网页存档」")
        self.proxy_edit = QLineEdit(cfg.get("proxy", ""))
        self.delay_edit = QLineEdit(str(cfg.get("avg_delay", 2.0)))
        f.addRow("下载根目录：", self.root_edit)
        f.addRow("网页存档目录：", self.archive_edit)
        f.addRow("子文件夹命名：", self.folder_mode)
        f.addRow("自定义名称：", self.folder_edit)
        f.addRow("二级目录：", self.note_subfolder)
        f.addRow("代理（可选）：", self.proxy_edit)
        f.addRow("请求间隔（秒）：", self.delay_edit)
        f.addRow(QLabel(
            "提示：子文件夹命名二选一（同一时间只生效一种）：\n"
            "• 按小红书账号名字：下载根目录/账号昵称/帖子标题/（图片、视频、文案.txt）\n"
            "• 自定义名称：下载根目录/自定义名称/帖子标题/（图片、视频、文案.txt）\n"
            "取消勾选「按帖子名字建立二级目录」时，文件直接放在一级子文件夹内。\n"
            "下载单个链接同样按上述子文件夹规则保存，不会直接放到下载根目录。"
        ))
        self._on_folder_mode_changed()
        return w

    def _on_folder_mode_changed(self, *_args) -> None:
        """子文件夹命名二选一：选「按账号名字」时隐藏自定义名称输入行。"""
        is_custom = self.folder_mode.currentData() == "custom"
        self.folder_edit.setVisible(is_custom)
        self.folder_edit.setEnabled(is_custom)
        try:
            label = self._general_form.labelForField(self.folder_edit)
            if label is not None:
                label.setVisible(is_custom)
        except Exception:
            pass

    def _cookie_tab(self, cfg) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        cookies = cfg["cookies"]
        self.xhs_cookie = QLineEdit(cookies.get("xhs", ""))
        self.xhs_cookie.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("小红书 Cookie：", self.xhs_cookie)
        f.addRow(QLabel(
            "Cookie 由你自行从浏览器登录后复制，仅保存在本机配置文件中。\n"
            "部分笔记需登录后才能获取完整图片/视频，此时请填入 Cookie。"
        ))
        f.addRow(QLabel("本工具不提供绕过登录/风控的能力。"))
        return w

    def _options_tab(self, cfg) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        opt = cfg["options"]

        xh = QGroupBox("小红书")
        xhl = QFormLayout(xh)
        x = opt["xhs"]
        self.xhs_img = QCheckBox("下载图片"); self.xhs_img.setChecked(x["image_download"])
        self.xhs_video = QCheckBox("下载视频"); self.xhs_video.setChecked(x["video_download"])
        self.xhs_live = QCheckBox("下载动图"); self.xhs_live.setChecked(x["live_download"])
        self.xhs_cover = QCheckBox("下载视频封面"); self.xhs_cover.setChecked(x["video_cover_download"])
        self.xhs_text = QCheckBox("保存文案为 文案.txt"); self.xhs_text.setChecked(x.get("save_note_text", True))
        self.xhs_fmt = QComboBox(); self.xhs_fmt.addItems(["JPEG", "PNG", "WEBP", "HEIC", "AVIF", "auto"])
        self.xhs_fmt.setCurrentText(x["image_format"])
        xhl.addRow(self.xhs_img); xhl.addRow(self.xhs_video)
        xhl.addRow(self.xhs_live); xhl.addRow(self.xhs_cover); xhl.addRow(self.xhs_text)
        xhl.addRow("图片格式：", self.xhs_fmt)

        # 网页存档元素多选：只下载勾选的类型
        web = QGroupBox("网页存档 · 下载元素（可多选）")
        web_l = QFormLayout(web)
        self.archive_element_boxes: dict[str, QCheckBox] = {}
        elements_cfg = cfg.get("archive_elements", {}) or {}
        defaults = default_archive_elements()
        row = QHBoxLayout()
        for key in ELEMENT_ORDER:
            label = ARCHIVE_ELEMENTS[key][0]
            cb = QCheckBox(label)
            cb.setChecked(bool(elements_cfg.get(key, defaults.get(key, False))))
            cb.setToolTip(f"勾选后存档网页时下载「{label}」类资源；取消勾选则不下载")
            self.archive_element_boxes[key] = cb
            row.addWidget(cb)
        row.addStretch()
        web_l.addRow(row)
        web_l.addRow(QLabel(
            "只下载勾选类型的页面资源；资源文件直接保存到「网页存档目录/网页标题/」，\n"
            "并生成 文稿.txt。页面快照 index.html 与索引 meta.json 为存档基础，始终保存。"
        ))

        rec = QGroupBox("记录")
        rec_l = QFormLayout(rec)
        self.record = QCheckBox("跳过已下载（去重）"); self.record.setChecked(cfg["record"]["download_record"])
        self.record_data = QCheckBox("保存作品数据"); self.record_data.setChecked(cfg["record"]["record_data"])
        rec_l.addRow(self.record); rec_l.addRow(self.record_data)

        lay.addWidget(xh); lay.addWidget(web); lay.addWidget(rec)
        lay.addStretch()
        return w

    def _about_note_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(
            "xhs-dock 是小红书笔记下载工具。\n"
            "支持图片、视频、动图与文案（文案.txt）保存。\n"
            "可只建账号一级目录，或再按帖子标题建立二级目录，\n"
            "让同一帖子的图片、视频、文案集中在一个文件夹。\n\n"
            "请遵守各平台服务条款，仅下载你有权获取的内容。\n"
            "工具不包含任何绕过登录、风控或付费墙的功能。"
        ))
        lay.addStretch()
        return w

    def _save(self) -> None:
        cfg = self.cfg
        cfg["download_root"] = self.root_edit.text().strip() or cfg["download_root"]
        cfg["archive_root"] = self.archive_edit.text().strip() if hasattr(self, "archive_edit") else ""
        cfg["folder_mode"] = self.folder_mode.currentData() or "author"
        if cfg["folder_mode"] == "custom":
            cfg["folder_name"] = self.folder_edit.text().strip() or cfg.get("folder_name") or "Download"
        cfg["note_subfolder"] = self.note_subfolder.isChecked()
        cfg["proxy"] = self.proxy_edit.text().strip()
        try:
            cfg["avg_delay"] = max(0.0, float(self.delay_edit.text()))
        except ValueError:
            cfg["avg_delay"] = 2.0
        cfg["cookies"] = {"xhs": self.xhs_cookie.text().strip()}
        x = cfg["options"]["xhs"]
        x.update({
            "image_download": self.xhs_img.isChecked(),
            "video_download": self.xhs_video.isChecked(),
            "live_download": self.xhs_live.isChecked(),
            "video_cover_download": self.xhs_cover.isChecked(),
            "save_note_text": self.xhs_text.isChecked(),
            "image_format": self.xhs_fmt.currentText(),
        })
        cfg["record"] = {
            "download_record": self.record.isChecked(),
            "record_data": self.record_data.isChecked(),
        }
        cfg["archive_elements"] = {
            key: cb.isChecked() for key, cb in self.archive_element_boxes.items()
        }
        save_config(cfg)
        self.accept()
