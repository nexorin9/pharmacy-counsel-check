"""Task 32：六条降级路径矩阵的可执行断言。"""

from __future__ import annotations

import pytest

from pharmcounsel.models import (
    STATE_CONFIRMED,
    STATE_INDETERMINATE,
    STATE_PENDING_REVIEW,
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBE_FAILED,
    STATE_TRANSCRIBING,
    STATE_WRITEBACK_RETRY,
    WritebackReceipt,
)
from pharmcounsel.state import StateStore
from pharmcounsel.verdict.degrade import (
    DEGRADE_RULES,
    RULE_BY_PATH,
    apply_degrade,
    partial_retry_items,
    record_writeback_attempt,
    rule_for,
)
from pharmcounsel.verdict.dsl import resolve_basis_path

EXPECTED_PATHS = {
    "ASR_UNREACHABLE", "ASR_NO_SPEAKER", "CATALOG_UNAVAILABLE",
    "COVERAGE_PARAM_MISSING", "DISPENSE_AMBIGUOUS", "WRITEBACK_PARTIAL",
}


def _prepared_store(path_id: str) -> tuple[StateStore, str]:
    store = StateStore(":memory:")
    case = store.create_case(f"FY-{path_id}", f"sha-{path_id}")
    target = rule_for(path_id).from_state
    if target == STATE_PENDING_REVIEW or target in (STATE_CONFIRMED, STATE_INDETERMINATE):
        store.transition(case.case_id, STATE_TRANSCRIBING)
        store.transition(case.case_id, STATE_PENDING_REVIEW)
    if target == STATE_CONFIRMED:
        store.transition(case.case_id, STATE_CONFIRMED)
    return store, case.case_id


def _assert_failure_is_clean(store: StateStore, case_id: str, path_id: str) -> None:
    rule = rule_for(path_id)
    outcome = apply_degrade(store, case_id, path_id)
    case = store.get_case(case_id)
    assert case is not None
    assert case.state == rule.to_state, f"{path_id} 状态迁移错误"
    assert store.verdicts_for(case_id) == [], f"{path_id} 失败时新增了要素行"
    assert store.count_writeback_requests() == 0, f"{path_id} 失败时发出了写回请求"
    assert outcome.verdict_rows == 0
    assert outcome.writeback_requests == 0
    assert case.error_code == rule.error_code or rule.from_state == rule.to_state
    assert store.audit_for(case_id), "降级必须留痕"


def test_矩阵六条路径齐备且依据可溯源():
    assert len(DEGRADE_RULES) == 6
    assert set(RULE_BY_PATH) == EXPECTED_PATHS
    for rule in DEGRADE_RULES:
        assert rule.error_code
        assert rule.from_state and rule.to_state
        assert rule.emits_elements is False
        path = resolve_basis_path(rule.basis.path)
        assert path is not None, f"依据文件不存在：{rule.basis.path}"
        text = path.read_text(encoding="utf-8", errors="replace")
        assert rule.basis.doc_no in text or rule.basis.doc_no.replace(" ", "") in text.replace(" ", "")
        # 字典正文用「## 4.」小节号，矩阵写「第 4 节」，去掉前缀再核对正文
        assert rule.basis.clause.replace("第 4 节 ", "") in text


@pytest.mark.parametrize("path_id", [
    "ASR_UNREACHABLE", "ASR_NO_SPEAKER", "CATALOG_UNAVAILABLE",
    "COVERAGE_PARAM_MISSING", "DISPENSE_AMBIGUOUS",
])
def test_五条失败路径零要素零写回状态迁移正确(path_id: str):
    store, case_id = _prepared_store(path_id)
    _assert_failure_is_clean(store, case_id, path_id)
    store.close()


def test_ASR不可达迁移到转写失败():
    store, case_id = _prepared_store("ASR_UNREACHABLE")
    _assert_failure_is_clean(store, case_id, "ASR_UNREACHABLE")
    assert store.get_case(case_id).state == STATE_TRANSCRIBE_FAILED
    store.close()


def test_时间窗歧义迁移到不可判定():
    store, case_id = _prepared_store("DISPENSE_AMBIGUOUS")
    _assert_failure_is_clean(store, case_id, "DISPENSE_AMBIGUOUS")
    assert store.get_case(case_id).state == STATE_INDETERMINATE
    store.close()


def test_写回部分成功只重投未成功条目():
    store, case_id = _prepared_store("WRITEBACK_PARTIAL")
    apply_degrade(store, case_id, "WRITEBACK_PARTIAL")
    assert store.get_case(case_id).state == STATE_WRITEBACK_RETRY
    assert store.verdicts_for(case_id) == []

    items = [{"item_id": name} for name in ("item-a", "item-b", "item-c")]
    record_writeback_attempt(store, case_id, items)
    receipt = WritebackReceipt(
        receipt_no="R-PARTIAL-1",
        case_id=case_id,
        per_item={"item-a": "ok", "item-b": "failed", "item-c": "failed"},
        status="partial",
    )
    store.save_receipt(receipt)

    retry = partial_retry_items(receipt, items)
    assert [item["item_id"] for item in retry] == ["item-b", "item-c"]
    assert "item-a" not in [item["item_id"] for item in retry]
    record_writeback_attempt(store, case_id, retry)

    assert store.count_writeback_requests() == 2
    audits = store.audit_for(case_id)
    writebacks = [event for event in audits if event.event_type == "WRITEBACK"]
    assert writebacks[-1].call_metadata["item_ids"] == ["item-b", "item-c"]
    assert store.verdicts_for(case_id) == []
    store.close()


def test_全部成功后不再重投():
    receipt = WritebackReceipt(
        receipt_no="R-OK-1", case_id="x",
        per_item={"item-a": "ok", "item-b": "ok"}, status="ok",
    )
    assert partial_retry_items(receipt, [{"item_id": "item-a"}, {"item_id": "item-b"}]) == []


def test_未知降级路径被拒绝():
    with pytest.raises(ValueError):
        rule_for("NOT_A_REAL_PATH")
    with pytest.raises(ValueError):
        apply_degrade(StateStore(":memory:"), "missing", "ASR_UNREACHABLE")
