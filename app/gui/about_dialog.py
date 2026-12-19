"""关于对话框。"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QHBoxLayout,
)
from .theme import apply as apply_theme


ABOUT_TEXT = """xhs-dock — 小红书下载 / 网页存档

功能
  • 小红书下载：图片、视频、动图，文案保存为 文案.txt
  • 按作者归档、自定义文件夹、帖子二级目录、大小筛选、跳过重复下载
  • 网页存档：抓取任意网页，保存 HTML / 正文 / 页面资源并建立本地全文索引
  • 网页搜索：按标题、网址、正文关键词检索已存档内容，双击打开

使用提示
  1. 小红书：在「设置 → Cookie」填入你本人浏览器登录后的 Cookie；
     公开笔记可留空。主界面粘贴链接后点「加入队列」。
  2. 网页存档：切到「网页存档」标签页，粘贴任意 http/https 链接存档；
     存档完成后在下方搜索框输入关键词即可检索，双击结果用浏览器打开。
  3. 存档目录与索引位置可在「设置 → 通用」查看与修改。

免责声明
  使用者应自行确保对下载内容拥有合法权利，并遵守平台服务条款。
  本工具不提供绕过登录、风控、反爬、DRM 或付费墙的能力。
  Cookie 仅保存在本机配置文件中，不会上传到任何服务器。
"""


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于 xhs-dock")
        self.setMinimumSize(560, 460)
        apply_theme(self)
        browser = QTextBrowser()
        browser.setPlainText(ABOUT_TEXT)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        h = QHBoxLayout(); h.addStretch(); h.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("xhs-dock · 小红书下载 / 网页存档"))
        lay.addWidget(browser)
        lay.addLayout(h)
