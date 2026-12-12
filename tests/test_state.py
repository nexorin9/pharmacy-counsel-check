"""Task 4 守门测试：本机状态库的行为契约。

逐条验证：
1. 合法迁移逐条通过（主链 + 五个分支）；
2. 非法迁移抛 IllegalTransition，且状态不被静默改动；
3. 重复幂等键被唯一索引拦下，只写一次；
4. 审计行不可改（SQLite 触发器 UPDATE / DELETE 都拒绝）；
5. 按笔分层（要素/审计/回执互不串味）；
6. 版本只增不改（new_version 生成新行，旧行保留）；
7. 录音本体不入库，只留路径 + sha256。

这些用例不重写状态库，只对 state.py 的真实行为做断言。
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date, datetime

import pytest

from pharmcounsel.errors import IllegalTransition
from pharmcounsel.models import (
    ALLOWED_TRANSITIONS,
    CASE_STATES,
    STATE_CONFIRMED,
    STATE_INDETERMINATE,
    STATE_PENDING_REVIEW,
    STATE_PENDING_SUPPLEMENT,
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBE_FAILED,
    STATE_TRANSCRIBING,
    STATE_VOID_REDO,
    STATE_WRITTEN_BACK,
    STATE_WRITEBACK_RETRY,
    AuditEvent,
    WritebackReceipt,
)
from pharmcounsel.state import StateStore, idempotency_key

DISPENSE = "FY20261121001"
AUDIO_SHA = "a" * 64


@pytest.fixture
def store():
    db = StateStore(":memory:")
    yield db
    db.close()


def _make_case(store, dispense_no=DISPENSE, audio_sha=AUDIO_SHA, **kwargs):
    return store.create_case(dispense_no, audio_sha, audio_path="/inbox/W03/clip.wav", **kwargs)


def _drive_to(store, case_id, states):
    """沿给定状态序列逐条迁移。"""
    for state in states:
        store.transition(case_id, state)
    return store.get_case(case_id)


# ---------------------------------------------------------------------------
# 1. 合法迁移逐条通过
# ---------------------------------------------------------------------------


def test_主链五步逐条通过(store):
    case = _make_case(store)
    assert case.state == STATE_PENDING_TRANSCRIBE
    for to_state in (
        STATE_TRANSCRIBING,
        STATE_PENDING_REVIEW,
        STATE_CONFIRMED,
        STATE_WRITTEN_BACK,
    ):
        moved = store.transition(case.case_id, to_state)
        assert moved.state == to_state


def test_主链每一步都写审计(store):
    case = _make_case(store)
    for state in (STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK):
        store.transition(case.case_id, state, actor="pharmacist", detail=f"到 {state}")
    events = store.audit_for(case.case_id)
    assert len(events) == 4
    assert [e.to_state for e in events] == [
        STATE_TRANSCRIBING,
        STATE_PENDING_REVIEW,
        STATE_CONFIRMED,
        STATE_WRITTEN_BACK,
    ]
    assert all(e.event_type == "STATE_TRANSITION" for e in events)
    assert all(e.actor == "pharmacist" for e in events)


@pytest.mark.parametrize(
    "states",
    [
        [STATE_TRANSCRIBING, STATE_TRANSCRIBE_FAILED, STATE_PENDING_TRANSCRIBE],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_PENDING_SUPPLEMENT, STATE_PENDING_REVIEW],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_INDETERMINATE, STATE_PENDING_REVIEW],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_INDETERMINATE, STATE_PENDING_SUPPLEMENT],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITEBACK_RETRY, STATE_WRITTEN_BACK],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITEBACK_RETRY, STATE_WRITEBACK_RETRY],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK, STATE_VOID_REDO],
    ],
)
def test_七条分支迁移逐条通过(store, states):
    case = _make_case(store)
    moved = _drive_to(store, case.case_id, states)
    assert moved.state == states[-1]


@pytest.mark.parametrize(
    "from_state,to_state",
    [(s, t) for s, targets in ALLOWED_TRANSITIONS.items() for t in targets],
)
def test_迁移表每一条边都可执行(store, from_state, to_state):
    """从初始态走到 from_state，再走声明的这条边，必须成功。"""
    path_to = {
        STATE_PENDING_TRANSCRIBE: [],
        STATE_TRANSCRIBING: [STATE_TRANSCRIBING],
        STATE_PENDING_REVIEW: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW],
        STATE_CONFIRMED: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED],
        STATE_WRITTEN_BACK: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK],
        STATE_PENDING_SUPPLEMENT: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_PENDING_SUPPLEMENT],
        STATE_TRANSCRIBE_FAILED: [STATE_TRANSCRIBING, STATE_TRANSCRIBE_FAILED],
        STATE_INDETERMINATE: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_INDETERMINATE],
        STATE_WRITEBACK_RETRY: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITEBACK_RETRY],
        STATE_VOID_REDO: [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK, STATE_VOID_REDO],
    }
    case = _make_case(store)
    _drive_to(store, case.case_id, path_to[from_state])
    moved = store.transition(case.case_id, to_state)
    assert moved.state == to_state
    assert set(CASE_STATES) >= {from_state, to_state}


# ---------------------------------------------------------------------------
# 2. 非法迁移抛错且不静默改状态
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "states,illegal",
    [
        ([], STATE_WRITTEN_BACK),
        ([STATE_TRANSCRIBING], STATE_CONFIRMED),
        ([STATE_TRANSCRIBING, STATE_PENDING_REVIEW], STATE_WRITTEN_BACK),
        ([STATE_TRANSCRIBING, STATE_PENDING_REVIEW], STATE_PENDING_TRANSCRIBE),
        ([STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED], STATE_PENDING_REVIEW),
        ([STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK], STATE_CONFIRMED),
    ],
)
def test_非法迁移抛错且状态不变(store, states, illegal):
    case = _make_case(store)
    _drive_to(store, case.case_id, states)
    before = store.get_case(case.case_id)
    with pytest.raises(IllegalTransition) as excinfo:
        store.transition(case.case_id, illegal)
    assert excinfo.value.code == "ILLEGAL_TRANSITION"
    assert excinfo.value.context["to_state"] == illegal
    after = store.get_case(case.case_id)
    assert after.state == before.state, "失败不得静默改状态"
    assert after.version == before.version


def test_未知状态抛错(store):
    case = _make_case(store)
    with pytest.raises(IllegalTransition) as excinfo:
        store.transition(case.case_id, "not_a_state")
    assert "未知状态" in str(excinfo.value)


def test_不存在的笔迁移抛错(store):
    with pytest.raises(IllegalTransition) as excinfo:
        store.transition("missing-case", STATE_TRANSCRIBING)
    assert "找不到" in str(excinfo.value)


def test_非法迁移不写审计(store):
    case = _make_case(store)
    before = len(store.audit_for(case.case_id))
    with pytest.raises(IllegalTransition):
        store.transition(case.case_id, STATE_WRITTEN_BACK)
    assert len(store.audit_for(case.case_id)) == before


def test_迁移携带错误码(store):
    case = _make_case(store)
    moved = store.transition(
        case.case_id,
        STATE_TRANSCRIBE_FAILED,
        error_code="ASR_UNREACHABLE",
        detail="端点不可达",
    )
    assert moved.error_code == "ASR_UNREACHABLE"
    event = store.audit_for(case.case_id)[-1]
    assert event.detail == "端点不可达"
    assert event.to_state == STATE_TRANSCRIBE_FAILED


# ---------------------------------------------------------------------------
# 3. 幂等键与唯一索引
# ---------------------------------------------------------------------------


def test_幂等键只由发药单号与音频摘要决定():
    key = idempotency_key(DISPENSE, AUDIO_SHA)
    assert key == hashlib.sha256(f"{DISPENSE}|{AUDIO_SHA}".encode("utf-8")).hexdigest()
    assert key == idempotency_key(DISPENSE, AUDIO_SHA)
    assert key != idempotency_key(DISPENSE + "-2", AUDIO_SHA)
    assert key != idempotency_key(DISPENSE, "b" * 64)


def test_重复投递同一笔只写一次(store):
    first = _make_case(store)
    second = store.create_case(DISPENSE, AUDIO_SHA, audio_path="/inbox/W03/clip.wav")
    assert first.case_id == second.case_id == idempotency_key(DISPENSE, AUDIO_SHA)
    assert store.count_cases() == 1
    assert second.created_at == first.created_at


def test_唯一索引真实存在(store):
    indexes = store._conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' OR type='table'"
    ).fetchall()
    ddl = " ".join(str(row[0] or "") for row in indexes)
    assert "UNIQUE(dispense_no, audio_sha256, version)" in ddl


def test_绕过create_case直接插重复键被唯一索引拦下(store):
    _make_case(store)
    with pytest.raises(sqlite3.IntegrityError):
        store._conn.execute(
            "INSERT INTO cases (case_id,dispense_no,audio_sha256,audio_path,window_id,"
            "drug_code,drug_name,state,version,error_code,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("another-id", DISPENSE, AUDIO_SHA, "", "", "", "", STATE_PENDING_TRANSCRIBE, 1, "", "t", "t"),
        )
    assert store.count_cases() == 1


def test_find_by_idempotency命中同一笔(store):
    case = _make_case(store)
    found = store.find_by_idempotency(DISPENSE, AUDIO_SHA)
    assert found is not None and found.case_id == case.case_id
    assert store.find_by_idempotency(DISPENSE, "c" * 64) is None


def test_不同发药单号不同音频摘要是不同笔(store):
    a = _make_case(store, "FY-A", "a" * 64)
    b = _make_case(store, "FY-B", "a" * 64)
    c = _make_case(store, "FY-A", "b" * 64)
    assert len({a.case_id, b.case_id, c.case_id}) == 3
    assert store.count_cases() == 3


# ---------------------------------------------------------------------------
# 4. 审计行不可改
# ---------------------------------------------------------------------------


def test_审计表存在阻止更新的触发器(store):
    triggers = [
        row[0]
        for row in store._conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
    ]
    assert "audit_no_update" in triggers
    assert "audit_no_delete" in triggers


def test_直接UPDATE审计行被拒绝(store):
    case = _make_case(store)
    store.transition(case.case_id, STATE_TRANSCRIBING)
    event_id = store.audit_for(case.case_id)[0].event_id
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        store._conn.execute("UPDATE audit SET detail='篡改' WHERE event_id=?", (event_id,))
    assert "AUDIT_IMMUTABLE" in str(excinfo.value)
    store._conn.rollback()
    assert store.audit_for(case.case_id)[0].detail != "篡改"


def test_直接DELETE审计行被拒绝(store):
    case = _make_case(store)
    store.transition(case.case_id, STATE_TRANSCRIBING)
    with pytest.raises(sqlite3.IntegrityError) as excinfo:
        store._conn.execute("DELETE FROM audit WHERE case_id=?", (case.case_id,))
    assert "AUDIT_IMMUTABLE" in str(excinfo.value)
    store._conn.rollback()
    assert len(store.audit_for(case.case_id)) == 1


def test_audit_immutable自检返回真(store):
    case = _make_case(store)
    store.transition(case.case_id, STATE_TRANSCRIBING)
    assert store.audit_immutable() is True


def test_append_audit落库字段完整(store):
    case = _make_case(store)
    event = AuditEvent(
        event_id="evt-001",
        case_id=case.case_id,
        event_type="COVERAGE_PARAM_MISSING",
        actor="rule-engine",
        detail="参数表无该 drug_code",
        basis_ref="《基本医疗保险用药管理暂行办法》 第二十五条",
        evidence_start_ms=12500,
        param_version="2026-Q3",
        catalog_version="2026-11-01",
        call_metadata={"call_id": "c-1", "http_status": 200},
    )
    assert store.append_audit(event) == "evt-001"
    got = store.audit_for(case.case_id)[0]
    assert got.basis_ref == event.basis_ref
    assert got.evidence_start_ms == 12500
    assert got.param_version == "2026-Q3"
    assert got.catalog_version == "2026-11-01"
    assert got.call_metadata == {"call_id": "c-1", "http_status": 200}


def test_重复event_id被唯一约束拒绝(store):
    case = _make_case(store)
    payload = dict(event_id="evt-dup", case_id=case.case_id, event_type="X")
    store.append_audit(AuditEvent(**payload))
    with pytest.raises(sqlite3.IntegrityError):
        store.append_audit(AuditEvent(**payload))


# ---------------------------------------------------------------------------
# 5. 按笔分层
# ---------------------------------------------------------------------------


def test_要素按笔分层互不串味(store):
    a = _make_case(store, "FY-A", "a" * 64)
    b = _make_case(store, "FY-B", "b" * 64)
    store.save_verdicts(a.case_id, [{"element_id": "dose", "verdict": "hit", "text": "A 的两粒"}])
    store.save_verdicts(b.case_id, [{"element_id": "dose", "verdict": "miss", "text": "B 没说"}])
    assert len(store.verdicts_for(a.case_id)) == 1
    assert store.verdicts_for(a.case_id)[0]["text"] == "A 的两粒"
    assert store.verdicts_for(b.case_id)[0]["text"] == "B 没说"


def test_保存要素返回条数且payload原样回读(store):
    case = _make_case(store)
    rows = [
        {"element_id": "dose", "verdict": "hit", "evidence_start_ms": 1200, "basis_ref": "第三十三条"},
        {"element_id": "course", "verdict": "unknown", "note": "无配置"},
    ]
    assert store.save_verdicts(case.case_id, rows) == 2
    got = store.verdicts_for(case.case_id)
    assert [r["element_id"] for r in got] == ["dose", "course"]
    assert got[0]["evidence_start_ms"] == 1200
    assert got[1]["note"] == "无配置"


def test_审计按笔分层(store):
    a = _make_case(store, "FY-A", "a" * 64)
    b = _make_case(store, "FY-B", "b" * 64)
    store.transition(a.case_id, STATE_TRANSCRIBING)
    assert len(store.audit_for(a.case_id)) == 1
    assert store.audit_for(b.case_id) == []


def test_回执按笔分层且逐条内容可回读(store):
    a = _make_case(store, "FY-A", "a" * 64)
    b = _make_case(store, "FY-B", "b" * 64)
    store.save_receipt(
        WritebackReceipt(
            receipt_no="R-001", case_id=a.case_id, item_count=7,
            written_at=datetime(2026, 11, 21, 10, 0, 0),
            per_item={"dose": "ok", "frequency": "ok"},
            status="ok",
        )
    )
    got = store.receipt_for(a.case_id)
    assert got is not None and got.item_count == 7
    assert got.per_item == {"dose": "ok", "frequency": "ok"}
    assert store.receipt_for(b.case_id) is None


def test_list_cases按状态过滤(store):
    a = _make_case(store, "FY-A", "a" * 64)
    b = _make_case(store, "FY-B", "b" * 64)
    store.transition(a.case_id, STATE_TRANSCRIBING)
    assert [c.case_id for c in store.list_cases(STATE_TRANSCRIBING)] == [a.case_id]
    assert {c.case_id for c in store.list_cases()} == {a.case_id, b.case_id}


def test_count_writeback_requests统计写回审计(store):
    case = _make_case(store)
    assert store.count_writeback_requests() == 0
    store.append_audit(AuditEvent(event_id="w1", case_id=case.case_id, event_type="WRITEBACK"))
    store.append_audit(AuditEvent(event_id="w2", case_id=case.case_id, event_type="WRITEBACK"))
    store.append_audit(AuditEvent(event_id="s1", case_id=case.case_id, event_type="STATE_TRANSITION"))
    assert store.count_writeback_requests() == 2


# ---------------------------------------------------------------------------
# 6. 版本只增不改
# ---------------------------------------------------------------------------


def test_版本从1开始(store):
    assert _make_case(store).version == 1


def test_new_version只在作废待重填可用(store):
    case = _make_case(store)
    with pytest.raises(IllegalTransition) as excinfo:
        store.new_version(case.case_id)
    assert "作废待重填" in str(excinfo.value)
    for states in (
        [STATE_TRANSCRIBING],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW],
        [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED],
    ):
        other = _make_case(store, f"FY-{len(states)}", "d" * 64)
        _drive_to(store, other.case_id, states)
        with pytest.raises(IllegalTransition):
            store.new_version(other.case_id)


def test_new_version同键生成新版本且旧行保留(store):
    """作废重填生成新版本：唯一键为 (dispense_no, audio_sha256, version)，
    同业务键的不同版本可共存；旧版本原样保留（只增不改）。"""
    case = _make_case(store)
    _drive_to(store, case.case_id, [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK, STATE_VOID_REDO])
    new = store.new_version(case.case_id)
    assert new.version == case.version + 1 == 2
    assert new.case_id != case.case_id
    assert new.state == STATE_PENDING_TRANSCRIBE
    assert new.dispense_no == case.dispense_no
    assert new.audio_sha256 == case.audio_sha256
    assert store.count_cases() == 2, "旧版本 + 新版本共存"
    old = store.get_case(case.case_id)
    assert old.state == STATE_VOID_REDO, "旧版本状态不变"
    assert old.version == 1


def test_new_version写NEW_VERSION审计且幂等查询返回最新(store):
    """生成新版本写 NEW_VERSION 审计（只增）；按幂等键查返回最新版本。"""
    case = _make_case(store)
    _drive_to(store, case.case_id, [STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK, STATE_VOID_REDO])
    audit_before = store.audit_for(case.case_id)
    new = store.new_version(case.case_id)
    events = [e.event_type for e in store.audit_for(case.case_id)]
    assert "NEW_VERSION" in events, "写 NEW_VERSION 审计"
    assert len(events) == len(audit_before) + 1
    assert any(e.event_type == "NEW_VERSION" and e.to_state == STATE_PENDING_TRANSCRIBE
               for e in store.audit_for(case.case_id))
    latest = store.find_by_idempotency(case.dispense_no, case.audio_sha256)
    assert latest is not None and latest.case_id == new.case_id
    assert latest.version == 2


def test_new_version不存在的笔抛错(store):
    with pytest.raises(IllegalTransition):
        store.new_version("missing")


def test_版本在合法迁移中保持不变(store):
    case = _make_case(store)
    for state in (STATE_TRANSCRIBING, STATE_PENDING_REVIEW, STATE_CONFIRMED, STATE_WRITTEN_BACK):
        assert store.transition(case.case_id, state).version == 1


def test_版本字段默认值为1且不可通过公开API改写(store):
    assert _make_case(store).version == 1
    assert not hasattr(store, "update_version")
    assert not hasattr(store, "set_version")


# ---------------------------------------------------------------------------
# 7. 录音本体不入库
# ---------------------------------------------------------------------------


def test_cases表没有音频二进制列(store):
    columns = {
        row[1]: row[2]
        for row in store._conn.execute("PRAGMA table_info(cases)")
    }
    assert {"audio_path", "audio_sha256"} <= columns.keys()
    assert not any("blob" in str(dtype).lower() for dtype in columns.values())
    assert not any("audio" in name and name not in ("audio_path", "audio_sha256") for name in columns)


def test_录音只留路径与摘要(store):
    case = store.create_case(
        DISPENSE, AUDIO_SHA,
        audio_path="/inbox/W03/20261121_091150.wav",
        window_id="W03",
    )
    assert case.audio_path == "/inbox/W03/20261121_091150.wav"
    assert case.audio_sha256 == AUDIO_SHA
    row = store._conn.execute("SELECT * FROM cases WHERE case_id=?", (case.case_id,)).fetchone()
    assert set(row.keys()) == {
        "case_id", "dispense_no", "audio_sha256", "audio_path", "window_id",
        "drug_code", "drug_name", "state", "version", "error_code",
        "created_at", "updated_at",
    }


def test_case_id本身不含音频路径(store):
    case = _make_case(store)
    assert "/inbox" not in case.case_id
    assert ".wav" not in case.case_id


def test_落盘库重开后行为一致():
    """用工作区内临时文件，避开沙箱对系统临时目录 mkdir 的拦截。"""
    from pathlib import Path

    path = Path(__file__).resolve().parent / "_state_reopen_test.db"
    if path.exists():
        path.unlink()
    db1 = StateStore(path)
    try:
        case = _make_case(db1)
        db1.transition(case.case_id, STATE_TRANSCRIBING)
    finally:
        db1.close()
    db2 = StateStore(path)
    try:
        assert db2.get_case(case.case_id).state == STATE_TRANSCRIBING
        assert len(db2.audit_for(case.case_id)) == 1
        assert db2.audit_immutable() is True
    finally:
        db2.close()
        path.unlink(missing_ok=True)


def test_日期类型字段保持pydantic语义(store):
    case = _make_case(store)
    assert isinstance(case.created_at, datetime)
    event = AuditEvent(
        event_id="evt-date", case_id=case.case_id, event_type="X",
        created_at=datetime(2026, 11, 21, 9, 0, 0),
    )
    store.append_audit(event)
    assert store.audit_for(case.case_id)[0].created_at.date() == date(2026, 11, 21)
