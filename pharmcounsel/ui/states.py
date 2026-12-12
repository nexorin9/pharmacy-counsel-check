"""界面状态词表：交互五态 + 屏幕三态 + 判定四值的文案与图标。

界面层所有状态都从这里取，状态名不散落在各个控件里 ——
「这个界面现在处于什么状态」在词表里能一眼看全。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

# --------------------------------------------------------------------------- 交互五态

#: 默认态
STATE_DEFAULT = "default"
#: 悬停态
STATE_HOVER = "hover"
#: 按下态
STATE_PRESSED = "pressed"
#: 焦点可见态
STATE_FOCUS = "focus"
#: 禁用态
STATE_DISABLED = "disabled"

#: 交互五态（由样式表承担：hover / pressed / focus / disabled）
INTERACTION_STATES: Tuple[str, ...] = (
    STATE_DEFAULT,
    STATE_HOVER,
    STATE_PRESSED,
    STATE_FOCUS,
    STATE_DISABLED,
)

# --------------------------------------------------------------------------- 屏幕三态

#: 加载态（转写进行中）
STATE_LOADING = "loading"
#: 空态（没有待核对的笔）
STATE_EMPTY = "empty"
#: 错态（按错误码给文案）
STATE_ERROR = "error"

#: 屏幕三态（由界面层承担：整屏换内容）
SCREEN_STATES: Tuple[str, ...] = (STATE_LOADING, STATE_EMPTY, STATE_ERROR)

#: 七态全集（交互五态 + 屏幕三态中互不重复的部分）
ALL_STATES: Tuple[str, ...] = INTERACTION_STATES + SCREEN_STATES


# --------------------------------------------------------------------------- 判定四值


@dataclass(frozen=True)
class VerdictStyle:
    """一个判定值的文案与图标。

    颜色只是辅助，**必须同时给图标与文字**（WCAG 1.4.1）。
    """

    key: str
    label: str
    hint: str
    icon: str
    foreground: str
    background: str

    @property
    def foreground_token(self) -> str:
        return "verdict." + self.key

    @property
    def background_token(self) -> str:
        return self.background


#: 判定四值 → 语义四色一一对应
VERDICT_STYLES: Dict[str, VerdictStyle] = {
    "hit": VerdictStyle(
        key="hit",
        label="命中",
        hint="这一项药师交代到了",
        icon="circle-check",
        foreground="verdict.hit",
        background="color.success-bg",
    ),
    "miss": VerdictStyle(
        key="miss",
        label="漏项",
        hint="这一项该说没说",
        icon="circle-alert",
        foreground="verdict.miss",
        background="color.danger-bg",
    ),
    "conflict": VerdictStyle(
        key="conflict",
        label="冲突",
        hint="说的和本笔数据对不上，请药师确认",
        icon="alert-triangle",
        foreground="verdict.conflict",
        background="color.warning-bg",
    ),
    "unknown": VerdictStyle(
        key="unknown",
        label="未判定",
        hint="依据不足，不算漏项，请药师补齐",
        icon="circle-help",
        foreground="verdict.unknown",
        background="color.info-bg",
    ),
}

#: 判定值取不到时的兜底（按「未判定」处理，绝不按漏项处理）
DEFAULT_VERDICT = "unknown"


def verdict_style(key: str) -> VerdictStyle:
    """取判定值的样式；未知取值按「未判定」兜底。"""
    return VERDICT_STYLES.get(key, VERDICT_STYLES[DEFAULT_VERDICT])


# --------------------------------------------------------------------------- 屏幕三态文案


@dataclass(frozen=True)
class PanelSpec:
    """整屏状态面板的内容：图标 + 标题 + 说明 + 下一步动作。"""

    icon: str
    title: str
    description: str
    action: str = ""


#: 加载态：转写进行中
LOADING_PANEL = PanelSpec(
    icon="clock",
    title="正在转写这一段录音",
    description="识别说话人与句级时间戳，稍候即可看到这一笔的交代要素核对表。",
    action="取消本次转写",
)

#: 空态：没有待核对的笔
EMPTY_PANEL = PanelSpec(
    icon="inbox",
    title="当前没有待核对的笔",
    description="把当班窗口录音放进投递目录，或点下面的按钮选一段录音开始。",
    action="打开投递目录",
)

#: 错态：按错误码给文案（具体文案在任务 40 补齐错误码表）
ERROR_PANEL = PanelSpec(
    icon="rotate-cw",
    title="这一笔没能跑完",
    description="失败原因已记入诊断，点「复制诊断」把端点、耗时与错误码发给信息科。",
    action="重试这一笔",
)

#: 屏幕三态 → 面板
SCREEN_PANELS: Dict[str, PanelSpec] = {
    STATE_LOADING: LOADING_PANEL,
    STATE_EMPTY: EMPTY_PANEL,
    STATE_ERROR: ERROR_PANEL,
}


def panel_for(state: str) -> PanelSpec:
    """取屏幕状态的文案面板。"""
    return SCREEN_PANELS.get(state, EMPTY_PANEL)
