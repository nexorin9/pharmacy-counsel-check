"""加载态的异步执行体：转写在线程池里跑，界面不阻塞、可取消。

Qt 主线程只接进度 / 完成信号；真正的活儿在 ``QRunnable`` 里做。
取消用 ``threading.Event`` 协作式停止（不强杀线程），保证不会在写状态库的
半途被截断 —— 强杀线程会破坏「失败零副作用」的纪律。
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

#: 可取消的转写任务：step(progress) 返回下一进度，抛异常即失败
TaskFn = Callable[[Callable[[int], None]], int]


class _WorkerSignals(QObject):
    progress = Signal(int)
    finished = Signal(bool, str)
    cancelled = Signal()


class CancelableTask(QRunnable):
    """跑一段可取消、可报进度的活儿。"""

    def __init__(self, task: TaskFn, total: int = 100):
        super().__init__()
        self.signals = _WorkerSignals()
        self._task = task
        self._total = total
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:
        if self._cancel.is_set():
            self.signals.cancelled.emit()
            return

        def report(value: int) -> None:
            if not self._cancel.is_set():
                self.signals.progress.emit(int(value))

        try:
            final = self._task(report)
        except Exception as exc:  # 失败路径不抛到主线程，转成完成信号
            self.signals.finished.emit(False, str(exc))
            return
        if self._cancel.is_set():
            self.signals.cancelled.emit()
            return
        self.signals.progress.emit(int(final if final else self._total))
        self.signals.finished.emit(True, "")


class LoadingController(QObject):
    """把线程池任务接到状态面板的进度条与取消按钮上。"""

    cancelled = Signal()

    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self.panel = panel
        self.pool = QThreadPool()
        self._current: Optional[CancelableTask] = None
        self.last_progress = 0
        self.cancel_count = 0
        self.finished_ok: Optional[bool] = None

    def start(self, task: TaskFn, total: int = 100) -> CancelableTask:
        """启动一个任务；进度与完成信号自动接到面板。"""
        self.last_progress = 0
        self.finished_ok = None
        self.panel.progress.setRange(0, max(1, total))
        self.panel.progress.setValue(0)
        worker = CancelableTask(task, total=total)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.finished.connect(self._on_finished)
        worker.signals.cancelled.connect(self._on_cancelled)
        self._current = worker
        self.pool.start(worker)
        return worker

    def _on_progress(self, value: int) -> None:
        self.last_progress = value
        self.panel.progress.setValue(value)

    def _on_finished(self, ok: bool, message: str) -> None:
        self.finished_ok = ok
        self._current = None

    def _on_cancelled(self) -> None:
        self.cancel_count += 1
        self._current = None
        self.cancelled.emit()

    def cancel(self) -> bool:
        """请求取消当前任务；没有在跑的任务时返回 False。"""
        if self._current is None:
            return False
        self._current.cancel()
        return True

    def wait(self, timeout_ms: int = 3000) -> bool:
        """等待线程池空闲（测试与窗口关闭时用）。"""
        return self.pool.waitForDone(timeout_ms)


def steady_task(step_ms: float = 0.005, steps: int = 10) -> TaskFn:
    """测试替身：按固定节奏推进进度，可被取消。不用于生产转写。"""

    def task(report) -> int:
        for index in range(1, steps + 1):
            time.sleep(step_ms)
            report(index)
        return steps

    return task
