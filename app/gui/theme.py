"""扁平化仪表盘主题（参考珊瑚红运输公司 Dashboard 设计图）。

视觉 token 集中在此，便于审计与统一换肤：
  浅灰画布 + 白色卡片 + 珊瑚红主色 + 细边框小圆角 + 柔和分层。

关键原则（解决“文字与周围环境割裂”）：
  · 全局 QWidget 不刷背景，只有容器（窗口/侧栏/顶栏/卡片）才画底色；
    QLabel 一律透明，避免文字后面出现一块与卡片白底割裂的灰矩形。
  · 边框使用低对比灰（#E8EBF0 级别），避免生硬黑线；表格只留横向细分隔。
  · 字号层级：页标题 17px / 卡片标题 13px / 正文 13px / 辅助 11-12px。

只负责“外观”，不含任何业务逻辑；控件 objectName 保持稳定。
"""
from __future__ import annotations

# ---- 设计 token（品牌色按参考图人工校正，非引擎默认调色板）----
PRIMARY = "#FF5A5C"        # 珊瑚红主色
PRIMARY_DARK = "#E8474C"   # 悬停/按下
PRIMARY_SOFT = "#FFF1F2"   # 选中导航项/徽标的浅红底
BG = "#EDEFF3"             # 画布浅灰（比白卡片略深，形成柔和分层）
SURFACE = "#FFFFFF"        # 卡片白
SURFACE_ALT = "#F8F9FB"    # 次级面（表头/日志）
BORDER = "#E8EBF0"         # 细边框（低对比，避免生硬）
BORDER_STRONG = "#DDE2EA"  # 输入框/按钮边框（略实一点，保证可点感知）
TEXT = "#202632"           # 主文字
TEXT_SECONDARY = "#3D4655" # 次级文字（按钮/正文）
TEXT_MUTED = "#6B7585"     # 辅助文字（对比度约 4.8:1，弱化但不模糊）
SUCCESS = "#00A878"
WARN = "#F5A623"
ERROR = "#E8574F"


