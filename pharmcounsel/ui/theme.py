"""界面层主题：样式表加载、令牌取值、等宽数字字体与降级动效。

界面代码里不出现裸色值与裸字号 —— 颜色、字号、间距、圆角一律走
``design-system/default/tokens.json``，样式表走生成的 ``theme.qss``。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..tokens import PROJECT_ROOT, tokens

#: 生成的样式表
QSS_PATH = PROJECT_ROOT / "theme.qss"

#: 图标目录（24×24 线性 SVG，描边色取自令牌）
ICON_DIR = PROJECT_ROOT / "assets" / "icons"

#: QSS 里的相对图标路径需要改成绝对路径，否则 Qt 按应用目录解析找不到文件
ICON_URL_RE = re.compile(r"url\((assets/[^)]+)\)")


def resolve_icon_urls(qss: str, root: Path = PROJECT_ROOT) -> str:
    """把 QSS 里的相对图标路径改成绝对路径。"""
    return ICON_URL_RE.sub(lambda m: 'url("' + str(root / m.group(1)) + '")', qss)


@lru_cache(maxsize=1)
def stylesheet() -> str:
    """加载并展开图标路径后的样式表。"""
    return resolve_icon_urls(QSS_PATH.read_text(encoding="utf-8"))


def apply_theme(app) -> None:
    """给 ``QApplication`` 装上样式表。"""
    app.setStyleSheet(stylesheet())


def token(name: str) -> str:
    """取单个令牌值。"""
    return tokens()[name]


def color(name: str) -> QColor:
    """取令牌色值。"""
    return QColor(tokens()[name])


def font_families(name: str) -> List[str]:
    """把字体栈令牌拆成 Qt 认识的字体族列表。"""
    raw = tokens()[name]
    return [part.strip().strip('"') for part in raw.split(",") if part.strip()]


def _point_size(token_name: str) -> float:
    """字号令牌（形如 ``10.5pt``）转成磅值。"""
    return float(tokens()[token_name].replace("pt", "").strip())


#: CSS 字重 → Qt 字重枚举（Qt 的 0–1000 与 CSS 的 100–900 不是一套刻度）
_QT_WEIGHTS = {
    "fontWeight.regular": QFont.Weight.Normal,
    "fontWeight.medium": QFont.Weight.Medium,
    "fontWeight.semibold": QFont.Weight.DemiBold,
}


def ui_font(size_token: str = "fontSize.base", weight_token: str = "fontWeight.regular") -> QFont:
    """界面正文字体。"""
    font = QFont()
    font.setFamilies(font_families("font.sansQt"))
    font.setPointSize(_point_size(size_token))
    font.setWeight(_QT_WEIGHTS[weight_token])
    return font


def numeric_font(size_token: str = "fontSize.sm") -> QFont:
    """数值列字体：秒数、金额、编码走等宽，避免跳字。"""
    font = QFont()
    font.setFamilies(font_families("font.monoQt"))
    font.setPointSize(_point_size(size_token))
    return font


def reduced_motion_ms() -> int:
    """降级动效时长（毫秒）。

    系统开启「减少动态效果」时，界面层把所有过渡时长换成这个值，
    即过渡瞬时完成；进度条仍保留（进度是信息，不是装饰）。
    """
    return int(tokens()["motion.reduced"].replace("ms", "").strip())


def duration_ms(level: str) -> int:
    """动效四档时长（120 / 180 / 240 / 320）。"""
    return int(tokens()["duration." + level].replace("ms", "").strip())


@lru_cache(maxsize=32)
def icon(name: str, size: int = 16) -> QIcon:
    """按图标名取图标。

    图标是 24×24 的线性 SVG，描边色已在生成期取自令牌；
    这里用 ``QSvgRenderer`` 按目标像素渲染，避免直接 ``QIcon(svg)``
    在高 DPI 下被缩放糊掉。
    """
    path = ICON_DIR / (name + ".svg")
    if not path.exists():
        raise FileNotFoundError(f"缺少图标：{path}")
    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        raise ValueError(f"图标不是合法 SVG：{path}")
    ratio = 2  # 按 2 倍像素密度渲染，高 DPI 下依然清晰
    pixmap = QPixmap(QSize(size * ratio, size * ratio))
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return QIcon(pixmap)


def px(token_name: str) -> int:
    """把像素长度令牌取成整数。"""
    return int(float(tokens()[token_name].replace("px", "").strip()))


def pt(token_name: str) -> float:
    """把磅值令牌取成浮点数。"""
    return _point_size(token_name)


def paint_pill(
    painter: QPainter,
    rect,
    text: str,
    foreground_token: str,
    background_token: str,
    radius_token: str = "radius.pill",
    font: Optional[QFont] = None,
) -> None:
    """画一个语义色胶囊（判定值用）。

    颜色只是辅助，胶囊里同时有文字 —— 满足 WCAG 1.4.1。
    """
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setBrush(color(background_token))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(rect, px(radius_token), px(radius_token))
    painter.setPen(color(foreground_token))
    if font is not None:
        painter.setFont(font)
    painter.drawText(rect, Qt.AlignCenter, text)
    painter.restore()


def token_map() -> Dict[str, str]:
    """令牌表快照（给需要批量取值的场合用）。"""
    return dict(tokens())
