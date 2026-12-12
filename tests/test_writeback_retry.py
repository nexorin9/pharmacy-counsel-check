"""写回失败恢复测试：退避重投上限、人工队列、部分成功只重投未成功条目。"""

from __future__ import annotations

import pytest

from _writeback_fakes import (
    FakeResponse,
    FakeSession,
    confirmed_case,
    response_all_failed,
    response_ok,
    response_partial,
)
from pharmcounsel.errors import WritebackGated
from pharmcounsel.models import (
    STATE_CONFIRMED,
    STATE_WRITEBACK_RETRY,
    STATE_WRITTEN_BACK,
    VERDICT_HIT,
    VERDICT_UNKNOWN,
)
from pharmcounsel.state import StateStore, idempotency_key
from pharmcounsel.writeback.client import WritebackClient, WritebackItem, WritebackRequest
from pharmcounsel.writeback.retry import MAX_ATTEMPTS, WritebackRetryer

DISPENSE_NO = "FY-20261120-001"
AUDIO_SHA = "b" * 64


def make_request(case_id, items=None):
    return WritebackRequest(
        case_id=case_id,
        dispense_no=DISPENSE_NO,
        audio_sha256=AUDIO_SHA,
        items=items
        or (
            WritebackItem(element_id="e1", verdict=VERDICT_HIT, confirmed_by="药师甲"),
            WritebackItem(element_id="e2", verdict=VERDICT_HIT, confirmed_by="药师甲"),
        ),
    )


def build(store, session, sleeps=None):
    client = WritebackClient(store, base_url="http://pharmacy.internal", token="tok", session=session)
    sleeps = sleeps if sleeps is not None else []
    retryer = WritebackRetryer(
        client, store, delays=(0, 0, 0, 0), sleep=lambda seconds: sleeps.append(seconds)
    )
    return retryer, sleeps


def test_5xx重投成功后迁移到已写回():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([FakeResponse(503, {}), response_ok(element_ids=("e1", "e2"))])
    retryer, sleeps = build(store, session)

    outcome = retryer.run(make_request(case.case_id))

    assert outcome.state == STATE_WRITTEN_BACK
    assert outcome.error_code == ""
    assert len(outcome.attempts) == 2
    assert sleeps == [0], "第一次 5xx 后按指数退避 sleep 一次"
    assert store.get_case(case.case_id).state == STATE_WRITTEN_BACK
    assert outcome.receipt.receipt_no == "R-1"


def test_重投用尽进人工队列保留全部请求与错误():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([FakeResponse(503, {})])
    retryer, sleeps = build(store, session)

    outcome = retryer.run(make_request(case.case_id))

    assert MAX_ATTEMPTS == 5
    assert len(outcome.attempts) == MAX_ATTEMPTS
    assert len(sleeps) == MAX_ATTEMPTS - 1
    assert outcome.state == STATE_WRITEBACK_RETRY
    assert outcome.error_code == "WRITEBACK_RETRYABLE"
    assert store.get_case(case.case_id).error_code == "WRITEBACK_RETRYABLE"
    assert outcome.receipt is None
    assert len(retryer.manual_queue) == 1
    entry = retryer.manual_queue[0]
    assert len(entry.request_bodies) == 5
    assert len(entry.error_messages) == 5
    assert all("503" in message for message in entry.error_messages)
    assert entry.final_error_code == "WRITEBACK_RETRYABLE"
    audit = [event for event in store.audit_for(case.case_id) if event.event_type == "WRITEBACK_MANUAL_QUEUE"]
    assert len(audit) == 1
    assert "503" in audit[0].detail
    assert len(session.calls) == 5


def test_全条目失败按retryable处理():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_all_failed()])
    retryer, _ = build(store, session)

    outcome = retryer.run(make_request(case.case_id))

    assert outcome.error_code == "WRITEBACK_RETRYABLE"
    assert outcome.state == STATE_WRITEBACK_RETRY
    assert len(session.calls) == 5
    assert all(call["json"]["items"] for call in session.calls)


