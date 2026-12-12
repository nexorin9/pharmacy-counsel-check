"""限三处的动效与 reduced-motion 降级。

动效只放在三个落点（回执条展开、状态面板切换、汇总数字刷新），
时长一律取 ``design-system/default/tokens.json`` 的 ``duration.*``；
系统开启「减少动态效果」时全部降到 0（瞬时完成，不保留缓动）。
Qt 没有 ``@media (prefers-reduced-motion)``，等价实现是把
``QPropertyAnimation`` 的 duration 设为 ``theme.reduced_motion_ms()``。
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect

from . import theme

#: 动效三处落点（再多就是装饰）
MOTION_SLOTS: tuple = ("receipt_expand", "panel_switch", "summary_refresh")

#: 落点 → 令牌时长档位（1=120ms / 2=180ms / 3=240ms）
SLOT_DURATION_LEVEL: Dict[str, str] = {
    "receipt_expand": "2",
    "panel_switch": "3",
    "summary_refresh": "1",
}

#: 外部降级开关（自动化测试用，生产走系统设置与令牌）
REDUCED_MOTION_ENV = "PHARMCOUNSEL_REDUCED_MOTION"


def system_prefers_reduced_motion() -> bool:
    """是否走降级：显式开关优先，否则看令牌的降级档。"""
    override = os.environ.get(REDUCED_MOTION_ENV)
    if override is not None:
        return override.strip().lower() in {"1", "true", "yes"}
    return theme.reduced_motion_ms() == 0


class MotionController(QObject):
    """三处动效的单一入口，负责降级与启停。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.reduced = system_prefers_reduced_motion()
        self._animations: List[QPropertyAnimation] = []

    def duration(self, slot: str) -> int:
        """某个落点的时长（毫秒）；降级时为 0。"""
        if slot not in MOTION_SLOTS:
            raise KeyError(f"未登记的动效落点：{slot}")
        if self.reduced:
            return theme.reduced_motion_ms()
        return theme.duration_ms(SLOT_DURATION_LEVEL[slot])

    def fade_in(self, widget, slot: str) -> QPropertyAnimation:
        """给控件做一次透明度入场（0 → 1），记录到活动动画表。"""
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(self.duration(slot))
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.start()
        self._animations.append(animation)
        return animation

    def active_animations(self) -> List[QPropertyAnimation]:
        return list(self._animations)

    def stop_all(self) -> None:
        for animation in self._animations:
            animation.stop()
        self._animations.clear()
