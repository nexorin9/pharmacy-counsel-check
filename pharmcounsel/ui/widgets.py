"""界面层控件：汇总数字条、状态面板、要素判定胶囊、底部回执条。

这些控件只承载状态与呈现，不含业务判断；
「这一笔能不能写回」的门控逻辑在任务 37 落地。
"""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .models import ElementTableModel, VerdictRole, ApplicableRole
from .states import DEFAULT_VERDICT, PanelSpec, verdict_style

# --------------------------------------------------------------------------- 通用小件


def label(text: str, role: str = "") -> QLabel:
    """带层级角色的文字标签。"""
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    return widget


def icon_label(name: str, size: int = 16) -> QLabel:
    """图标标签（图标库 SVG，不用 emoji）。"""
    widget = QLabel()
    widget.setPixmap(theme.icon(name, size).pixmap(size, size))
    widget.setFixedSize(size, size)
    widget.setStyleSheet("background: transparent;")
    return widget


class SectionCard(QFrame):
    """带标题行的卡片容器。"""

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.px("space.4"), theme.px("space.4"), theme.px("space.4"), theme.px("space.4"))
        layout.setSpacing(theme.px("space.2"))

        header = QHBoxLayout()
        header.setSpacing(theme.px("space.2"))
        header.addWidget(label(title, "blockTitle"))
        header.addStretch(1)
        self.header_slot = QHBoxLayout()
        header.addLayout(self.header_slot)
        layout.addLayout(header)

        self.subtitle = label(subtitle, "caption")
        self.subtitle.setVisible(bool(subtitle))
        layout.addWidget(self.subtitle)

        self.body = QVBoxLayout()
        self.body.setSpacing(theme.px("space.2"))
        layout.addLayout(self.body)

    def add_header_widget(self, widget: QWidget) -> None:
        self.header_slot.addWidget(widget)


# --------------------------------------------------------------------------- 汇总数字条


class SummaryTile(QWidget):
    """一个汇总数字：数字 + 名称。"""

    def __init__(self, verdict_key: str, parent=None):
        super().__init__(parent)
        style = verdict_style(verdict_key)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.px("space.3"), theme.px("space.2"), theme.px("space.3"), theme.px("space.2"))
        layout.setSpacing(0)

        self.number = label("0", "metric")
        self.number.setProperty("verdict", verdict_key)
        self.number.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        layout.addWidget(self.number)

        caption = label(style.label, "xs")
        layout.addWidget(caption)

    def set_count(self, count: int) -> None:
        self.number.setText(str(count))