def test_部分成功只重投未成功条目():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession(
        [
            response_partial(ok_ids=("e1",), failed_ids=("e2",)),
            response_ok(receipt_no="R-2B", element_ids=("e2",)),
        ]
    )
    retryer, _ = build(store, session)
    request = make_request(case.case_id)

    outcome = retryer.run(request)

    assert outcome.state == STATE_WRITTEN_BACK
    assert outcome.error_code == ""
    assert outcome.resend_body is not None
    resent_ids = [item["element_id"] for item in outcome.resend_body["items"]]
    assert resent_ids == ["e2"], "已成功条目 e1 不得出现在重投请求体里"
    resent_calls = session.calls[1:]
    assert all(
        [item["element_id"] for item in call["json"]["items"]] == ["e2"] for call in resent_calls
    )
    e1_writes = sum(
        1
        for call in session.calls
        for item in call["json"]["items"]
        if item["element_id"] == "e1"
    )
    assert e1_writes == 1, "已成功条目只写一次"
    assert outcome.receipt.per_item["e1"]["ok"] is True
    assert outcome.receipt.per_item["e2"]["ok"] is True
    assert store.get_case(case.case_id).state == STATE_WRITTEN_BACK


def test_部分成功补投仍用同一幂等键():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession(
        [
            response_partial(ok_ids=("e1",), failed_ids=("e2",)),
            response_ok(receipt_no="R-2B", element_ids=("e2",)),
        ]
    )
    retryer, _ = build(store, session)

    retryer.run(make_request(case.case_id))

    expected = idempotency_key(DISPENSE_NO, AUDIO_SHA)
    assert [call["headers"]["Idempotency-Key"] for call in session.calls] == [expected] * len(session.calls)


def test_部分成功补投失败进人工队列():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession(
        [response_partial(ok_ids=("e1",), failed_ids=("e2",)), FakeResponse(500, {})]
    )
    retryer, _ = build(store, session)

    outcome = retryer.run(make_request(case.case_id))

    assert outcome.state == STATE_WRITEBACK_RETRY
    assert outcome.error_code == "WRITEBACK_PARTIAL"
    assert store.get_case(case.case_id).state == STATE_WRITEBACK_RETRY
    entry = retryer.manual_queue[0]
    assert entry.final_error_code == "WRITEBACK_PARTIAL"
    assert len(entry.request_bodies) == 6  # 首次 1 次 + 补投 5 次
    assert all(
        [item["element_id"] for item in body["items"]] == ["e2"]
        for body in entry.request_bodies[1:]
    )


def test_全部失败与部分失败状态迁移和错误码不同():
    store = StateStore(":memory:")
    case_all = confirmed_case(store, "D-ALL", "c" * 64)
    case_partial = confirmed_case(store, "D-PART", "d" * 64)

    session_all = FakeSession([FakeResponse(503, {})])
    retryer_all, _ = build(store, session_all)
    outcome_all = retryer_all.run(make_request(case_all.case_id))

    session_partial = FakeSession(
        [
            response_partial(ok_ids=("e1",), failed_ids=("e2",)),
            response_ok(receipt_no="R-PART-OK", element_ids=("e2",)),
        ]
    )
    retryer_partial, _ = build(store, session_partial)
    outcome_partial = retryer_partial.run(make_request(case_partial.case_id))

    assert outcome_all.error_code == "WRITEBACK_RETRYABLE"
    assert outcome_partial.error_code == ""
    assert store.get_case(case_all.case_id).state == STATE_WRITEBACK_RETRY
    assert store.get_case(case_partial.case_id).state == STATE_WRITTEN_BACK
    all_detail = "".join(event.detail for event in store.audit_for(case_all.case_id))
    partial_detail = "".join(event.detail for event in store.audit_for(case_partial.case_id))
    assert "写回重投 5 次仍失败" in all_detail
    assert "部分成功，待补投" in partial_detail
    assert "部分成功补投完成" in partial_detail


def test_门控拒绝时零副作用():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_ok()])
    retryer, _ = build(store, session)
    request = make_request(
        case.case_id,
        items=(WritebackItem(element_id="prepay_ratio", verdict=VERDICT_UNKNOWN, applicable=True),),
    )

    with pytest.raises(WritebackGated):
        retryer.run(request)

    assert len(session.calls) == 0
    assert store.receipt_for(case.case_id) is None
    assert store.get_case(case.case_id).state == STATE_CONFIRMED
    assert store.count_writeback_requests() == 0
