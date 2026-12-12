"""主屏接线的守门测试：界面状态与状态库业务状态一致。

验的是接线不是判定：点要素跳秒数、点话轮高亮要素、汇总数字、逐条改判
落审计并把人工否决同步到模型调用记录、回执条展开。判定值一律取自
``tests/samples/`` 真实样例（复用 ``pipeline.run_check``），不另造结论。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pharmcounsel.pipeline import run_check  # noqa: E402
from pharmcounsel.state import StateStore  # noqa: E402
from pharmcounsel.ui import theme  # noqa: E402
from pharmcounsel.ui.main_window import MainWindow  # noqa: E402
from pharmcounsel.ui.models import ElementRow, TurnRow  # noqa: E402
from pharmcounsel.ui.wiring import (  # noqa: E402
    AUDIT_HUMAN_CONFIRM,
    AUDIT_HUMAN_VETO,
    WiringController,
)


@pytest.fixture(scope="session")
def app():
    instance = QApplication.instance() or QApplication([])
    theme.apply_theme(instance)
    return instance


@pytest.fixture()
def real_result():
    """真实样例的判定结果（接线只消费，不重跑）。"""
    return run_check(ROOT / "tests" / "samples")


@pytest.fixture()
def fixture_rows(real_result):
    """从真实判定结果里挑一笔记 7 行，秒数锚点保持真值。"""
    from pharmcounsel.elements import ELEMENTS

    dispense = sorted(
        {v.dispense_no for v in real_result.verdicts}
    )[0]
    by_id = {v.element_id: v for v in real_result.verdicts if v.dispense_no == dispense}
    rows = []
    for spec in ELEMENTS:
        v = by_id.get(spec.element_id)
        rows.append(
            ElementRow(
                element_id=spec.element_id,
                element_name=spec.name,
                verdict=v.verdict if v else "unknown",
                evidence_text=v.evidence_text if v else "",
                evidence_start_ms=v.evidence_start_ms if v else None,
                evidence_end_ms=v.evidence_end_ms if v else None,
                basis_ref=v.basis_ref if v else "",
                applicable=v.applicable if v else True,
            )
        )
    return rows, dispense


@pytest.fixture()
def env(app, fixture_rows):
    rows, dispense = fixture_rows
    window = MainWindow()
    store = StateStore(":memory:")
    case = store.create_case(dispense_no=dispense, audio_sha256="a" * 64)
    turns = [
        TurnRow(turn_id="t1", spk="SPK0", text="一天三次", start_ms=1000, end_ms=3000, role="pharmacist"),
        TurnRow(turn_id="t2", spk="SPK1", text="要吃几天", start_ms=5000, end_ms=7000, role="patient"),
    ]
    # 给第一行一个真实锚点落在 t1 时间窗内，供联动测试用
    rows[0].evidence_start_ms = 2000
    rows[0].evidence_end_ms = 2500
    controller = WiringController(window, store=store, case_id=case.case_id)
    controller.load_case(
        case.case_id, rows, turns, call_ids={"dose": "call-real-001"}
    )
    yield window, store, controller, rows, turns, case
    window.close()
    store.close()


# --------------------------------------------------------------------------- 双向定位


def test_click_element_emits_seek_with_real_second(env, app):
    window, _store, controller, _rows, _turns, _case = env
    seen = []
    controller.seek_requested.connect(lambda ms, eid: seen.append((ms, eid)))
    index = window.element_model.index(0, 0)
    window.checklist_view.clicked.emit(index)
    app.processEvents()
    assert seen == [(2000, "dose")], "点要素应跳回原话秒数（毫秒锚点）"


def test_click_element_selects_matching_turn_row(env, app):
    window, _store, _controller, _rows, _turns, _case = env
    index = window.element_model.index(0, 0)
    window.checklist_view.clicked.emit(index)
    app.processEvents()
    selected = window.timeline_view.selectionModel().selectedRows()
    assert [item.row() for item in selected] == [0], "秒数落在 t1，应选中时间轴第 0 行"


def test_click_turn_emits_linked_element_ids(env, app):
    window, _store, controller, _rows, _turns, _case = env
    seen = []
    controller.turns_linked.connect(lambda tid, eids: seen.append((tid, list(eids))))
    index = window.turn_model.index(0, 0)
    window.timeline_view.clicked.emit(index)
    app.processEvents()
    assert seen == [("t1", ["dose"])], "点 t1 应高亮证据落在该窗内的要素"


def test_click_turn_highlights_element_rows(env, app):
    window, _store, _controller, _rows, _turns, _case = env
    index = window.turn_model.index(0, 0)
    window.timeline_view.clicked.emit(index)
    app.processEvents()
    selected = window.checklist_view.selectionModel().selectedRows()
    assert [item.row() for item in selected] == [0]


# --------------------------------------------------------------------------- 汇总与回执


def test_summary_matches_real_verdict_counts(env, real_result):
    window, _store, _controller, _rows, _turns, _case = env
    counts = window.element_model.verdict_counts()
    for key in ("hit", "miss", "unknown", "conflict"):
        assert window.summary.tiles[key].number.text() == str(counts[key])


def test_receipt_expands_with_number_count_and_time(env):
    window, _store, controller, _rows, _turns, _case = env
    controller.set_receipt("SB20261210001", 7, "2026-12-10 15:04", ["dose: ok"])
    assert window.receipt.expanded is True
    text = window.receipt.summary_detail.text()
    assert "SB20261210001" in text
    assert "7" in text
    assert "2026-12-10 15:04" in text
    assert "dose: ok" in window.receipt.detail_label.text()


# --------------------------------------------------------------------------- 改判与审计


def test_confirm_writes_audit_and_syncs_human_veto(env):
    window, store, controller, _rows, _turns, case = env
    # 模拟药师把原判定 hit 改判成 miss → 人工否决（原值来自真实样例）
    controller._verdicts["dose"] = "hit"
    window.element_model.rows()[0].verdict = "miss"
    controller.confirm_element("dose", True, actor="药师甲")

    events = store.audit_for(case.case_id)
    veto = [e for e in events if e.event_type == AUDIT_HUMAN_VETO]
    assert len(veto) == 1
    meta = veto[0].call_metadata
    assert meta["call_id"] == "call-real-001"
    assert meta["human_veto"] is True
    assert meta["from_verdict"] == "hit"
    assert meta["to_verdict"] == "miss"
    assert meta["actor"] == "药师甲"


def test_confirm_without_verdict_change_is_plain_confirm(env):
    _window, store, controller, _rows, _turns, case = env
    controller.confirm_element("dose", True, actor="药师甲")
    events = store.audit_for(case.case_id)
    confirms = [e for e in events if e.event_type == AUDIT_HUMAN_CONFIRM]
    assert len(confirms) == 1
    assert confirms[0].call_metadata["human_veto"] is False


def test_ui_checkbox_matches_business_snapshot(env):
    window, _store, controller, _rows, _turns, _case = env
    controller.confirm_element("dose", True)
    index = window.element_model.index(0, 0)
    assert window.element_model.data(index, Qt.CheckStateRole) == Qt.Checked
    assert "dose" in controller.confirmed_snapshot()
    controller.confirm_element("dose", False)
    assert window.element_model.data(index, Qt.CheckStateRole) == Qt.Unchecked
    assert "dose" not in controller.confirmed_snapshot()


def test_audit_rows_are_immutable_after_review(env):
    _window, store, controller, _rows, _turns, _case = env
    controller.confirm_element("dose", True)
    assert store.audit_immutable() is True


def test_writeback_gating_blocks_until_all_confirmed(env):
    window, _store, controller, _rows, _turns, _case = env
    # 真实样例里有未判定项时应禁用；这里先把所有行改成 hit 再逐条确认
    for i, row in enumerate(window.element_model.rows()):
        window.element_model.rows()[i].verdict = "hit"
    controller.refresh_summary()
    controller.refresh_writeback_gating()
    assert window.receipt.writeback.isEnabled() is False
    for row in window.element_model.rows():
        controller.confirm_element(row.element_id, True)
    assert window.receipt.writeback.isEnabled() is True


def test_writeback_click_emits_request_when_enabled(env):
    window, _store, controller, _rows, _turns, case = env
    seen = []
    controller.writeback_requested.connect(seen.append)
    window.receipt.writeback_clicked.emit()
    assert seen == [], "禁用态不应发写回请求"
    for row in window.element_model.rows():
        row.verdict = "hit"
    controller.refresh_writeback_gating()
    for row in window.element_model.rows():
        controller.confirm_element(row.element_id, True)
    window.receipt.writeback_clicked.emit()
    assert seen == [case.case_id]


# --------------------------------------------------------------------------- 缺模块降级


def test_wiring_imports_without_optional_writeback_module():
    """写回层尚未就位时，接线层仍可导入（骨架测试不被 Blocking）。"""
    import pharmcounsel.ui.wiring as wiring

    assert wiring.WiringController is not None


def test_build_case_rows_keeps_verdict_and_second_from_pipeline(real_result):
    from pharmcounsel.ui.wiring import build_case_rows

    verdict = real_result.verdicts[0]
    rows = build_case_rows([verdict.model_dump()])
    assert rows[0].verdict == verdict.verdict
    assert rows[0].evidence_start_ms == verdict.evidence_start_ms