class SummaryBar(QWidget):
    """顶部汇总数字条：命中 / 漏项 / 未判定 / 冲突。

    顺序固定为「先说好消息，再说坏消息」：命中在最左，漏项紧随其后。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.px("space.4"), theme.px("space.3"), theme.px("space.4"), theme.px("space.3"))
        layout.setSpacing(theme.px("space.6"))

        self.tiles = {}
        for key in ("hit", "miss", "unknown", "conflict"):
            tile = SummaryTile(key)
            self.tiles[key] = tile
            layout.addWidget(tile)
        layout.addStretch(1)

    def set_counts(self, counts: dict) -> None:
        for key, tile in self.tiles.items():
            tile.set_count(int(counts.get(key, 0)))


# --------------------------------------------------------------------------- 判定胶囊


class VerdictDelegate(QStyledItemDelegate):
    """把判定列画成语义色胶囊。

    颜色只是辅助，胶囊里带文字（WCAG 1.4.1）；不适用项画成灰胶囊。
    """

    def paint(self, painter, option, index) -> None:
        if index.column() != ElementTableModel.COL_VERDICT:
            super().paint(painter, option, index)
            return

        verdict = index.data(VerdictRole) or DEFAULT_VERDICT
        applicable = index.data(ApplicableRole)
        applicable = True if applicable is None else bool(applicable)
        style = verdict_style(verdict)
        text = index.data(Qt.DisplayRole) or style.label

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, theme.color("color.primary-subtle"))

        font = theme.ui_font("fontSize.sm", "fontWeight.medium")
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + theme.px("space.4")
        height = min(option.rect.height() - theme.px("space.2"), theme.px("size.control-sm") - theme.px("space.2"))
        rect = QRectF(
            option.rect.left() + theme.px("space.1"),
            option.rect.top() + (option.rect.height() - height) / 2,
            width,
            height,
        )
        if applicable:
            theme.paint_pill(painter, rect, text, style.foreground_token, style.background_token, font=font)
        else:
            theme.paint_pill(
                painter,
                rect,
                text,
                "color.text-placeholder",
                "color.bg-muted",
                font=font,
            )
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(size.width() + theme.px("space.6"), max(size.height(), theme.px("size.control-sm")))


# --------------------------------------------------------------------------- 屏幕状态面板


class StatePanel(QWidget):
    """整屏状态面板：加载 / 空 / 错三态共用一个容器。"""

    action_clicked = Signal()
    #: 错态的「复制诊断」动作
    diagnose_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(theme.px("space.8"), theme.px("space.8"), theme.px("space.8"), theme.px("space.8"))
        outer.setSpacing(theme.px("space.3"))
        outer.addStretch(1)

        self.icon_widget = icon_label("inbox", 40)
        self.icon_widget.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.icon_widget, 0, Qt.AlignHCenter)

        self.title = label("", "sectionTitle")
        self.title.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.title)

        self.description = label("", "body")
        self.description.setAlignment(Qt.AlignCenter)
        self.description.setWordWrap(True)
        self.description.setFixedWidth(520)
        outer.addWidget(self.description, 0, Qt.AlignHCenter)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(240)
        self.progress.setTextVisible(False)
        outer.addWidget(self.progress, 0, Qt.AlignHCenter)

        self.action = QPushButton()
        self.action.setProperty("variant", "primary")
        self.action.clicked.connect(self.action_clicked)
        outer.addWidget(self.action, 0, Qt.AlignHCenter)

        self.diagnose = QPushButton("复制诊断")
        self.diagnose.setProperty("variant", "ghost")
        self.diagnose.setIcon(theme.icon("copy", 16))
        self.diagnose.clicked.connect(self.diagnose_clicked)
        self.diagnose.setVisible(False)
        outer.addWidget(self.diagnose, 0, Qt.AlignHCenter)

        outer.addStretch(1)

    def show_spec(self, spec: PanelSpec, show_progress: bool = False) -> None:
        """按状态文案刷新面板。"""
        self.icon_widget.setPixmap(theme.icon(spec.icon, 40).pixmap(40, 40))
        self.title.setText(spec.title)
        self.description.setText(spec.description)
        # 折行后按固定宽度回算高度，否则多行说明会被压成两行截断
        metrics = self.description.fontMetrics()
        rect = metrics.boundingRect(
            QRect(0, 0, self.description.width(), 0), Qt.TextWordWrap, spec.description
        )
        self.description.setMinimumHeight(rect.height() + theme.px("space.1"))
        self.action.setText(spec.action)
        self.action.setVisible(bool(spec.action))
        self.progress.setVisible(show_progress)
        # 换状态时先收起诊断按钮，错态由 PolishController 显式打开
        self.diagnose.setVisible(False)

    def set_diagnose_visible(self, visible: bool) -> None:
        """错态下显示「复制诊断」按钮。"""
        self.diagnose.setVisible(visible)


# --------------------------------------------------------------------------- 底部回执条


class ReceiptBar(QFrame):
    """底部写回条：写回按钮 + 回执摘要 + 可展开的逐条回执。

    一屏一个主角：这一屏只有「确认并写回台账」一个主按钮。
    """

    toggle_clicked = Signal()
    writeback_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._expanded = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.px("space.4"), theme.px("space.3"), theme.px("space.4"), theme.px("space.3"))
        layout.setSpacing(theme.px("space.2"))

        row = QHBoxLayout()
        row.setSpacing(theme.px("space.2"))
        row.addWidget(icon_label("clipboard-list", 18))

        text_column = QVBoxLayout()
        text_column.setSpacing(0)
        self.summary_title = label("尚未写回", "blockTitle")
        self.summary_detail = label("逐条确认后一次写回药房交代记录台账", "caption")
        text_column.addWidget(self.summary_title)
        text_column.addWidget(self.summary_detail)
        row.addLayout(text_column)
        row.addStretch(1)

        self.toggle = QPushButton("展开回执")
        self.toggle.setProperty("variant", "ghost")
        self.toggle.setIcon(theme.icon("chevron-down", 14))
        self.toggle.clicked.connect(self._on_toggle)
        row.addWidget(self.toggle)

        self.writeback = QPushButton("确认并写回台账")
        self.writeback.setProperty("variant", "primary")
        self.writeback.setEnabled(False)
        self.writeback.clicked.connect(self.writeback_clicked)
        row.addWidget(self.writeback)

        layout.addLayout(row)

        self.detail = QScrollArea()
        self.detail.setWidgetResizable(True)
        self.detail.setMaximumHeight(160)
        self.detail.setVisible(False)
        self.detail_label = label("", "mono")
        self.detail_label.setWordWrap(True)
        self.detail_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.detail.setWidget(self.detail_label)
        layout.addWidget(self.detail)

    def _on_toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self.detail.setVisible(expanded)
        self.toggle.setText("收起回执" if expanded else "展开回执")

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_writeback_ready(self, ready: bool, reason: str = "") -> None:
        """写回按钮的可用态；不可用时把原因说清楚。"""
        self.writeback.setEnabled(ready)
        if ready:
            self.summary_detail.setText("逐条确认后一次写回药房交代记录台账")
        else:
            self.summary_detail.setText(reason or "存在未判定项，写回按钮不可用")

    def set_receipt(self, receipt_no: str, item_count: int, written_at: str, details: Sequence[str] = ()) -> None:
        """回执就位后才把状态改成「已写回」。"""
        self.summary_title.setText("已写回药房交代记录台账")
        self.summary_detail.setText("回执号 %s · 条目数 %d · 写回时刻 %s" % (receipt_no, item_count, written_at))
        self.detail_label.setText("\n".join(details) if details else "暂无逐条回执")
        self.writeback.setEnabled(False)
