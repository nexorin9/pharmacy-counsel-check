"""把设计令牌在真实 PySide6 渲染下做成样张。

这些图是 **设计系统样张**：左边是真令牌，右边是真样式表，渲染器是真 PySide6。
它们不是产品主屏截图 —— 产品主屏的实测截图在界面骨架落地后采集。

产出：

- ``docs/screenshots/theme-specimen-controls.png``：控件态（默认 / 悬停 / 焦点 / 禁用 / 选中）
- ``docs/screenshots/theme-specimen-foundations.png``：字号阶梯、间距栅格、语义四色、圆角

用法::

    python3 scripts/capture_theme_specimen.py
"""

from __future__ import annotations

import io
import os
import sys
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

from build_theme import load_tokens  # noqa: E402  (同目录脚本，按路径引入)
from pharmcounsel.ui.theme import resolve_icon_urls  # noqa: E402  (图标路径展开与界面层共用一份)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

SHOTS_DIR = ROOT / "docs" / "screenshots"


def _label(text: str, role: str = "") -> QLabel:
    label = QLabel(text)
    if role:
        label.setProperty("role", role)
    return label


def _apply_role(widget: QWidget, role: str) -> None:
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def build_controls_specimen(tokens: dict) -> QWidget:
    page = QWidget()
    page.setObjectName("pageRoot")
    root = QVBoxLayout(page)
    root.setContentsMargins(24, 24, 24, 24)
    root.setSpacing(16)

    title = _label("设计令牌样张 · 控件态", "pageTitle")
    root.addWidget(title)
    root.addWidget(_label("样式表由 design-system/default/tokens.json 生成，渲染器为 PySide6 6.11", "caption"))

    card = QFrame()
    card.setObjectName("card")
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(20, 20, 20, 20)
    card_layout.setSpacing(12)

    card_layout.addWidget(_label("按钮", "blockTitle"))
    buttons = QHBoxLayout()
    buttons.setSpacing(8)
    primary = QPushButton("确认并写回台账")
    primary.setProperty("variant", "primary")
    ghost = QPushButton("重听这一笔")
    ghost.setProperty("variant", "ghost")
    danger = QPushButton("作废重填")
    danger.setProperty("variant", "danger")
    disabled = QPushButton("写回（存在未判定项）")
    disabled.setEnabled(False)
    for button in (primary, ghost, danger, disabled):
        buttons.addWidget(button)
    buttons.addStretch(1)
    card_layout.addLayout(buttons)

    card_layout.addWidget(_label("输入", "blockTitle"))
    inputs = QHBoxLayout()
    inputs.setSpacing(8)
    normal = QLineEdit("按发药单号或窗口号检索")
    normal.setPlaceholderText("占位文字用次要灰")
    focus = QLineEdit("聚焦态：2px 焦点环，几何不跳动")
    focus.setFocus()
    error = QLineEdit("医保参数缺失，无法判定乙类比例")
    error.setProperty("state", "error")
    error_hint = QLabel("错在哪、怎么改，就地提示")
    error_hint.setProperty("state", "error")
    for field in (normal, focus, error):
        inputs.addWidget(field)
    inputs.addStretch(1)
    card_layout.addLayout(inputs)
    card_layout.addWidget(error_hint)

    card_layout.addWidget(_label("下拉 / 勾选 / 进度", "blockTitle"))
    selects = QHBoxLayout()
    selects.setSpacing(12)
    combo = QComboBox()
    combo.addItems(["全部判定", "命中", "漏项", "未判定", "冲突"])
    checked = QCheckBox("已逐条确认")
    checked.setChecked(True)
    unchecked = QCheckBox("未确认")
    progress = QProgressBar()
    progress.setValue(64)
    progress.setFormat("")
    progress.setFixedWidth(160)
    selects.addWidget(combo)
    selects.addWidget(checked)
    selects.addWidget(unchecked)
    selects.addWidget(progress)
    selects.addWidget(_label("转写中 64%", "caption"))
    selects.addStretch(1)
    card_layout.addLayout(selects)

    card_layout.addWidget(_label("表格（要素清单）", "blockTitle"))
    table = QTableWidget(4, 3)
    table.setHorizontalHeaderLabels(["交代要素", "判定", "原话秒数"])
    table.verticalHeader().setVisible(False)
    rows = [
        ("用法与频次", "命中", "00:12"),
        ("同类药品信息", "漏项", "—"),
        ("乙类先行自付比例", "未判定", "—"),
        ("储存条件与注意事项", "冲突", "00:41"),
    ]
    for row_index, (element, verdict, seconds) in enumerate(rows):
        for col_index, text in enumerate((element, verdict, seconds)):
            item = QTableWidgetItem(text)
            if col_index == 1:
                item.setData(Qt.UserRole, verdict)
            if col_index == 2:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row_index, col_index, item)
    table.setColumnWidth(0, 220)
    table.setColumnWidth(1, 100)
    table.setColumnWidth(2, 100)
    card_layout.addWidget(table)

    root.addWidget(card)

    tabs = QTabWidget()
    tabs.addTab(_label("本轮对话要点占位", "body"), "话轮时间轴")
    tabs.addTab(_label("要素清单占位", "body"), "要素清单")
    root.addWidget(tabs)

    status = QStatusBar()
    status.showMessage("投递目录监听中 · 下一笔待核对 1 · 队列 0")
    root.addWidget(status)

    page.resize(1180, 860)
    return page


