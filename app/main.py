"""xhs-dock 入口。"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

# 确保项目根在 sys.path（支持直接运行与打包）
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from PySide6.QtWidgets import QApplication
from app.gui.main_window import MainWindow


def _install_error_log() -> None:
    """--windowed 打包后没有控制台，把未捕获异常写入日志文件便于排错。"""
    def hook(exc_type, exc, tb):
        try:
            from app.core.config import config_dir
            log = config_dir() / "error.log"
            with open(log, "a", encoding="utf-8") as f:
                f.write("".join(traceback.format_exception(exc_type, exc, tb)))
                f.write("\n" + "=" * 60 + "\n")
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def main() -> int:
    _install_error_log()
    app = QApplication(sys.argv)
    app.setApplicationName("xhs-dock")
    app.setOrganizationName("xhs-dock")
    # 统一扁平化主题：作用于整个应用，弹出的对话框自动继承
    from app.gui.theme import apply as apply_theme
    apply_theme(app)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
