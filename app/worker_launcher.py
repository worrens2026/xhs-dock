"""打包态 worker 入口：只分发到小红书 worker。

开发态不用此文件（调度器直接用 sys.executable -m app.workers.xhs_worker）。
打包后生成 xhs_worker.exe，指向本脚本。
"""
from __future__ import annotations

import sys
from pathlib import Path


def _hide_console_window() -> None:
    """隐藏 worker 自动弹出的控制台窗口；stdout 管道仍可正常输出 JSON 协议。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass


_hide_console_window()

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def main() -> int:
    from app.workers.xhs_worker import main as worker_main
    return worker_main()


if __name__ == "__main__":
    sys.exit(main())
