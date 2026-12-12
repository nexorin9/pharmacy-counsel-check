"""从设计令牌生成界面样式文件。

真源是 ``design-system/default/tokens.json``。本脚本把它展开成两份产物：

- ``design-system/default/tokens.css``：CSS 镜像（字号用 rem，供 Web 端与文档对照）
- ``theme.qss``：Qt 样式表（字号用 pt，覆盖十二类以上控件）

QSS 不支持 CSS 变量，所以 QSS 由令牌在构建期展开 —— 业务代码里不出现裸色值与裸字号，
改样式只改 ``tokens.json`` 再重跑本脚本。

用法::

    python3 scripts/build_theme.py            # 生成到项目内
    python3 scripts/build_theme.py --check    # 只校验生成物与令牌是否一致（CI 用）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
TOKENS_PATH = ROOT / "design-system" / "default" / "tokens.json"
CSS_PATH = ROOT / "design-system" / "default" / "tokens.css"
QSS_PATH = ROOT / "theme.qss"

sys.path.insert(0, str(ROOT))

from pharmcounsel.tokens import flatten_tokens  # noqa: E402  (令牌解析与运行期共用一份)

PLACEHOLDER_RE = re.compile(r"@([A-Za-z0-9_.\-]+)@")

#: CSS 变量名分组前缀（与 tokens.json 的一级分组对应）
CSS_PREFIX = {
    "color": "--color",
    "verdict": "--verdict",
    "font": "--font",
    "fontSize": "--font-size",
    "fontWeight": "--font-weight",
    "lineHeight": "--line-height",
    "space": "--space",
    "radius": "--radius",
    "size": "--size",
    "duration": "--duration",
    "easing": "--easing",
    "opacity": "--opacity",
    "motion": "--motion",
}


# --------------------------------------------------------------------------- 令牌读取


def load_tokens(path: Path = TOKENS_PATH) -> Dict[str, str]:
    """读取令牌真源并展开引用（解析实现见 pharmcounsel/tokens.py）。"""
    return flatten_tokens(json.loads(path.read_text(encoding="utf-8")))


# --------------------------------------------------------------------------- CSS 镜像


def _pt_to_rem(value: str) -> str:
    """pt → rem（1rem = 16px = 12pt）。"""

    match = re.match(r"^([\d.]+)pt$", value)
    if not match:
        return value
    return f"{round(float(match.group(1)) / 12.0, 4):g}rem"


def render_css(tokens: Dict[str, str]) -> str:
    lines: List[str] = [
        "/* tokens.css — 由 scripts/build_theme.py 从 design-system/default/tokens.json 生成。",
        " * 请改令牌真源，不要手改本文件。硬约束：uis/UI_BASELINE.md",
        " * 字号用 rem（1rem = 16px = 12pt），间距与圆角用 px。",
        " */",
        "",
        ":root {",
    ]
    for group, prefix in CSS_PREFIX.items():
        for path, value in tokens.items():
            if not path.startswith(group + "."):
                continue
            name = path[len(group) + 1:]
            css_value = _pt_to_rem(value) if group == "fontSize" else value
            lines.append(f"  {prefix}-{name}: {css_value};")
    lines += [
        "}",
        "",
        "/* 降级：用户系统开启「减少动态效果」时，所有动效时长归零，只保留透明度变化。",
        " * Qt 端等价实现见 pharmcounsel/ui/theme.py 的 reduced_motion()（读取 --motion-reduced）。",
        " */",
        "@media (prefers-reduced-motion: reduce) {",
        "  :root {",
    ]
    for path, value in tokens.items():
        if path.startswith("duration."):
            lines.append(f"    --{CSS_PREFIX['duration']}-{path.split('.', 1)[1]}: 0ms;")
    lines += [
        "  }",
        "}",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- QSS


QSS_TEMPLATE = """/* theme.qss — 由 scripts/build_theme.py 从 design-system/default/tokens.json 生成，请勿手改。
 *
 * 令牌真源：design-system/default/tokens.json      硬约束：uis/UI_BASELINE.md
 * 业务代码里不出现裸色值与裸字号；改样式先改令牌再重跑生成脚本。
 *
 * 三条纪律：
 * 1) 焦点态：每个可交互控件都有 :focus 规则（2px 焦点环，浅底用 ring，主色按钮用 ring-on-primary）。
 * 2) 数字等宽：Qt 无 tabular-nums，数值列改用等宽字体（font.mono），见 pharmcounsel/ui/theme.py 的 numeric_font()。
 * 3) 降级动效：prefers-reduced-motion 在 Qt 端等价于把所有 QPropertyAnimation 时长降到 0，
 *    时长令牌 motion.reduced = @motion.reduced@，由 theme.py 的 reduced_motion() 读取。
 *
 * 图标路径是相对项目根的 assets/icons/*.svg，由界面加载器在运行时解析为绝对路径
 * （QSS 的相对 url 按应用目录解析，直接 setStyleSheet 会找不到文件）。
 */

