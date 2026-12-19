"""打包态网页存档 worker 入口：指向 web_archive_worker。

开发态不用此文件（调度器直接用 sys.executable -m app.workers.web_archive_worker）。
打包后生成 web_archive_worker.exe。
"""
from __future__ import annotations

import sys
from pathlib import Path


def _hide_console_window() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


_hide_console_window()
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def main() -> int:
    from app.workers.web_archive_worker import main as worker_main
    return worker_main()


if __name__ == "__main__":
    sys.exit(main())
