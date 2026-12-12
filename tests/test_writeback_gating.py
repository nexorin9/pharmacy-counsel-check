"""写回 gating、作废重填、只增不改审计链与脱敏断言测试。"""

from __future__ import annotations

import sqlite3

import pytest

from _writeback_fakes import confirmed_case, written_back_case
from pharmcounsel.errors import IllegalTransition, WritebackGated
from pharmcounsel.models import (
    SOURCE_AI,
    STATE_PENDING_TRANSCRIBE,
    STATE_VOID_REDO,
    STATE_WRITTEN_BACK,
    VERDICT_HIT,
    VERDICT_UNKNOWN,
    ElementVerdict,
    WritebackReceipt,
)
from pharmcounsel.state import StateStore
from pharmcounsel.writeback.gating import (
    EXPORT_FIELDS,
    PII_FIELDS,
    DesensitizationError,
    append_audit_chain,
    assert_no_pii_fields,
    blocking_items,
    check_writeback_gate,
    export_rows,
    void_and_refill,
)


def verdict(element_id, verdict_value, *, applicable=True, start_ms=12345, note=""):
    return ElementVerdict(
        dispense_no="D-1",
        element_id=element_id,
        element_name=f"要素-{element_id}",
        verdict=verdict_value,
        evidence_start_ms=start_ms,
        basis_ref="处方管理办法|第三十三条",
        source=SOURCE_AI,
        confidence=0.7,
        applicable=applicable,
        note=note,
    )


def test_适用未判定项阻断写回并列出具体哪几项():
    items = [
        verdict("dose", VERDICT_HIT),
        verdict("prepay_ratio", VERDICT_UNKNOWN, note="缺医保参数"),
        verdict("same_class", VERDICT_UNKNOWN, applicable=False),
    ]

    blocked = blocking_items(items)
    assert [item["element_id"] for item in blocked] == ["prepay_ratio"]
    assert blocked[0]["reason"] == "缺医保参数"

    with pytest.raises(WritebackGated) as excinfo:
        check_writeback_gate(items)
    assert "prepay_ratio" in str(excinfo.value)
    assert excinfo.value.context["blocking"] == "prepay_ratio"
    assert excinfo.value.context["count"] == 1


def test_不适用项不阻断写回():
    check_writeback_gate(
        [verdict("prepay_ratio", VERDICT_UNKNOWN, applicable=False), verdict("dose", VERDICT_HIT)]
    )


def test_没有未判定项放行():
    check_writeback_gate([verdict("dose", VERDICT_HIT), verdict("course", VERDICT_HIT)])


def test_作废重填生成新版本且旧版本保留():
    store = StateStore(":memory:")
    old = written_back_case(store)

    new_case = void_and_refill(store, old.case_id, actor="药师甲")

    assert new_case.case_id != old.case_id
    assert new_case.version == old.version + 1
    assert new_case.state == STATE_PENDING_TRANSCRIBE
    assert store.get_case(old.case_id).state == STATE_VOID_REDO, "旧版本保留可查（已作废待重填）"
    events = [event.event_type for event in store.audit_for(old.case_id)]
    assert "NEW_VERSION" in events
    assert "VOID_REDO_LINK" in events
    assert store.get_case(old.case_id).version == old.version


def test_非已写回状态不能作废():
    store = StateStore(":memory:")
    case = confirmed_case(store)
    with pytest.raises(IllegalTransition):
        void_and_refill(store, case.case_id)
    assert store.get_case(case.case_id).state != STATE_VOID_REDO


def test_审计链只增不改且含依据秒数确认人与版本快照():
    store = StateStore(":memory:")
    case = confirmed_case(store)
    items = [verdict("dose", VERDICT_HIT), verdict("frequency", VERDICT_HIT)]

    event_ids = append_audit_chain(
        store,
        case.case_id,
        items,
        confirmed_by="药师甲",
        param_version="P-2026-01",
        catalog_version="C-2026-01",
        model_metadata={"call_id": "call-1", "model": "qwen-plus", "input_hash": "h1"},
    )

    assert len(event_ids) == 2
    events = [event for event in store.audit_for(case.case_id) if event.event_type == "EVIDENCE_CHAIN"]
    assert len(events) == 2
    first = events[0]
    assert first.basis_ref == "处方管理办法|第三十三条"
    assert first.evidence_start_ms == 12345
    assert first.actor == "药师甲"
    assert first.param_version == "P-2026-01"
    assert first.catalog_version == "C-2026-01"
    assert first.call_metadata["call_id"] == "call-1"
    assert first.call_metadata["model"] == "qwen-plus"
    assert first.call_metadata["confirmed_by"] == "药师甲"
    assert store.audit_immutable() is True
    with pytest.raises(sqlite3.IntegrityError):
        store._conn.execute("UPDATE audit SET detail='篡改' WHERE event_id=?", (first.event_id,))
    store._conn.rollback()


def test_模型调用元数据进审计链():
    store = StateStore(":memory:")
    case = confirmed_case(store)
    append_audit_chain(
        store,
        case.case_id,
        [verdict("dose", VERDICT_HIT)],
        model_metadata={"call_id": "call-9", "http_status": 200, "elapsed_ms": 31},
    )
    event = next(e for e in store.audit_for(case.case_id) if e.event_type == "EVIDENCE_CHAIN")
    assert event.call_metadata["call_id"] == "call-9"
    assert event.call_metadata["http_status"] == 200
    assert event.call_metadata["source"] == SOURCE_AI


def test_导出物走字段白名单且无患者身份字段():
    receipt = WritebackReceipt(receipt_no="R-1", case_id="c1", item_count=1)
    rows = export_rows(
        [
            verdict("dose", VERDICT_HIT, start_ms=12345),
            verdict("frequency", VERDICT_HIT, start_ms=28600),
        ],
        receipt=receipt,
    )

    assert len(rows) == 2
    assert rows[0]["evidence_start_s"] == 12.345
    assert rows[1]["evidence_start_s"] == 28.6
    assert all(set(row) <= set(EXPORT_FIELDS) | {"receipt_no", "written_at"} for row in rows)
    assert all("姓名" not in key and "证件号" not in key and "住院号" not in key for row in rows for key in row)
    assert_no_pii_fields(rows)


def test_出现姓名证件号住院号字段时导出被阻断():
    bad_rows = [
        {"姓名": "张三", "element_id": "dose"},
        {"证件号": "x", "element_id": "dose"},
        {"住院号": "x", "element_id": "dose"},
        {"patient_name": "张三", "element_id": "dose"},
    ]
    for row in bad_rows:
        with pytest.raises(DesensitizationError):
            assert_no_pii_fields([row])
    assert {"姓名", "证件号", "住院号", "patient_name"} <= PII_FIELDS


def test_证件号形态的值被拒但医保23位编码不误报():
    with pytest.raises(DesensitizationError):
        assert_no_pii_fields([{"note": "患者 110101199001011234 自述"}])
    assert_no_pii_fields([{"drug_code": "XJ12345678901234567890123"}])


def test_导出物不含音频本体字段():
    rows = export_rows([verdict("dose", VERDICT_HIT)])
    text = str(rows)
    for forbidden in ("audio_path", "audio_body", "录音本体", "base64"):
        assert forbidden not in text
