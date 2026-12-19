"""Worker 调度：QProcess 串行执行 worker 脚本，解析其 JSON 行协议。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal, Slot

from .config import config_path
from .task import (
    Task,
    STATUS_RUNNING,
    STATUS_SUCCESS,
    STATUS_FAILED,
    STATUS_CANCELLED,
)


class WorkerManager(QObject):
    """串行任务队列；每个任务一个独立 Python 子进程，避免下载模块全局状态冲突。"""

    task_updated = Signal(object)      # Task
    log_message = Signal(str, str)     # level, message
    all_finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue: list[Task] = []
        self._current: Optional[Task] = None
        self._proc: Optional[QProcess] = None
        self._buffer = ""

    # ---------- public ----------
    def enqueue(self, tasks: list[Task]) -> None:
        self._queue.extend(tasks)
        self.log_message.emit("info", f"已加入 {len(tasks)} 个任务")
        self._start_next()

    def cancel_current(self) -> None:
        if self._proc and self._proc.state() == QProcess.ProcessState.Running:
            self.log_message.emit("warn", "正在取消当前任务…")
            self._proc.terminate()
            if not self._proc.waitForFinished(3000):
                self._proc.kill()
                self._proc.waitForFinished(2000)

    @property
    def is_busy(self) -> bool:
        return self._current is not None

    def app_root(self) -> Path:
        import sys
        if getattr(sys, "frozen", False):
            # 打包态：主程序 exe 位于交付根；若 exe 在子目录则向上找运行模块
            exe_dir = Path(sys.executable).resolve().parent
            if (exe_dir / "runtime").is_dir():
                return exe_dir
            parent = exe_dir.parent
            if (parent / "runtime").is_dir():
                return parent
            return exe_dir
        # 开发态：worker_manager.py -> core -> app -> 项目根
        return Path(__file__).resolve().parent.parent.parent

    def find_worker_exe(self, platform: str) -> Path | None:
        """打包态查找对应平台的 worker exe（位于 workers/ 共享目录）。"""
        import sys
        if not getattr(sys, "frozen", False):
            return None
        name = {
            "xhs": "xhs_worker.exe",
            "webarchive": "web_archive_worker.exe",
        }.get(platform)
        if not name:
            return None
        root = self.app_root()
        # 新布局：workers/ 共享目录
        for sub in ["workers", platform]:
            cand = root / sub / name
            if cand.exists():
                return cand
        # 兜底：递归找
        for p in root.rglob(name):
            return p
        return None

    # ---------- private ----------
    def _start_next(self) -> None:
        if self._current is not None or not self._queue:
            if not self._queue and self._current is None:
                self.all_finished.emit()
            return
        task = self._queue.pop(0)
        self._current = task
        task.status = STATUS_RUNNING
        task.progress = 0
        self.task_updated.emit(task)

        worker = {
            "xhs": "app.workers.xhs_worker",
            "webarchive": "app.workers.web_archive_worker",
        }.get(task.platform, "app.workers.xhs_worker")

        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.readyReadStandardError.connect(self._on_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)

        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUTF8", "1")
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(self.app_root()))
        # 打包态用独立 worker exe；开发态用当前解释器 -m 模块
        frozen_worker = self.find_worker_exe(task.platform)
        # 关键：把 GUI 配置传给 worker，否则 worker 回退到默认的 C 盘下载目录
        common_args = [
            "--settings", str(config_path()),
            "--min-size", str(int(getattr(task, "min_size", 0) or 0)),
        ]
        if frozen_worker:
            py = str(frozen_worker)
            args = ["--url", task.url, "--platform", task.platform] + common_args
        else:
            py = sys.executable
            args = ["-m", worker, "--url", task.url, "--platform", task.platform] + common_args
        self._proc = proc
        proc.start(py, args)
        self.log_message.emit("info", f"启动 {task.platform_label} 任务：{task.url}")

    def _emit_json_lines(self, data: str) -> None:
        self._buffer += data
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                self.log_message.emit("info", line)
                continue
            self._handle_message(msg)

    def _handle_message(self, msg: dict) -> None:
        if not self._current:
            return
        t = self._current
        typ = msg.get("type")
        if typ == "log":
            self.log_message.emit(msg.get("level", "info"), str(msg.get("message", "")))
        elif typ == "status":
            self.log_message.emit("info", f"阶段：{msg.get('stage', '')}")
        elif typ == "progress":
            try:
                t.progress = int(msg.get("percent", t.progress))
            except (TypeError, ValueError):
                pass
            self.task_updated.emit(t)
        elif typ == "result":
            t.status = STATUS_SUCCESS
            t.title = str(msg.get("title", ""))
            t.files = list(msg.get("files", []))
            t.download_root = str(msg.get("download_root", ""))
            t.progress = 100
            self.task_updated.emit(t)
            self.log_message.emit("info", f"完成：{t.title or t.url}（{len(t.files)} 个文件）")
        elif typ == "error":
            t.status = STATUS_FAILED
            t.message = str(msg.get("message", ""))
            self.task_updated.emit(t)
            self.log_message.emit("error", t.message)

    @Slot()
    def _on_stdout(self) -> None:
        if not self._proc:
            return
        raw = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
        self._emit_json_lines(raw)

    @Slot()
    def _on_stderr(self) -> None:
        if not self._proc:
            return
        raw = bytes(self._proc.readAllStandardError()).decode("utf-8", "replace")
        for line in raw.splitlines():
            if line.strip():
                self.log_message.emit("warn", line.strip())

    @Slot(int, QProcess.ExitStatus)
    def _on_finished(self, exit_code: int, exit_status) -> None:
        t = self._current
        self._current = None
        if self._buffer.strip():
            self._emit_json_lines("\n" + self._buffer + "\n")
            self._buffer = ""
        if t and t.status == STATUS_RUNNING:
            if exit_code == 0:
                t.status = STATUS_SUCCESS
                t.progress = 100
            else:
                t.status = STATUS_FAILED
                t.message = f"worker 退出码 {exit_code}"
            self.task_updated.emit(t)
        if self._proc:
            self._proc.deleteLater()
            self._proc = None
        self._start_next()

    @Slot(object)
    def _on_error(self, error) -> None:
        self.log_message.emit("error", f"进程错误：{error}")