/* ---------------------------------------------------------------- 全局 */
QWidget {
    font-family: @font.sansQt@;
    font-size: @fontSize.base@;
    color: @color.text-primary@;
}
QMainWindow, QDialog, QWidget#pageRoot {
    background-color: @color.bg-page@;
}
QWidget#card, QFrame[role="card"] {
    background-color: @color.bg-card@;
    border: 1px solid @color.border@;
    border-radius: @radius.lg@;
}
QWidget#sidebar {
    background-color: @color.bg-card@;
    border-right: 1px solid @color.border@;
}

/* ---------------------------------------------------------------- 文字层级 */
QLabel {
    background: transparent;
    color: @color.text-primary@;
}
QLabel[role="pageTitle"] {
    font-size: @fontSize.2xl@;
    font-weight: @fontWeight.semibold@;
}
QLabel[role="sectionTitle"] {
    font-size: @fontSize.xl@;
    font-weight: @fontWeight.semibold@;
}
QLabel[role="blockTitle"] {
    font-size: @fontSize.lg@;
    font-weight: @fontWeight.medium@;
}
QLabel[role="body"] {
    font-size: @fontSize.base@;
}
QLabel[role="caption"] {
    font-size: @fontSize.xs@;
    color: @color.text-secondary@;
}
QLabel[role="2xs"] { font-size: @fontSize.2xs@; color: @color.text-secondary@; }
QLabel[role="xs"] { font-size: @fontSize.xs@; color: @color.text-secondary@; }
QLabel[role="sm"] { font-size: @fontSize.sm@; }
QLabel[role="base"] { font-size: @fontSize.base@; }
QLabel[role="lg"] { font-size: @fontSize.lg@; font-weight: @fontWeight.medium@; }
QLabel[role="xl"] { font-size: @fontSize.xl@; font-weight: @fontWeight.semibold@; }
QLabel[role="2xl"] { font-size: @fontSize.2xl@; font-weight: @fontWeight.semibold@; }
QLabel[role="metric"] {
    font-size: @fontSize.3xl@;
    font-weight: @fontWeight.semibold@;
}
QLabel[role="mono"], QLabel[role="seconds"] {
    font-family: @font.monoQt@;
    font-size: @fontSize.sm@;
}
QLabel[role="seconds"] {
    color: @color.text-secondary@;
}

/* 判定四值：颜色只是辅助，图标与文字必须同时出现（WCAG 1.4.1） */
QLabel[verdict="hit"] { color: @verdict.hit@; }
QLabel[verdict="miss"] { color: @verdict.miss@; }
QLabel[verdict="conflict"] { color: @verdict.conflict@; }
QLabel[verdict="unknown"] { color: @verdict.unknown@; }
QLabel[state="error"] { color: @color.danger@; font-size: @fontSize.xs@; }
QLabel[state="hint"] { color: @color.text-secondary@; font-size: @fontSize.xs@; }

/* ---------------------------------------------------------------- 按钮 */
QPushButton {
    background-color: @color.bg-card@;
    color: @color.text-primary@;
    border: 1px solid @color.border-strong@;
    border-radius: @radius.md@;
    padding: 0 16px;
    min-height: 34px;
    font-size: @fontSize.base@;
}
QPushButton:hover {
    background-color: @color.bg-muted@;
    border-color: @color.text-placeholder@;
}
QPushButton:pressed {
    background-color: @color.bg-subtle@;
    border-color: @color.border-strong@;
}
QPushButton:focus {
    border: 2px solid @color.ring@;
    padding: 0 15px;
    min-height: 33px;
}
QPushButton:disabled {
    color: @color.text-placeholder@;
    background-color: @color.bg-muted@;
    border-color: @color.border@;
}
QPushButton[variant="primary"] {
    background-color: @color.primary@;
    color: @color.on-primary@;
    border: 1px solid @color.primary@;
    font-weight: @fontWeight.medium@;
}
QPushButton[variant="primary"]:hover {
    background-color: @color.primary-hover@;
    border-color: @color.primary-hover@;
}
QPushButton[variant="primary"]:pressed {
    background-color: @color.primary-active@;
    border-color: @color.primary-active@;
}
QPushButton[variant="primary"]:focus {
    border: 2px solid @color.ring-on-primary@;
    padding: 0 15px;
    min-height: 33px;
}
QPushButton[variant="primary"]:disabled {
    background-color: @color.bg-muted@;
    color: @color.text-placeholder@;
    border-color: @color.border@;
}
QPushButton[variant="danger"] {
    background-color: @color.danger@;
    color: @color.on-primary@;
    border: 1px solid @color.danger@;
    font-weight: @fontWeight.medium@;
}
QPushButton[variant="danger"]:hover {
    background-color: @color.danger-bg@;
    color: @color.danger@;
}
QPushButton[variant="danger"]:focus {
    border: 2px solid @color.danger@;
    padding: 0 15px;
    min-height: 33px;
}
QPushButton[variant="ghost"] {
    background-color: transparent;
    border-color: transparent;
    color: @color.primary@;
}
QPushButton[variant="ghost"]:hover {
    background-color: @color.primary-subtle@;
}
QPushButton[variant="ghost"]:disabled {
    color: @color.text-placeholder@;
    background-color: transparent;
    border-color: transparent;
}