def build_foundations_specimen(tokens: dict) -> QWidget:
    color = tokens
    page = QWidget()
    page.setObjectName("pageRoot")
    root = QVBoxLayout(page)
    root.setContentsMargins(24, 24, 24, 24)
    root.setSpacing(16)

    root.addWidget(_label("设计令牌样张 · 基础层", "pageTitle"))

    type_card = QFrame()
    type_card.setObjectName("card")
    type_layout = QVBoxLayout(type_card)
    type_layout.setContentsMargins(20, 20, 20, 20)
    type_layout.setSpacing(8)
    type_layout.addWidget(_label("字号阶梯（正文 14px 为基数）", "blockTitle"))
    steps = [
        ("text-3xs/2xs 辅助标记 11px", "2xs"),
        ("text-xs 表头与辅助说明 12px", "xs"),
        ("text-sm 表格正文 13px", "sm"),
        ("text-base 正文与按钮 14px", "base"),
        ("text-lg 区块标题 16px", "lg"),
        ("text-xl 小节标题 20px", "xl"),
        ("text-2xl 页面主标题 26px", "2xl"),
    ]
    for text, role in steps:
        type_layout.addWidget(_label(text, role))
    mono = _label("00:12  等宽数字列 · 秒数右对齐", "mono")
    type_layout.addWidget(mono)
    root.addWidget(type_card)

    chips_card = QFrame()
    chips_card.setObjectName("card")
    chips_layout = QVBoxLayout(chips_card)
    chips_layout.setContentsMargins(20, 20, 20, 20)
    chips_layout.setSpacing(12)
    chips_layout.addWidget(_label("语义四色与判定四值", "blockTitle"))
    chip_row = QHBoxLayout()
    chip_row.setSpacing(8)
    chips = [
        ("命中", "verdict.hit", "color.success-bg"),
        ("漏项", "verdict.miss", "color.danger-bg"),
        ("冲突", "verdict.conflict", "color.warning-bg"),
        ("未判定", "verdict.unknown", "color.info-bg"),
    ]
    for text, fg_key, bg_key in chips:
        chip = QLabel(text)
        chip.setProperty("verdict", fg_key.split(".")[1])
        chip.setStyleSheet(
            "background-color: %s; color: %s; border-radius: %s; padding: 6px 12px; font-size: %s;"
            % (color[bg_key], color[fg_key], color["radius.pill"], color["fontSize.sm"])
        )
        chip_row.addWidget(chip)
    chip_row.addStretch(1)
    chips_layout.addLayout(chip_row)
    chips_layout.addWidget(_label("颜色不单独承载含义：每个判定同时带图标与文字（WCAG 1.4.1）", "caption"))

    spacing_row = QHBoxLayout()
    spacing_row.setSpacing(8)
    spacing_row.addWidget(_label("间距栅格 4/8/12/16/24/32", "blockTitle"))
    for step in ("space.1", "space.2", "space.3", "space.4", "space.6", "space.8"):
        bar = QFrame()
        bar.setFixedHeight(24)
        bar.setFixedWidth(int(color[step].replace("px", "")) * 3)
        bar.setStyleSheet("background-color: %s; border-radius: %s;" % (color["color.primary"], color["radius.xs"]))
        spacing_row.addWidget(bar)
    spacing_row.addStretch(1)
    chips_layout.addLayout(spacing_row)
    root.addWidget(chips_card)

    group = QGroupBox("分组与状态容器")
    group_layout = QVBoxLayout(group)
    group_layout.addWidget(_label("圆角层级：标签 2px / 输入 6px / 卡片 8px / 浮层 12px", "caption"))
    group_layout.addWidget(_label("动效四档：120 / 180 / 240 / 320 ms；减少动态效果时归零", "caption"))
    root.addWidget(group)

    root.addStretch(1)
    page.resize(1180, 820)
    return page


def _render(widget: QWidget, path: Path, app: QApplication) -> None:
    widget.show()
    app.processEvents()
    pixmap = widget.grab()
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(path))
    widget.close()


def main() -> int:
    tokens = load_tokens()
    qss = (ROOT / "theme.qss").read_text(encoding="utf-8")

    # Qt 的告警走 C 层 stdout/stderr，redirect_stderr 抓不到，必须装消息处理器。
    qt_messages: list = []

    def _handler(mode, context, message):
        qt_messages.append(str(message))

    qInstallMessageHandler(_handler)

    stderr_buffer = io.StringIO()
    with redirect_stderr(stderr_buffer):
        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(resolve_icon_urls(qss))
        controls = build_controls_specimen(tokens)
        foundations = build_foundations_specimen(tokens)
        _render(controls, SHOTS_DIR / "theme-specimen-controls.png", app)
        _render(foundations, SHOTS_DIR / "theme-specimen-foundations.png", app)

    suspicious = [
        msg
        for msg in qt_messages
        if "Unknown property" in msg or "Could not parse" in msg or "not supported" in msg
    ]
    if suspicious:
        print("Qt 样式解析告警：")
        for msg in suspicious:
            print("  " + msg)
        return 1

    print("已生成样张：")
    for name in ("theme-specimen-controls.png", "theme-specimen-foundations.png"):
        path = SHOTS_DIR / name
        print("  %s（%d 字节）" % (path.relative_to(ROOT), path.stat().st_size))
    print("Qt 告警条数：%d（0 表示样式表无未知属性与解析错误）" % len(qt_messages))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
