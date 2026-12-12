"""UI 状态打磨：加载 / 空 / 错三态、焦点可见、禁用按压与三处动效。

本模块把 :mod:`errors_ui`、:mod:`workers`、:mod:`motion` 接到主屏窗口上：

- 加载态：线程池跑任务，进度条 + 可取消，界面不阻塞；
- 空态：给下一步动作（打开投递目录），不是一块空白；
- 错态：按错误码给文案，「复制诊断」把排障信息放进剪贴板；
- 焦点与禁用/按压态由 ``theme.qss`` 的 :focus/:disabled/:pressed 承担；
- 动效只有三处，系统降级时时长归零。
"""

from __future__ import annotations

from typing import Callable, Mapping, Optional

from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication

from ..errors import PharmCounselError
from . import theme
from .errors_ui import ErrorCopy, copy_for, format_diagnostic
from .motion import MotionController
from .states import STATE_EMPTY, STATE_ERROR, STATE_LOADING
from .workers import LoadingController, TaskFn


class PolishController(QObject):
    """主屏三态与打磨细节的接线控制器。"""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.motion = MotionController(self)
        self.loading = LoadingController(window.panel, self)
        self.last_diagnostic: str = ""
        self._empty_action: Optional[Callable[[], None]] = None

        self.window.panel.action_clicked.connect(self._on_panel_action)
        self.window.panel.diagnose_clicked.connect(self.copy_diagnostic)
        self.loading.cancelled.connect(self._forward_cancel)

    # -- 加载态 -----------------------------------------------------------
    def show_loading(
        self,
        task: TaskFn,
        total: int = 100,
        cancel_label: str = "取消本次转写",
    ):
        """启动可取消的异步任务，进度进面板，主线程不阻塞。"""
        self.window.set_state(STATE_LOADING)
        self.window.panel.action.setText(cancel_label)
        self.window.panel.action.setVisible(True)
        self.window.panel.set_diagnose_visible(False)
        worker = self.loading.start(task, total=total)
        self.motion.fade_in(self.window.panel, "panel_switch")
        return worker

    def _forward_cancel(self) -> None:
        """被取消后把面板动作文案改回重试。"""
        self.window.panel.action.setText("重试这一笔")

    def cancel_loading(self) -> bool:
        return self.loading.cancel()

    # -- 空态 -------------------------------------------------------------
    def show_empty(self, action: Optional[Callable[[], None]] = None) -> None:
        """无待核对笔：给下一步动作，而不是空白。"""
        self._empty_action = action
        self.window.set_state(STATE_EMPTY)
        self.motion.fade_in(self.window.panel, "panel_switch")

    # -- 错态 -------------------------------------------------------------
    def show_error(
        self,
        error: PharmCounselError | str,
        context: Optional[Mapping[str, object]] = None,
        *,
        retries: int = 0,
        elapsed_s: float = 0.0,
    ) -> ErrorCopy:
        """按错误码给文案，并挂上「一键复制诊断」。"""
        spec = copy_for(error)
        self.last_diagnostic = format_diagnostic(
            error, context, retries=retries, elapsed_s=elapsed_s
        )
        self.window.set_error(spec.title, spec.description)
        self.window.panel.action.setText(spec.action)
        self.window.panel.action.setVisible(True)
        self.window.panel.set_diagnose_visible(True)
        self.motion.fade_in(self.window.panel, "panel_switch")
        return spec

    def copy_diagnostic(self) -> str:
        """把诊断文本放进系统剪贴板，返回实际复制的内容。"""
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.last_diagnostic)
        return self.last_diagnostic

    # -- 汇总刷新的第三处动效 ---------------------------------------------
    def refresh_summary(self) -> None:
        self.window.refresh_summary()
        self.motion.fade_in(self.window.summary, "summary_refresh")

    # -- 回执展开的第一处动效 ---------------------------------------------
    def animate_receipt(self) -> None:
        self.motion.fade_in(self.window.receipt.detail, "receipt_expand")

    # -- 面板动作分发 -----------------------------------------------------
    def _on_panel_action(self) -> None:
        if self.loading._current is not None:
            self.cancel_loading()
            return
        if self._empty_action is not None and self.window.body.currentIndex() == 1:
            self._empty_action()

    def focus_contract(self) -> dict:
        """焦点可见与禁用/按压态的契约（样式表承担，这里只承诺覆盖）。"""
        return {
            "focus": ":focus" in theme.stylesheet(),
            "pressed": ":pressed" in theme.stylesheet(),
            "disabled": ":disabled" in theme.stylesheet(),
        }