/* ---------------------------------------------------------------- 输入 */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background-color: @color.bg-card@;
    color: @color.text-primary@;
    border: 1px solid @color.border-strong@;
    border-radius: @radius.md@;
    padding: 0 10px;
    min-height: 34px;
    selection-background-color: @color.primary-subtle@;
    selection-color: @color.text-primary@;
}
QTextEdit, QPlainTextEdit {
    padding: 8px 10px;
    font-size: @fontSize.sm@;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: @color.text-placeholder@;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 2px solid @color.ring@;
    padding: 0 9px;
    min-height: 33px;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    background-color: @color.bg-muted@;
    color: @color.text-placeholder@;
    border-color: @color.border@;
}
QLineEdit[state="error"], QTextEdit[state="error"], QPlainTextEdit[state="error"] {
    border-color: @color.danger@;
}
QLineEdit[state="error"]:focus {
    border: 2px solid @color.danger@;
}
QLineEdit::placeholder, QTextEdit::placeholder {
    color: @color.text-placeholder@;
}
QComboBox {
    background-color: @color.bg-card@;
    color: @color.text-primary@;
    border: 1px solid @color.border-strong@;
    border-radius: @radius.md@;
    padding: 0 28px 0 10px;
    min-height: 34px;
}
QComboBox:hover {
    border-color: @color.text-placeholder@;
}
QComboBox:focus {
    border: 2px solid @color.ring@;
    padding: 0 27px 0 9px;
    min-height: 33px;
}
QComboBox:disabled {
    background-color: @color.bg-muted@;
    color: @color.text-placeholder@;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url(assets/icons/chevron-down.svg);
    width: 14px;
    height: 14px;
}
QComboBox QAbstractItemView {
    background-color: @color.bg-card@;
    border: 1px solid @color.border@;
    border-radius: @radius.md@;
    selection-background-color: @color.primary-subtle@;
    selection-color: @color.text-primary@;
}
QCheckBox, QRadioButton {
    color: @color.text-primary@;
    background: transparent;
    font-size: @fontSize.base@;
}
QCheckBox:disabled, QRadioButton:disabled {
    color: @color.text-placeholder@;
}
QCheckBox::indicator, QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid @color.border-strong@;
    border-radius: @radius.sm@;
    background-color: @color.bg-card@;
}
QRadioButton::indicator {
    border-radius: 8px;
}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {
    border-color: @color.primary@;
}
QCheckBox::indicator:checked {
    background-color: @color.primary@;
    border-color: @color.primary@;
    image: url(assets/icons/check.svg);
}
QCheckBox:focus, QRadioButton:focus {
    color: @color.ring@;
}
QCheckBox:focus::indicator, QRadioButton:focus::indicator {
    border: 2px solid @color.ring@;
}
QRadioButton::indicator:checked {
    background-color: @color.primary@;
    border-color: @color.primary@;
    image: url(assets/icons/dot.svg);
}

/* ---------------------------------------------------------------- 表格 */
QTableView {
    background-color: @color.bg-card@;
    alternate-background-color: @color.bg-subtle@;
    border: 1px solid @color.border@;
    border-radius: @radius.lg@;
    gridline-color: @color.border@;
    selection-background-color: @color.primary-subtle@;
    selection-color: @color.text-primary@;
    font-size: @fontSize.sm@;
}
QTableView::item {
    padding: 6px 8px;
    border: none;
}
QTableView::item:hover {
    background-color: @color.bg-muted@;
}
QTableView::item:selected {
    background-color: @color.primary-subtle@;
    color: @color.text-primary@;
}
QTableView:focus {
    border: 2px solid @color.ring@;
}
QTableView::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid @color.border-strong@;
    border-radius: @radius.sm@;
    background-color: @color.bg-card@;
}
QTableView::indicator:hover {
    border-color: @color.primary@;
}
QTableView::indicator:checked {
    background-color: @color.primary@;
    border-color: @color.primary@;
    image: url(assets/icons/check.svg);
}
QTableView::indicator:disabled {
    border-color: @color.border@;
    background-color: @color.bg-muted@;
}
QHeaderView {
    background-color: @color.bg-muted@;
    border: none;
}
QHeaderView::section {
    background-color: @color.bg-muted@;
    color: @color.text-secondary@;
    border: none;
    border-bottom: 1px solid @color.border@;
    padding: 8px;
    font-size: @fontSize.xs@;
    font-weight: @fontWeight.medium@;
}
QHeaderView::section:hover {
    color: @color.text-primary@;
}
QTableCornerButton::section {
    background-color: @color.bg-muted@;
    border: none;
}

