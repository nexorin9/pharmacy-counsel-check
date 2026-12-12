"""状态机守卫测试：合法迁移逐条通过、非法迁移给可读原因且不改状态。"""

from __future__ import annotations

import pytest

from pharmcounsel.errors import IllegalTransition
from pharmcounsel.models import (
    ALLOWED_TRANSITIONS,
    CASE_STATES,
    STATE_CONFIRMED,
    STATE_PENDING_REVIEW,
    STATE_PENDING_SUPPLEMENT,
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBE_FAILED,
    STATE_TRANSCRIBING,
    STATE_VOID_REDO,
    STATE_WRITEBACK_RETRY,
    STATE_WRITTEN_BACK,
)
from pharmcounsel.state import StateStore
from pharmcounsel.state_machine import StateMachine


def set_state(store, case_id, state):
    """仅测试夹具用：直接落到指定 from_state，再验证守卫行为。"""
    store._conn.execute("UPDATE cases SET state=? WHERE case_id=?", (state, case_id))
    store._conn.commit()


def test_合法迁移逐条通过():
    store = StateStore(":memory:")
    guard = StateMachine(store)
    checked = 0
    for from_state, to_states in ALLOWED_TRANSITIONS.items():
        for to_state in sorted(to_states):
            case = store.create_case(f"D-{checked}", f"sha-{checked}")
            set_state(store, case.case_id, from_state)
            updated = guard.transition(case.case_id, to_state, actor="tester")
            assert updated.state == to_state
            assert store.get_case(case.case_id).state == to_state
            checked += 1
    assert checked > 0
    assert set(ALLOWED_TRANSITIONS) <= set(CASE_STATES)


def test_非法迁移抛错并给可读原因且不改状态():
    store = StateStore(":memory:")
    guard = StateMachine(store)
    case = store.create_case("D-1", "sha-1")

    with pytest.raises(IllegalTransition) as excinfo:
        guard.transition(case.case_id, STATE_WRITTEN_BACK, actor="tester")

    message = str(excinfo.value)
    assert "待转写" not in message or "非法迁移" in message
    assert "不能迁往" in message
    assert "只允许迁往" in message
    assert "transcribing" in excinfo.value.context["allowed"]
    assert store.get_case(case.case_id).state == STATE_PENDING_TRANSCRIBE


def test_未知状态被拒():
    store = StateStore(":memory:")
    guard = StateMachine(store)
    case = store.create_case("D-1", "sha-1")
    with pytest.raises(IllegalTransition) as excinfo:
        guard.transition(case.case_id, "not_a_state")
    assert "未知状态" in str(excinfo.value)


def test_不存在的case被拒():
    store = StateStore(":memory:")
    guard = StateMachine(store)
    with pytest.raises(IllegalTransition) as excinfo:
        guard.transition("missing-case", STATE_TRANSCRIBING)
    assert "找不到这笔" in str(excinfo.value)


def test_legal_next返回当前态的合法后继():
    store = StateStore(":memory:")
    guard = StateMachine(store)
    case = store.create_case("D-1", "sha-1")
    assert guard.legal_next(case.case_id) == tuple(
        sorted(ALLOWED_TRANSITIONS[STATE_PENDING_TRANSCRIBE])
    )
    set_state(store, case.case_id, STATE_CONFIRMED)
    assert set(guard.legal_next(case.case_id)) == {STATE_WRITTEN_BACK, STATE_WRITEBACK_RETRY}


def test_每条合法迁移都落审计():
    store = StateStore(":memory:")
    guard = StateMachine(store)
    case = store.create_case("D-1", "sha-1")
    guard.transition(case.case_id, STATE_TRANSCRIBING, actor="system", detail="转写开始")
    guard.transition(case.case_id, STATE_PENDING_REVIEW, actor="system")
    guard.transition(case.case_id, STATE_CONFIRMED, actor="药师甲")
    guard.transition(case.case_id, STATE_WRITTEN_BACK, actor="system")
    guard.transition(case.case_id, STATE_VOID_REDO, actor="药师甲")

    events = [event for event in store.audit_for(case.case_id) if event.event_type == "STATE_TRANSITION"]
    assert len(events) == 5
    assert [event.from_state for event in events] == [
        STATE_PENDING_TRANSCRIBE,
        STATE_TRANSCRIBING,
        STATE_PENDING_REVIEW,
        STATE_CONFIRMED,
        STATE_WRITTEN_BACK,
    ]
    assert [event.to_state for event in events][-1] == STATE_VOID_REDO


def test_失败分支迁移也可用守卫完成():
    store = StateStore(":memory:")
    guard = StateMachine(store)

    case_a = store.create_case("D-A", "sha-a")
    guard.transition(case_a.case_id, STATE_TRANSCRIBING)
    guard.transition(case_a.case_id, STATE_TRANSCRIBE_FAILED, error_code="ASR_TIMEOUT")
    guard.transition(case_a.case_id, STATE_PENDING_TRANSCRIBE)
    assert store.get_case(case_a.case_id).state == STATE_PENDING_TRANSCRIBE

    case_b = store.create_case("D-B", "sha-b")
    guard.transition(case_b.case_id, STATE_TRANSCRIBING)
    guard.transition(case_b.case_id, STATE_PENDING_REVIEW)
    guard.transition(case_b.case_id, STATE_PENDING_SUPPLEMENT)
    guard.transition(case_b.case_id, STATE_PENDING_REVIEW)
    assert store.get_case(case_b.case_id).state == STATE_PENDING_REVIEW
