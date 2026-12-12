"""主屏窗口骨架。

版面：一屏一个主角 —— **这一笔缺了什么**。
顶部汇总数字条 → 左栏话轮时间轴 → 右栏 7 行要素清单 → 底部写回条与回执。

本模块只解决视觉与状态承载：不取数、不判定、不写回。
接线在任务 39 落地。
"""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..elements import ELEMENTS
from . import theme
from .models import ElementRow, ElementTableModel, TurnRow, TurnTimelineModel
from .states import (
    STATE_EMPTY,
    STATE_ERROR,
    STATE_LOADING,
    panel_for,
)
from .widgets import (
    ReceiptBar,
    SectionCard,
    StatePanel,
    SummaryBar,
    VerdictDelegate,
    icon_label,
    label,
)


class MainWindow(QMainWindow):
    """主屏骨架窗口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("门诊药房用药交代要素核验")
        self.resize(1440, 900)

        self.element_model = ElementTableModel()
        self.turn_model = TurnTimelineModel()

        central = QWidget()
        central.setObjectName("pageRoot")
        root = QVBoxLayout(central)
        root.setContentsMargins(theme.px("space.6"), theme.px("space.5"), theme.px("space.6"), theme.px("space.4"))
        root.setSpacing(theme.px("space.4"))

        root.addWidget(self._build_header())

        self.summary = SummaryBar()
        root.addWidget(self.summary)

        self.body = QStackedWidget()
        self.body.addWidget(self._build_workspace())
        self.panel = StatePanel()
        self.body.addWidget(self.panel)
        root.addWidget(self.body, 1)

        self.receipt = ReceiptBar()
        root.addWidget(self.receipt)

        self.setCentralWidget(central)
        self._status = self.statusBar()
        self._status.showMessage("投递目录监听中 · 下一笔待核对 0 · 队列 0")

        self.set_state(STATE_EMPTY)

    # -- 版面 -------------------------------------------------------------
    def _build_header(self) -> QWidget:
        header = QWidget()
        layout = QVBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.px("space.1"))

        title_row = QHBoxLayout()
        title_row.setSpacing(theme.px("space.2"))
        title_row.addWidget(label("门诊药房用药交代要素核验", "pageTitle"))
        title_row.addStretch(1)
        self.window_label = label("窗口 — · 发药单号 —", "caption")
        title_row.addWidget(self.window_label)
        layout.addLayout(title_row)

        layout.addWidget(label("这一笔该交代的几项，说到了哪几项、漏在哪一秒", "caption"))
        return header

    def _build_workspace(self) -> QWidget:
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(theme.px("space.1"))

        # 左栏：话轮时间轴
        timeline_card = SectionCard("话轮时间轴", "按说话人分栏；点秒数跳回那一秒")
        timeline_card.add_header_widget(icon_label("activity", 16))
        self.timeline_view = self._make_table(self.turn_model)
        self.timeline_view.setColumnWidth(TurnTimelineModel.COL_SECONDS, 72)
        self.timeline_view.setColumnWidth(TurnTimelineModel.COL_PHARMACIST, 195)
        self.timeline_view.setColumnWidth(TurnTimelineModel.COL_PATIENT, 195)
        self.timeline_view.setColumnWidth(TurnTimelineModel.COL_UNRESOLVED, 170)
        timeline_card.body.addWidget(self.timeline_view)
        splitter.addWidget(timeline_card)

        # 右栏：7 行要素清单（这一屏的主角）
        checklist_card = SectionCard("交代要素核对表", "7 项逐条核对；未判定不计作漏项")
        checklist_card.add_header_widget(icon_label("clipboard-list", 16))
        self.checklist_view = self._make_table(self.element_model)
        self.checklist_view.setItemDelegateForColumn(
            ElementTableModel.COL_VERDICT, VerdictDelegate(self.checklist_view)
        )
        self.checklist_view.setColumnWidth(ElementTableModel.COL_CONFIRM, 64)
        self.checklist_view.setColumnWidth(ElementTableModel.COL_ELEMENT, 180)
        self.checklist_view.setColumnWidth(ElementTableModel.COL_VERDICT, 92)
        self.checklist_view.setColumnWidth(ElementTableModel.COL_SECONDS, 76)
        self.checklist_view.setColumnWidth(ElementTableModel.COL_BASIS, 320)
        checklist_card.body.addWidget(self.checklist_view)
        splitter.addWidget(checklist_card)

        # 右栏更宽：主角占更大视觉权重
        splitter.setSizes([520, 860])
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        return splitter

    @staticmethod
    def _make_table(model) -> QTableView:
        table = QTableView()
        table.setModel(model)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.verticalHeader().setDefaultSectionSize(theme.px("size.row"))
        table.horizontalHeader().setHighlightSections(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.horizontalHeader().setStretchLastSection(True)
        table.setFocusPolicy(Qt.StrongFocus)
        return table

    # -- 状态切换 ---------------------------------------------------------
    def set_state(self, state: str) -> None:
        """切到某个屏幕状态：ready / loading / empty / error。"""
        if state == "ready":
            self.body.setCurrentIndex(0)
            return
        spec = panel_for(state)
        self.panel.show_spec(spec, show_progress=(state == STATE_LOADING))
        self.body.setCurrentIndex(1)

    def set_error(self, title: str = "", description: str = "") -> None:
        """错态可以带具体错误码文案。"""
        spec = panel_for(STATE_ERROR)
        if title:
            spec = type(spec)(spec.icon, title, description or spec.description, spec.action)
        self.panel.show_spec(spec)
        self.body.setCurrentIndex(1)

    # -- 数据装载（只承载，不判定） ---------------------------------------
    def set_context(self, window_id: str = "", dispense_no: str = "", drug_name: str = "") -> None:
        """更新标题栏的当前笔信息。"""
        self.window_label.setText(
            "窗口 %s · 发药单号 %s%s"
            % (window_id or "—", dispense_no or "—", (" · " + drug_name) if drug_name else "")
        )

    def set_element_rows(self, rows: Sequence[ElementRow]) -> None:
        self.element_model.set_rows(rows)
        self.summary.set_counts(self.element_model.verdict_counts())

    def set_turn_rows(self, rows: Sequence[TurnRow]) -> None:
        self.turn_model.set_rows(rows)
        # 没有角色待定的话轮时收起那一栏，不给界面留一根永远空的竖线
        has_unresolved = any(row.role not in ("pharmacist", "patient") for row in rows)
        self.timeline_view.setColumnHidden(TurnTimelineModel.COL_UNRESOLVED, not has_unresolved)

    def set_status(self, message: str) -> None:
        self._status.showMessage(message)

    def refresh_summary(self) -> None:
        self.summary.set_counts(self.element_model.verdict_counts())


#: 要素清单的固定顺序（DSL 顺序，跨界面一致）
ELEMENT_ORDER = tuple(spec.element_id for spec in ELEMENTS)