/* ---------------------------------------------------------------- 列表 */
QListWidget {
    background-color: @color.bg-card@;
    border: 1px solid @color.border@;
    border-radius: @radius.lg@;
    padding: 4px;
    font-size: @fontSize.sm@;
}
QListWidget::item {
    padding: 8px 10px;
    border-radius: @radius.sm@;
    color: @color.text-primary@;
}
QListWidget::item:hover {
    background-color: @color.bg-muted@;
}
QListWidget::item:selected {
    background-color: @color.primary-subtle@;
    color: @color.text-primary@;
}
QListWidget:focus {
    border: 2px solid @color.ring@;
}

/* ---------------------------------------------------------------- 标签页 */
QTabWidget::pane {
    border: 1px solid @color.border@;
    border-radius: @radius.lg@;
    background-color: @color.bg-card@;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: @color.text-secondary@;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 16px;
    font-size: @fontSize.base@;
}
QTabBar::tab:hover {
    color: @color.text-primary@;
}
QTabBar::tab:selected {
    color: @color.primary@;
    border-bottom: 2px solid @color.primary@;
    font-weight: @fontWeight.medium@;
}
QTabBar::tab:focus {
    color: @color.primary@;
}

/* ---------------------------------------------------------------- 分组与状态 */
QGroupBox {
    border: 1px solid @color.border@;
    border-radius: @radius.lg@;
    margin-top: 16px;
    padding-top: 12px;
    background-color: @color.bg-card@;
    font-size: @fontSize.sm@;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: @color.text-secondary@;
    font-size: @fontSize.sm@;
    font-weight: @fontWeight.medium@;
}
QStatusBar {
    background-color: @color.bg-card@;
    color: @color.text-secondary@;
    border-top: 1px solid @color.border@;
    padding: 4px 12px;
    font-size: @fontSize.sm@;
}
QStatusBar::item {
    border: none;
}
QToolTip {
    background-color: @color.text-primary@;
    color: @color.text-inverse@;
    border: 1px solid @color.text-primary@;
    border-radius: @radius.sm@;
    padding: 6px 8px;
    font-size: @fontSize.sm@;
}

/* ---------------------------------------------------------------- 菜单 */
QMenu {
    background-color: @color.bg-card@;
    border: 1px solid @color.border@;
    border-radius: @radius.md@;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: @radius.sm@;
    color: @color.text-primary@;
}
QMenu::item:selected {
    background-color: @color.primary-subtle@;
}
QMenu::separator {
    height: 1px;
    background: @color.border@;
    margin: 4px 8px;
}
QToolBar {
    background-color: @color.bg-card@;
    border: none;
    border-bottom: 1px solid @color.border@;
    padding: 6px 12px;
}
QToolBar::separator {
    background: @color.border@;
    width: 1px;
    margin: 4px 8px;
}

/* ---------------------------------------------------------------- 滚动条与进度 */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: @color.border-strong@;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: @color.text-placeholder@;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: @color.border-strong@;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: @color.text-placeholder@;
}
QScrollBar::add-line, QScrollBar::sub-line {
    height: 0;
    width: 0;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}
