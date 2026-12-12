"""托盘常驻：关掉主窗不退出，投递目录监听继续跑。

窗口工位机的使用习惯是「最小化到托盘，来一笔弹一下」。 ``QSystemTrayIcon``
在离屏测试里不可用，因此这里把「托盘能力」与「菜单动作」分开：能力探测
失败时对象仍可构造、菜单仍可点，只是不显示系统图标 —— 不让无托盘环境
把主程序的启动路径卡死。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .ui import theme


class TrayIcon(QObject):
    """系统托盘图标与右键菜单。"""

    show_window_requested = Signal()
    retry_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._available = bool(QSystemTrayIcon.isSystemTrayAvailable())
        self._icon: Optional[QSystemTrayIcon] = None
        self.menu = self._build_menu()
        if self._available:
            self._icon = QSystemTrayIcon(self._tray_icon(), self)
            self._icon.setContextMenu(self.menu)
            self._icon.setToolTip("门诊药房用药交代要素核验 · 投递目录监听中")
            self._icon.activated.connect(self._on_activated)

    @staticmethod
    def _tray_icon() -> QIcon:
        """图标走图标库的 SVG（不用 emoji，不用 PNG 缩放）。"""
        return theme.icon("inbox", 20)

    def _build_menu(self) -> QMenu:
        menu = QMenu()
        self.action_show = menu.addAction("打开主屏")
        self.action_retry = menu.addAction("重新核对失败笔")
        menu.addSeparator()
        self.action_quit = menu.addAction("退出")
        self.action_show.triggered.connect(self.show_window_requested.emit)
        self.action_retry.triggered.connect(self.retry_requested.emit)
        self.action_quit.triggered.connect(self.quit_requested.emit)
        return menu

    def _on_activated(self, reason) -> None:
        """双击托盘图标唤回主屏；单击上下文菜单交给 QMenu。"""
        if reason in (
            QSystemTrayIcon.DoubleClick,
            QSystemTrayIcon.Trigger,
        ):
            self.show_window_requested.emit()

    @property
    def available(self) -> bool:
        return self._available

    def show(self) -> bool:
        """显示托盘图标；无托盘环境返回 False 但不抛错。"""
        if self._icon is None:
            return False
        self._icon.show()
        return True

    def hide(self) -> None:
        if self._icon is not None:
            self._icon.hide()

    def notify(self, title: str, message: str) -> bool:
        """来一笔或失败时给系统通知；无托盘环境静默降级。"""
        if self._icon is None or not self._available:
            return False
        self._icon.showMessage(title, message)
        return True