STYLESHEET = f"""
/* ============ 全局 ============ */
QWidget {{
    font-family: 'Microsoft YaHei', '微软雅黑', 'Segoe UI', sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QMainWindow, QDialog {{ background: {BG}; }}
/* 文字控件一律透明，杜绝“文字后面一块灰底” */
QLabel {{ background: transparent; }}
QCheckBox {{ background: transparent; }}
QTabWidget, QTabWidget::pane, QTabBar {{ background: transparent; }}
QAbstractScrollArea::corner {{ background: transparent; }}

/* ============ 菜单栏（保持存在，视觉弱化融入） ============ */
QMenuBar {{
    background: {SURFACE};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 2px 10px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
    color: {TEXT_MUTED};
    border-radius: 4px;
}}
QMenuBar::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_DARK}; }}
QMenu {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{ padding: 6px 20px; color: {TEXT_SECONDARY}; border-radius: 4px; }}
QMenu::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_DARK}; }}

/* ============ 左侧导航 ============ */
QFrame#sidebar {{
    background: {SURFACE};
    border: none;
    border-right: 1px solid {BORDER};
}}
QLabel#brandMark {{
    background: {PRIMARY};
    color: #FFFFFF;
    border-radius: 8px;
    font-size: 15px;
    font-weight: 700;
}}
QLabel#brand {{
    color: {TEXT};
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 0.5px;
}}
QLabel#brandSub {{
    color: {TEXT_MUTED};
    font-size: 10px;
    letter-spacing: 1px;
}}
QLabel#navSection {{
    color: #8A94A4;
    font-size: 11px;
    letter-spacing: 1px;
    padding: 8px 4px 2px 4px;
}}
QPushButton#nav {{
    background: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0 6px 6px 0;
    text-align: left;
    padding: 9px 12px;
    color: #4A5563;
}}
QPushButton#nav:hover {{ background: #F6F7F9; color: {TEXT}; }}
QPushButton#nav:checked {{
    background: {PRIMARY_SOFT};
    border-left: 3px solid {PRIMARY};
    color: {PRIMARY_DARK};
    font-weight: 600;
}}

/* ============ 顶部标题条（卡片化，替代硬分割线） ============ */
QFrame#topbar {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLabel#pageTitle {{ font-size: 17px; font-weight: 700; color: {TEXT}; }}
QLabel#crumb {{ color: {TEXT_MUTED}; font-size: 12px; }}
QLabel#badge {{
    background: {PRIMARY_SOFT};
    color: {PRIMARY_DARK};
    border: 1px solid #FFDCDD;
    border-radius: 12px;
    padding: 5px 14px;
    font-size: 12px;
}}

/* ============ 卡片 / 分区标题 ============ */
QFrame#card {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#accent {{ background: {PRIMARY}; border: none; border-radius: 2px; }}
QLabel#cardTitle {{ font-size: 13px; font-weight: 600; color: {TEXT}; }}
QLabel#h2 {{ font-size: 13px; font-weight: 600; color: {TEXT}; }}
QLabel#muted {{ color: {TEXT_MUTED}; font-size: 12px; }}

/* ============ 按钮 ============ */
QPushButton {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 7px 14px;
    color: {TEXT_SECONDARY};
    min-height: 18px;
}}
QPushButton:hover {{ background: {SURFACE_ALT}; border-color: #CBD3DE; }}
QPushButton:pressed {{ background: #EEF1F5; }}
QPushButton:disabled {{ color: #AEB6C2; background: #F6F7F9; border-color: #EDF0F4; }}
QPushButton#primary {{
    background: {PRIMARY};
    color: #FFFFFF;
    border: 1px solid {PRIMARY};
    font-size: 14px;
    font-weight: 600;
    padding: 8px 20px;
}}
QPushButton#primary:hover {{ background: {PRIMARY_DARK}; border-color: {PRIMARY_DARK}; }}
QPushButton#primary:pressed {{ background: #D63C42; }}
QPushButton#ghost {{
    background: transparent;
    color: {PRIMARY_DARK};
    border: 1px solid #FFC9CB;
}}
QPushButton#ghost:hover {{ background: {PRIMARY_SOFT}; }}

/* ============ 输入控件 ============ */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox {{
    background: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 7px 10px;
    color: {TEXT};
    selection-background-color: #FFD9DB;
    selection-color: {TEXT};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
    border: 1px solid {PRIMARY};
}}
/* 禁用态：明显灰化，避免看起来仍可编辑 */
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled {{
    background: #F5F6F8;
    color: #A8B0BC;
    border-color: #EDF0F4;
}}
QCheckBox:disabled, QLabel:disabled {{ color: #A8B0BC; }}
QComboBox {{ min-height: 20px; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    border: 1px solid {BORDER};
    background: {SURFACE};
    selection-background-color: {PRIMARY_SOFT};
    selection-color: {PRIMARY_DARK};
    padding: 2px;
}}
/* 运行日志：次级面 + 极淡边框，融入白卡片而非“白上套白框” */
QPlainTextEdit#log {{
    background: {SURFACE_ALT};
    border: 1px solid #EEF1F5;
    border-radius: 6px;
    padding: 8px;
    color: #5A6473;
    font-size: 12px;
}}

/* ============ 复选框（扁平方块） ============ */
QCheckBox {{ spacing: 7px; color: {TEXT_SECONDARY}; }}
QCheckBox::indicator {{
    width: 15px; height: 15px;
    border: 1px solid #C9D0DC;
    border-radius: 3px;
    background: {SURFACE};
}}
QCheckBox::indicator:hover {{ border-color: {PRIMARY}; }}
QCheckBox::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
}}

/* ============ 标签页 ============ */
QTabBar::tab {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 2px 5px 2px;
    margin-right: 24px;
    color: {TEXT_MUTED};
}}
QTabBar::tab:selected {{ color: {PRIMARY_DARK}; border-bottom: 2px solid {PRIMARY}; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

/* ============ 表格 ============ */
QTableWidget {{
    background: {SURFACE};
    alternate-background-color: {SURFACE_ALT};
    gridline-color: transparent;
    border: 1px solid {BORDER};
    border-radius: 8px;
    selection-background-color: {PRIMARY_SOFT};
    selection-color: {TEXT};
}}
QTableWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid #F2F4F7;
}}
QTableWidget::item:selected {{ background: {PRIMARY_SOFT}; color: {TEXT}; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{
    background: {SURFACE};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 9px 8px;
    font-weight: 600;
    color: {TEXT_MUTED};
}}

/* ============ 滚动条（扁平） ============ */
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #D3D9E2; border-radius: 4px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: #B9C2D0; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #D3D9E2; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* ============ 分组框（设置页） ============ */
QGroupBox {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px 12px 10px 12px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
    color: {PRIMARY_DARK};
    font-size: 13px;
}}

/* ============ 分隔条（透明留白，替代硬线） ============ */
QSplitter {{ background: transparent; }}
QSplitter::handle:vertical {{ height: 10px; background: transparent; }}
QSplitter::handle:horizontal {{ width: 10px; background: transparent; }}

/* ============ 提示气泡 ============ */
QToolTip {{
    background: #2B3340;
    color: #E8ECF2;
    border: none;
    padding: 5px 8px;
    border-radius: 4px;
}}
"""


def card_header(text: str):
    """卡片标题行：红色短竖条 + 标题，建立清晰的视觉层级。"""
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    bar = QFrame()
    bar.setObjectName("accent")
    bar.setFixedSize(3, 13)
    label = QLabel(text)
    label.setObjectName("cardTitle")
    h.addWidget(bar)
    h.addWidget(label)
    h.addStretch(1)
    return row


def apply(app_or_widget) -> None:
    """把主题样式应用到 QApplication 或任意 QWidget。"""
    app_or_widget.setStyleSheet(STYLESHEET)