QProgressBar {
    background-color: @color.bg-muted@;
    border: 1px solid @color.border@;
    border-radius: @radius.pill@;
    height: 14px;
    text-align: center;
    color: @color.text-secondary@;
    font-size: @fontSize.2xs@;
}
QProgressBar::chunk {
    background-color: @color.primary@;
    border-radius: @radius.pill@;
}
QFrame[frameShape="4"] {
    color: @color.border@;
    background-color: @color.border@;
    max-height: 1px;
    border: none;
}
QSplitter::handle {
    background-color: @color.border@;
    width: 1px;
}
QScrollArea {
    border: none;
    background: transparent;
}
QDialogButtonBox QPushButton {
    min-width: 88px;
}
"""


def render_qss(tokens: Dict[str, str]) -> str:
    missing: List[str] = []

    def _sub(match: "re.Match[str]") -> str:
        key = match.group(1)
        if key not in tokens:
            missing.append(key)
            return ""
        return tokens[key]

    text = PLACEHOLDER_RE.sub(_sub, QSS_TEMPLATE)
    if missing:
        raise KeyError("QSS 模板引用了未定义的令牌：" + ", ".join(sorted(set(missing))))
    return text


# --------------------------------------------------------------------------- 图标

#: 24×24 线性图标（Lucide 风格路径）。颜色一律取令牌，避免图标与样式脱钩。
ICON_PATHS: Dict[str, Dict[str, Any]] = {
    "chevron-down": {"color": "color.text-secondary", "body": '<path d="M6 9l6 6 6-6"/>'},
    "check": {"color": "color.on-primary", "body": '<path d="M20 6L9 17l-5-5"/>'},
    "dot": {"color": "color.on-primary", "body": '<circle cx="12" cy="12" r="4" fill="{color}" stroke="none"/>'},
    "circle-check": {
        "color": "verdict.hit",
        "body": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
    },
    "circle-alert": {
        "color": "verdict.miss",
        "body": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5"/><path d="M12 16h.01"/>',
    },
    "circle-help": {
        "color": "verdict.unknown",
        "body": '<circle cx="12" cy="12" r="9"/><path d="M9.6 9.5a2.5 2.5 0 0 1 4.9.8c0 1.7-2.5 2.2-2.5 3.7"/><path d="M12 17h.01"/>',
    },
    "alert-triangle": {
        "color": "verdict.conflict",
        "body": '<path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    },
    "clock": {"color": "color.text-secondary", "body": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'},
    "activity": {
        "color": "color.text-secondary",
        "body": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    },
    "user": {
        "color": "color.text-secondary",
        "body": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    },
    "users": {
        "color": "color.text-secondary",
        "body": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>'
                '<path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    },
    "inbox": {
        "color": "color.text-secondary",
        "body": '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/>'
                '<path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    },
    "folder-open": {
        "color": "color.primary",
        "body": '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>',
    },
    "clipboard-list": {
        "color": "color.text-secondary",
        "body": '<rect width="8" height="4" x="8" y="2" rx="1" ry="1"/>'
                '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>'
                '<path d="M12 11h4"/><path d="M12 16h4"/><path d="M8 11h.01"/><path d="M8 16h.01"/>',
    },
    "copy": {
        "color": "color.text-secondary",
        "body": '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/>'
                '<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    },
    "rotate-cw": {
        "color": "color.text-secondary",
        "body": '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/>'
                '<path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
    },
}

ICON_DIR = ROOT / "assets" / "icons"

ICON_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
    'fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">\n'
    "  {body}\n"
    "</svg>\n"
)


def render_icons(tokens: Dict[str, str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for name, spec in ICON_PATHS.items():
        color = tokens[spec["color"]]
        body = spec["body"].format(color=color)
        out[f"assets/icons/{name}.svg"] = ICON_TEMPLATE.format(color=color, body=body)
    return out


# --------------------------------------------------------------------------- 设计规范文档


def _pt_to_px(value: str) -> str:
    match = re.match(r"^([\d.]+)pt$", value)
    if not match:
        return value
    px = float(match.group(1)) * 4 / 3
    return ("%g" % round(px, 1)) + "px"


def _contrast(fg: str, bg: str) -> float:
    def luminance(value: str) -> float:
        raw = value.lstrip("#")
        channels = []
        for index in (0, 2, 4):
            channel = int(raw[index : index + 2], 16) / 255
            channels.append(channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4)
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    light, dark = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


COLOR_ROWS = [
    ("color.primary", "主色 · 深青", "主按钮、选中态、关键数字"),
    ("color.primary-hover", "主色悬停", "按钮悬停"),
    ("color.primary-active", "主色按下", "按钮按下"),
    ("color.primary-subtle", "主色浅底", "选中行、浅底强调"),
    ("color.on-primary", "主色之上文字", "主按钮文字"),
    ("color.bg-page", "页面背景", "窗口底色"),
    ("color.bg-card", "卡片背景", "内容区"),
    ("color.bg-muted", "弱底", "表头、次级分区"),
    ("color.bg-subtle", "更弱底", "表格隔行"),
    ("color.border", "分隔线", "1px hairline"),
    ("color.border-strong", "强边界", "输入框、悬停边界"),
    ("color.text-primary", "主文字", "正文，不用纯黑"),
    ("color.text-secondary", "次要文字", "说明、时间、来源"),
    ("color.text-placeholder", "占位文字", "仅 placeholder 与禁用态"),
    ("color.success", "语义 · 通过", "命中、已闭环"),
    ("color.warning", "语义 · 待确认", "冲突、临界"),
    ("color.danger", "语义 · 必须处理", "漏项、失败"),
    ("color.info", "语义 · 说明", "未判定、提示"),
    ("color.ring", "焦点环", "浅底焦点圈"),
    ("color.ring-on-primary", "主色上的焦点环", "主按钮聚焦"),
]


def render_design_md(tokens: Dict[str, str]) -> str:
    lines: List[str] = []
    add = lines.append

    add("# 设计规范 · 门诊药房用药交代要素核验")
    add("")
    add("> 本文件由 `scripts/build_theme.py` 从设计令牌生成，与 `theme.qss`、`tokens.css`、图标同源。")
    add("> 令牌真源：`design-system/default/tokens.json`；硬约束：`uis/UI_BASELINE.md`。")
    add("> 改样式只改令牌，再跑 `python3 scripts/build_theme.py`；`--check` 校验生成物是否与令牌一致。")
    add("")

    add("## 一、令牌真源与生成链路")
    add("")
    add("| 环节 | 文件 | 作用 |")
    add("|------|------|------|")
    add("| 真源 | `design-system/default/tokens.json` | 全部色值、字号、间距、圆角、动效时长 |")
    add("| 生成 | `scripts/build_theme.py` | 展开令牌 → QSS / CSS / 图标 / 本文件 |")
    add("| 产物 | `theme.qss` | Qt 样式表，十二类以上控件 |")
    add("| 产物 | `design-system/default/tokens.css` | CSS 镜像（字号用 rem，供 Web 端与文档对照） |")
    add("| 产物 | `assets/icons/*.svg` | 24×24 线性图标，描边色取自令牌 |")
    add("| 产物 | `docs/DESIGN.md` | 本文件 |")
    add("")
    add("业务代码里不出现裸色值与裸字号：`tests/test_theme.py` 会扫描全部 `.py` 源码，")
    add("发现裸色值或 emoji 图标即测试失败。")
    add("")

    add("## 二、配色语义表")
    add("")
    add("| 令牌 | 色值 | 用途 | 对白底对比度 |")
    add("|------|------|------|------|")
    for key, label, usage in COLOR_ROWS:
        value = tokens[key]
        ratio = _contrast(value, tokens["color.bg-card"])
        add("| `%s` | `%s` | %s | %.1f:1 |" % (key, value, label, ratio))
    add("")
    add("语义四色按基线口径固定：danger=违规失败必处理、warning=待确认临界、success=通过已闭环、info=提示说明。")
    add("判定四值与语义四色一一对应，颜色只是辅助，**必须同时给图标与文字**（WCAG 1.4.1）：")
    add("")
    add("| 判定 | 令牌 | 语义 | 图标 |")
    add("|------|------|------|------|")
    add("| 命中 | `verdict.hit` | 通过 | `assets/icons/circle-check.svg` |")
    add("| 漏项 | `verdict.miss` | 必须处理 | `assets/icons/circle-alert.svg` |")
    add("| 冲突 | `verdict.conflict` | 待确认 | `assets/icons/alert-triangle.svg` |")
    add("| 未判定 | `verdict.unknown` | 说明 | `assets/icons/circle-help.svg` |")
    add("")

    add("## 三、字体族")
    add("")
    add("| 令牌 | 字体栈 | 用在哪 |")
    add("|------|------|------|")
    add("| `font.sans` | `%s` | Web 端正文 |" % tokens["font.sans"])
    add("| `font.sansQt` | `%s` | Qt 界面正文（只列系统真实字体族） |" % tokens["font.sansQt"])
    add("| `font.mono` | `%s` | Web 端数值列 |" % tokens["font.mono"])
    add("| `font.monoQt` | `%s` | Qt 端秒数 / 金额 / 编码列 |" % tokens["font.monoQt"])
    add("")
    add("中文字体不联网加载（院内网出不去）。Qt 端不写 `-apple-system` / `system-ui`：")
    add("Qt 不认这两个名字，会落到不存在的别名上并刷字体族告警。")
    add("")

    add("## 四、字号阶梯")
    add("")
    add("| 令牌 | pt | 约合 px | 用途 |")
    add("|------|----|---------|------|")
    usages = {
        "2xs": "辅助标记、单位",
        "xs": "表头、辅助说明、标签",
        "sm": "表格正文、紧凑列表",
        "base": "正文、表单、按钮",
        "lg": "区块标题",
        "xl": "页面内小节标题",
        "2xl": "页面主标题",
        "3xl": "概览数字",
    }
    for key, usage in usages.items():
        value = tokens["fontSize." + key]
        add("| `fontSize.%s` | %s | %s | %s |" % (key, value, _pt_to_px(value), usage))
    add("")
    add("字重只用 %s / %s / %s；中文到 700 会糊。行高：标题 %s、正文 %s、表格 %s、数字卡片 %s。" % (
        tokens["fontWeight.regular"], tokens["fontWeight.medium"], tokens["fontWeight.semibold"],
        tokens["lineHeight.heading"], tokens["lineHeight.body"], tokens["lineHeight.table"], tokens["lineHeight.metric"]))
    add("")
    add("Web 端无 `tabular-nums` 之外的等宽保证；**Qt 端数值列（秒数、金额、编码）改用 `font.monoQt` 等宽字体**，")
    add("由界面层的 `numeric_font()` 应用，避免跳字。")
    add("")

    add("## 五、间距栅格")
    add("")
    add("| 令牌 | 值 | 用途 |")
    add("|------|----|------|")
    space_usage = {
        "1": "图标与文字间距",
        "2": "相邻控件、紧凑单元格",
        "3": "表单行内间距",
        "4": "卡片内边距、常规区块间距",
        "5": "卡片内边距（宽松）",
        "6": "区块之间",
        "8": "大区块之间",
        "10": "页面顶部留白",
    }
    for key, usage in space_usage.items():
        add("| `space.%s` | %s | %s |" % (key, tokens["space." + key], usage))
    add("")
    add("尺寸档位：`size.control` %s（按钮/输入）、`size.control-sm` %s、`size.control-lg` %s（主操作）、" % (
        tokens["size.control"], tokens["size.control-sm"], tokens["size.control-lg"]))
    add("`size.row` %s（表格行）、`size.header` %s（表头）、`size.sidebar` %s、`size.content-max` %s。" % (
        tokens["size.row"], tokens["size.header"], tokens["size.sidebar"], tokens["size.content-max"]))
    add("")

    add("## 六、圆角与阴影层级")
    add("")
    add("| 令牌 | 值 | 用在哪 |")
    add("|------|----|--------|")
    radius_usage = {
        "xs": "标签、色块",
        "sm": "小控件、勾选框",
        "md": "按钮、输入框",
        "lg": "卡片、面板",
        "xl": "浮层、对话框",
        "pill": "胶囊标签、进度条",
    }
    for key, usage in radius_usage.items():
        add("| `radius.%s` | %s | %s |" % (key, tokens["radius." + key], usage))
    add("")
    add("阴影只两级：`color.shadow-card` = `%s`（卡片）、`color.shadow-popover` = `%s`（浮层）。" % (
        tokens["color.shadow-card"], tokens["color.shadow-popover"]))
    add("Qt 样式表不依赖 `box-shadow`（跨版本支持不稳定），层次用 1px 分隔线 + 背景层级实现。")
    add("")

    add("## 七、动效")
    add("")
    add("| 令牌 | 值 | 用在哪 |")
    add("|------|----|--------|")
    motion_usage = {
        "1": "按钮按下、勾选",
        "2": "悬停、展开、tooltip",
        "3": "面板、抽屉、弹窗",
        "4": "路由切换、视图过渡",
    }
    for key, usage in motion_usage.items():
        add("| `duration.%s` | %s | %s |" % (key, tokens["duration." + key], usage))
    add("")
    add("缓动：入场 `%s`、出场 `%s`、位移 `%s`；位移幅度不超过 24px。" % (
        tokens["easing.enter"], tokens["easing.exit"], tokens["easing.move"]))
    add("")
    add("**只允许三处动效**：按钮按下（1px 位移 + 收紧）、面板进出（%s）、路由切换（%s）。其余保持静态。" % (
        tokens["duration.3"], tokens["duration.4"]))
    add("")
    add("### 减少动态效果（prefers-reduced-motion）降级")
    add("")
    add("Web 端：`tokens.css` 内 `@media (prefers-reduced-motion: reduce)` 块把所有 `duration.*` 归零，只保留透明度变化。")
    add("Qt 端等价做法：系统开启「减少动态效果」时，界面层把 `QPropertyAnimation` 的时长换成 `motion.reduced` = %s，" % tokens["motion.reduced"])
    add("即所有过渡瞬时完成；进度条仍保留（进度是信息，不是装饰）。")
    add("")

    add("## 八、样式表覆盖与状态词表")
    add("")
    add("`theme.qss` 覆盖：%s。" % "、".join("`%s`" % name for name in (
        "QLineEdit", "QPushButton", "QTableView", "QHeaderView", "QListWidget", "QTabWidget", "QTabBar",
        "QComboBox", "QCheckBox", "QRadioButton", "QLabel", "QGroupBox", "QStatusBar", "QToolTip",
        "QMenu", "QToolBar", "QScrollBar", "QProgressBar", "QSplitter", "QScrollArea", "QDialogButtonBox")))
    add("")
    add("界面代码用动态属性复用样式，不另起一套类名：")
    add("")
    add("| 属性 | 取值 | 效果 |")
    add("|------|------|------|")
    add("| `role` | `pageTitle` / `sectionTitle` / `blockTitle` / `body` / `caption` / `metric` / `mono` / `seconds` | 字号与字重层级 |")
    add("| `role` | `2xs` / `xs` / `sm` / `base` / `lg` / `xl` / `2xl` | 字号阶梯 |")
    add("| `verdict` | `hit` / `miss` / `conflict` / `unknown` | 判定四值的语义色 |")
    add("| `state` | `error` / `hint` | 错误与辅助提示 |")
    add("| `variant`（按钮） | `primary` / `danger` / `ghost` | 按钮层级 |")
    add("")
    add("每个可交互控件都有 `:focus` 规则：2px 焦点环，浅底用 `color.ring`，主色按钮用 `color.ring-on-primary`；")
    add("焦点态同时收 1px 内边距，保证几何不跳动。")
    add("")

    add("## 九、视觉证据")
    add("")
    add("下列图是 **设计系统样张**：真令牌 + 真样式表 + 真 PySide6 渲染，不是产品主屏截图。")
    add("")
    add("- `docs/screenshots/theme-specimen-controls.png` —— 控件态（默认 / 悬停 / 焦点 / 禁用 / 选中）")
    add("- `docs/screenshots/theme-specimen-foundations.png` —— 字号阶梯、间距栅格、语义四色、圆角层级")
    add("")
    add("重新生成：`python3 scripts/capture_theme_specimen.py`（离屏渲染，同时校验 Qt 没有解析告警）。")
    add("产品主屏的实测截图随界面骨架落地后采集，README「概念 / 实测对照」里逐张标注哪张是样张、哪张是主屏。")
    add("")
    add("## 十、主屏骨架与状态词表")
    add("")
    add("主屏版面：一屏一个主角 —— **这一笔缺了什么**。")
    add("")
    add("```")
    add("┌──────────────────────────────────────────────────────────────┐")
    add("│ 标题栏：窗口 · 发药单号 · 药品名                                │")
    add("├──────────────────────────────────────────────────────────────┤")
    add("│ 汇总数字条：命中 │ 漏项 │ 未判定 │ 冲突                        │")
    add("├───────────────────────────┬──────────────────────────────────┤")
    add("│ 话轮时间轴（秒 / 药师 / 患者）│ 交代要素核对表（7 行）           │")
    add("├───────────────────────────┴──────────────────────────────────┤")
    add("│ 写回条：写回按钮 + 回执摘要 + 可展开的逐条回执                    │")
    add("└──────────────────────────────────────────────────────────────┘")
    add("```")
    add("")
    add("状态词表（`pharmcounsel/ui/states.py` 是唯一来源）：")
    add("")
    add("| 类别 | 状态 | 承载者 |")
    add("|---|---|---|")
    add("| 交互 | 默认 / 悬停 / 按下 / 焦点可见 / 禁用 | `theme.qss` 的 `:hover` `:pressed` `:focus` `:disabled` |")
    add("| 屏幕 | 加载 / 空 / 错 | `StatePanel`（图标 + 说明 + 下一步动作） |")
    add("| 判定 | 命中 / 漏项 / 冲突 / 未判定 | 语义胶囊（图标 + 文字 + 语义色） |")
    add("")
    add("判定四值的图标与语义色一一对应，颜色只是辅助，**必须同时给图标与文字**（WCAG 1.4.1）；")
    add("不适用的要素画成灰胶囊，不占用判定计数。")
    add("")
    add("| 判定 | 令牌 | 图标 |")
    add("|---|---|---|")
    add("| 命中 | `verdict.hit` | `assets/icons/circle-check.svg` |")
    add("| 漏项 | `verdict.miss` | `assets/icons/circle-alert.svg` |")
    add("| 冲突 | `verdict.conflict` | `assets/icons/alert-triangle.svg` |")
    add("| 未判定 | `verdict.unknown` | `assets/icons/circle-help.svg` |")
    add("")
    add("主屏骨架截图：`docs/screenshots/main-skeleton-*.png`（采集命令 `python3 scripts/capture_main_skeleton.py`）。")
    add("")
    return "\n".join(lines)


DESIGN_PATH = ROOT / "docs" / "DESIGN.md"


# --------------------------------------------------------------------------- 命令行


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="从设计令牌生成 tokens.css、theme.qss、图标与设计规范")
    parser.add_argument("--check", action="store_true", help="只校验生成物是否与令牌一致")
    args = parser.parse_args(argv)

    tokens = load_tokens()
    css = render_css(tokens)
    qss = render_qss(tokens)
    icons = render_icons(tokens)
    design = render_design_md(tokens)

    expected: List[tuple] = [(CSS_PATH, css), (QSS_PATH, qss), (DESIGN_PATH, design)]
    expected += [(ICON_DIR / name.split("/")[-1], body) for name, body in icons.items()]

    if args.check:
        problems = []
        for path, content in expected:
            if not path.exists():
                problems.append(f"缺少生成物：{path.relative_to(ROOT)}")
            elif path.read_text(encoding="utf-8") != content:
                problems.append(f"生成物与令牌不一致：{path.relative_to(ROOT)}")
        if problems:
            for item in problems:
                print("ERR " + item, file=sys.stderr)
            return 1
        print("生成物与令牌一致。")
        return 0

    CSS_PATH.write_text(css, encoding="utf-8")
    QSS_PATH.write_text(qss, encoding="utf-8")
    DESIGN_PATH.parent.mkdir(parents=True, exist_ok=True)
    DESIGN_PATH.write_text(design, encoding="utf-8")
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    for name, body in icons.items():
        (ROOT / name).write_text(body, encoding="utf-8")
    print(f"已生成：{CSS_PATH.relative_to(ROOT)}")
    print(f"已生成：{QSS_PATH.relative_to(ROOT)}")
    print(f"已生成：{DESIGN_PATH.relative_to(ROOT)}")
    print(f"已生成：{len(icons)} 个图标（assets/icons/）")
    print(f"令牌条目：{len(tokens)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
