"""主屏交互接线：把「已经算好的结果」接成可核对、可改判、可写回的交付面。

本模块**只接线，不跑判定**：取数在 ``pharmcounsel.ingest``，判定在
``pharmcounsel.verdict``，写回在写回层。这里只做四件事：

1. 点要素行 → 跳回该要素的原话秒数（在时间轴里选中对应话轮并发信号）；
2. 点话轮 → 高亮证据落在该话轮时间窗内的要素行；
3. 顶部汇总数字与底部回执条随业务状态刷新；
4. 逐条勾选改判 → 落只增不改的审计，并把人工否决标记同步回模型调用记录。

人工否决标记写在 ``AuditEvent.call_metadata`` 里（``human_veto`` / ``call_id``），
这是模型调用元数据的落库位；若写回层提供了 ``mark_human_veto`` 钩子，也一并调用，
但写回层缺席时接线照常工作（延迟导入，不让骨架测试因缺模块而失败）。
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Dict, List, Optional, Sequence

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QObject, Qt, Signal

from ..models import AuditEvent
from .models import (
    ElementRow,
    ElementTableModel,
    TurnRow,
    TurnTimelineModel,
)

#: 改判审计的事件类型（只增不改）
AUDIT_HUMAN_VETO = "HUMAN_VETO"
#: 确认勾审计的事件类型
AUDIT_HUMAN_CONFIRM = "HUMAN_CONFIRM"


def _default_call_id(case_id: str, element_id: str) -> str:
    """缺外部 call_id 时的稳定代号；与人工是否改判无关。"""
    raw = f"{case_id}|{element_id}"
    return "call-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class WiringController(QObject):
    """主屏与业务状态之间的接线控制器。

    参数 ``store`` 是 :class:`~pharmcounsel.state.StateStore`；允许为 ``None``
    （纯展示模式，此时改判只动界面、不落审计）。接 ``case_id`` 后所有改判都
    按笔落审计，界面勾选状态与状态库业务状态由此保持一致。
    """

    #: 点要素请求跳回原话：参数 ``(毫秒, 要素 id)``
    seek_requested = Signal(int, str)
    #: 点话轮请求高亮要素：参数 ``(话轮 id, [要素 id])``
    turns_linked = Signal(str, list)
    #: 人工改判请求写回台账：参数 ``case_id``
    writeback_requested = Signal(str)
    #: 人工否决已同步到模型调用记录：参数 ``(case_id, call_id)``
    veto_recorded = Signal(str, str)

    def __init__(self, window, store=None, case_id: str = "", parent=None):
        super().__init__(parent)
        self.window = window
        self.store = store
        self.case_id = case_id
        #: 要素 id → 原模型调用 id（人工否决要回写到这一条）
        self.call_ids: Dict[str, str] = {}
        #: 逐条改判后的要素结论（业务状态快照），与界面表模型互为镜像
        self._verdicts: Dict[str, str] = {}
        #: 当前改判人（setData 触发 dataChanged 时透传，避免审计记成默认人）
        self._actor: str = "药师"

        self._connect()

    # -- 信号接线 ---------------------------------------------------------
    def _connect(self) -> None:
        self.window.checklist_view.clicked.connect(self._on_element_clicked)
        self.window.timeline_view.clicked.connect(self._on_turn_clicked)
        self.window.element_model.dataChanged.connect(self._on_data_changed)
        self.window.receipt.writeback_clicked.connect(self._on_writeback_clicked)

    # -- 装载 -------------------------------------------------------------
    def load_case(
        self,
        case_id: str,
        element_rows: Sequence[ElementRow],
        turn_rows: Sequence[TurnRow],
        call_ids: Optional[Dict[str, str]] = None,
    ) -> None:
        """把一笔已算好的结果装进界面并接好联动。"""
        self.case_id = case_id
        self.call_ids = dict(call_ids or {})
        self.window.set_element_rows(list(element_rows))
        self.window.set_turn_rows(list(turn_rows))
        self._verdicts = {
            row.element_id: row.verdict
            for row in self.window.element_model.rows()
            if row.applicable
        }
        self.window.set_context(
            window_id=getattr(self, "window_id", ""),
            dispense_no=getattr(self, "dispense_no", case_id),
            drug_name=getattr(self, "drug_name", ""),
        )
        self.refresh_summary()
        self.refresh_writeback_gating()

    # -- 点要素 → 跳回原话秒数 --------------------------------------------
    def _on_element_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        row = self.window.element_model.rows()[index.row()]
        if row.evidence_start_ms is None:
            self.seek_requested.emit(0, row.element_id)
            return
        self.seek_requested.emit(int(row.evidence_start_ms), row.element_id)
        target = self._turn_index_for_ms(int(row.evidence_start_ms))
        if target is not None:
            self._select_row(self.window.timeline_view, target)
        else:
            self.window.timeline_view.clearSelection()

    def _turn_index_for_ms(self, milliseconds: int) -> Optional[QModelIndex]:
        """秒级锚点落在哪一句话轮；优先命中时间窗，退化到最近起点。"""
        rows = self.window.turn_model.rows()
        for offset, turn in enumerate(rows):
            if turn.start_ms <= milliseconds <= turn.end_ms:
                return self.window.turn_model.index(offset, TurnTimelineModel.COL_SECONDS)
        if not rows:
            return None
        nearest = min(range(len(rows)), key=lambda i: abs(rows[i].start_ms - milliseconds))
        return self.window.turn_model.index(nearest, TurnTimelineModel.COL_SECONDS)

    # -- 点话轮 → 高亮对应要素行 ------------------------------------------
    def _on_turn_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        turn = self.window.turn_model.rows()[index.row()]
        linked = [
            row.element_id
            for row in self.window.element_model.rows()
            if row.evidence_start_ms is not None
            and turn.start_ms <= row.evidence_start_ms <= turn.end_ms
        ]
        self.turns_linked.emit(turn.turn_id, linked)
        selection = self.window.checklist_view.selectionModel()
        selection.clearSelection()
        for offset, row in enumerate(self.window.element_model.rows()):
            if row.element_id in linked:
                target = self.window.element_model.index(offset, ElementTableModel.COL_ELEMENT)
                selection.select(
                    target, QItemSelectionModel.Select | QItemSelectionModel.Rows
                )

    @staticmethod
    def _select_row(view, index: QModelIndex) -> None:
        view.selectionModel().clearSelection()
        view.selectionModel().select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)
        view.setCurrentIndex(index)
        view.scrollTo(index)

    # -- 汇总数字 ---------------------------------------------------------
    def refresh_summary(self) -> None:
        self.window.summary.set_counts(self.window.element_model.verdict_counts())

    # -- 逐条勾选改判 → 审计 + 模型调用记录 -------------------------------
    def _on_data_changed(self, top_left: QModelIndex, _bottom_right: QModelIndex, roles) -> None:
        if top_left.column() != ElementTableModel.COL_CONFIRM:
            return
        if roles and int(roles[0]) != int(Qt.CheckStateRole):
            return
        row = self.window.element_model.rows()[top_left.row()]
        confirmed = bool(row.confirmed)
        self._record_review(row, confirmed, actor=self._actor)

    def confirm_element(self, element_id: str, confirmed: bool, actor: str = "药师") -> bool:
        """界面与业务状态同步地改判一条要素。

        返回是否改判成功（要素 id 不存在时返回 ``False``，零副作用）。
        """
        rows = self.window.element_model.rows()
        self._actor = actor
        for offset, row in enumerate(rows):
            if row.element_id == element_id:
                index = self.window.element_model.index(offset, ElementTableModel.COL_CONFIRM)
                self.window.element_model.setData(
                    index, Qt.Checked if confirmed else Qt.Unchecked, Qt.CheckStateRole
                )
                return True
        return False

    def _record_review(self, row: ElementRow, confirmed: bool, actor: str = "药师") -> None:
        """落审计；被人工否决的项把否决标记同步回模型调用记录。"""
        call_id = self.call_ids.get(row.element_id) or _default_call_id(self.case_id, row.element_id)
        original = self._verdicts.get(row.element_id, row.verdict)
        from_verdict = original
        to_verdict = row.verdict
        vetoed = from_verdict != to_verdict

        metadata = {
            "call_id": call_id,
            "element_id": row.element_id,
            "actor": actor,
            "human_veto": vetoed,
            "from_verdict": from_verdict,
            "to_verdict": to_verdict,
            "confirmed": confirmed,
            "evidence_start_ms": row.evidence_start_ms,
            "basis_ref": row.basis_ref,
        }
        if self.store is not None and self.case_id:
            event = AuditEvent(
                event_id=hashlib.sha256(
                    f"{self.case_id}|{row.element_id}|{datetime.now().isoformat()}|{len(self.store.audit_for(self.case_id))}".encode("utf-8")
                ).hexdigest()[:24],
                case_id=self.case_id,
                event_type=AUDIT_HUMAN_VETO if vetoed else AUDIT_HUMAN_CONFIRM,
                actor=actor,
                detail=f"{row.element_name} 由 {from_verdict} 改判为 {to_verdict}" if vetoed else f"{row.element_name} 已确认",
                basis_ref=row.basis_ref,
                evidence_start_ms=row.evidence_start_ms,
                call_metadata=metadata,
            )
            self.store.append_audit(event)
        self._sync_model_call_veto(call_id, metadata)
        if vetoed:
            self.veto_recorded.emit(self.case_id, call_id)
        self.refresh_writeback_gating()

    def _sync_model_call_veto(self, call_id: str, metadata: dict) -> None:
        """把人工否决标记同步到模型调用记录（写回层缺席时审计已是落库位）。"""
        if not metadata.get("human_veto"):
            return
        try:  # 写回层可能还没就位，缺席时不影响接线
            from ..writeback import mark_human_veto  # type: ignore[import-not-found]
        except (ImportError, AttributeError):
            return
        mark_human_veto(call_id, metadata)

    # -- 写回 gating 与回执 ------------------------------------------------
    def refresh_writeback_gating(self) -> None:
        """存在未确认 / 未判定的适用项时，写回按钮不可用并说清原因。"""
        rows = [row for row in self.window.element_model.rows() if row.applicable]
        undecided = self.window.element_model.undecided_elements()
        unconfirmed = [row.element_name for row in rows if not row.confirmed]
        if undecided:
            reason = "存在未判定项，写回按钮不可用：" + "、".join(undecided)
            ready = False
        elif unconfirmed:
            reason = "还有要素未逐条确认：" + "、".join(unconfirmed)
            ready = False
        else:
            reason = "逐条确认后一次写回药房交代记录台账"
            ready = True
        self.window.receipt.set_writeback_ready(ready, reason=reason)

    def _on_writeback_clicked(self) -> None:
        if self.window.receipt.writeback.isEnabled():
            self.writeback_requested.emit(self.case_id)

    def set_receipt(
        self,
        receipt_no: str,
        item_count: int,
        written_at: str,
        details: Sequence[str] = (),
        expand: bool = True,
    ) -> None:
        """回执到手才把底部条改成「已写回」，并可展开逐条回执。"""
        self.window.receipt.set_receipt(receipt_no, item_count, written_at, details)
        self.window.receipt.set_expanded(expand)

    # -- 业务状态镜像 -----------------------------------------------------
    def verdict_snapshot(self) -> Dict[str, str]:
        """当前逐条要素结论（业务状态），与界面表模型互为镜像。"""
        return dict(self._verdicts)

    def confirmed_snapshot(self) -> List[str]:
        """已勾选的要素 id 列表（业务状态）。"""
        return [row.element_id for row in self.window.element_model.rows() if row.confirmed]


def build_case_rows(verdicts: Sequence[dict]) -> List[ElementRow]:
    """把 ``pipeline.run_check`` 的判定结果转成界面行（不重跑判定）。"""
    result: List[ElementRow] = []
    for item in verdicts:
        result.append(
            ElementRow(
                element_id=str(item.get("element_id", "")),
                element_name=str(item.get("element_name", "")),
                verdict=str(item.get("verdict", "unknown")),
                evidence_text=str(item.get("evidence_text", "")),
                evidence_start_ms=item.get("evidence_start_ms"),
                evidence_end_ms=item.get("evidence_end_ms"),
                basis_ref=str(item.get("basis_ref", "")),
                note=str(item.get("note", "")),
                applicable=bool(item.get("applicable", True)),
            )
        )
    return result


def build_turn_rows(turns: Sequence[dict]) -> List[TurnRow]:
    """把话轮字典转成界面行（不重跑判定）。"""
    return [
        TurnRow(
            turn_id=str(item.get("turn_id", "")),
            spk=str(item.get("spk", "")),
            text=str(item.get("text", "")),
            start_ms=int(item.get("start_ms", 0)),
            end_ms=int(item.get("end_ms", 0)),
            role=str(item.get("role", "unknown")),
        )
        for item in turns
    ]
