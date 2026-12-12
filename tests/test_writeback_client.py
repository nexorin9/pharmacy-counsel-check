"""写回客户端契约测试：请求字段、bearer、幂等键、逐条回执、幂等双保险。

HTTP 替身只在 tests 数据层，生产路径用 requests.Session 真发。
"""

from __future__ import annotations

import sqlite3

import pytest
import requests

from _writeback_fakes import (
    FakeResponse,
    FakeSession,
    confirmed_case,
    response_all_failed,
    response_ok,
    response_partial,
    timeout_error,
)
from pharmcounsel.errors import ConfigMissing, WritebackGated, WritebackRetryable
from pharmcounsel.models import VERDICT_HIT, VERDICT_UNKNOWN, WritebackReceipt
from pharmcounsel.state import StateStore, idempotency_key
from pharmcounsel.writeback.client import (
    WritebackAuthFailed,
    WritebackBadResponse,
    WritebackClient,
    WritebackItem,
    WritebackRequest,
)

DISPENSE_NO = "FY-20261120-001"
AUDIO_SHA = "a1f0ce27d286c917f46c163f11b967cb2dfc7d0816783d1a9df4f0a7c9ed0233"


def make_request(case_id: str, items=None):
    return WritebackRequest(
        case_id=case_id,
        dispense_no=DISPENSE_NO,
        audio_sha256=AUDIO_SHA,
        items=items
        or (
            WritebackItem(
                element_id="dose",
                verdict=VERDICT_HIT,
                evidence_start_s=12.5,
                basis_ref="处方管理办法|第三十三条",
                confirmed_by="药师甲",
                param_version="P-2026-01",
                catalog_version="C-2026-01",
                element_name="剂量",
            ),
            WritebackItem(
                element_id="frequency",
                verdict=VERDICT_HIT,
                evidence_start_s=28.5,
                basis_ref="处方管理办法|第四十一条",
                confirmed_by="药师甲",
                param_version="P-2026-01",
                catalog_version="C-2026-01",
                element_name="用法与频次",
            ),
        ),
    )


def build_client(store, session):
    return WritebackClient(store, base_url="http://pharmacy.internal", token="tok-123", session=session)


def test_首次写回_请求头与逐条字段正确():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_ok()])
    client = build_client(store, session)
    request = make_request(case.case_id)

    receipt = client.writeback(request)

    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "http://pharmacy.internal/api/v1/counsel-records"
    assert call["headers"]["Authorization"] == "Bearer tok-123"
    assert call["headers"]["Idempotency-Key"] == idempotency_key(DISPENSE_NO, AUDIO_SHA)
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["json"]["dispense_no"] == DISPENSE_NO
    assert call["json"]["idempotency_key"] == call["headers"]["Idempotency-Key"]
    first = call["json"]["items"][0]
    assert first["element_id"] == "dose"
    assert first["verdict"] == VERDICT_HIT
    assert first["evidence_start_s"] == 12.5
    assert first["basis_ref"] == "处方管理办法|第三十三条"
    assert first["confirmed_by"] == "药师甲"
    assert first["param_version"] == "P-2026-01"
    assert first["catalog_version"] == "C-2026-01"
    assert isinstance(receipt, WritebackReceipt)
    assert receipt.receipt_no == "R-1"
    assert receipt.item_count == 2
    assert receipt.status == "ok"
    assert receipt.written_at.isoformat() == "2026-11-20T09:12:00"
    assert store.receipt_for(case.case_id).receipt_no == "R-1"
    assert store.count_writeback_requests() == 1


def test_重复投递同键只发一次请求():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_ok()])
    client = build_client(store, session)
    request = make_request(case.case_id)

    first = client.writeback(request)
    second = client.writeback(request)

    assert len(session.calls) == 1, "写回前查回执命中，重复投递不得再发 HTTP"
    assert second.receipt_no == first.receipt_no
    assert store.count_writeback_requests() == 1


def test_幂等键与时间戳和重试次数无关():
    key = idempotency_key(DISPENSE_NO, AUDIO_SHA)
    assert key == idempotency_key(DISPENSE_NO, AUDIO_SHA)
    assert len(key) == 64
    assert key != idempotency_key(DISPENSE_NO, "b" * 64)
    assert key != idempotency_key("FY-20261120-002", AUDIO_SHA)
    request = make_request("case-x")
    assert request.idempotency_key == key
    assert request.body()["idempotency_key"] == key


def test_逐条部分回执解析成per_item():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_partial(ok_ids=("dose",), failed_ids=("frequency",))])
    client = build_client(store, session)

    receipt = client.writeback(make_request(case.case_id))

    assert receipt.status == "partial"
    assert receipt.per_item["dose"]["ok"] is True
    assert receipt.per_item["frequency"]["ok"] is False
    assert "校验失败" in receipt.per_item["frequency"]["message"]
    assert store.receipt_for(case.case_id).status == "partial"


def test_全条目失败回执标记为retry():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_all_failed()])
    client = build_client(store, session)

    receipt = client.writeback(make_request(case.case_id))

    assert receipt.status == "retry"
    assert all(not info["ok"] for info in receipt.per_item.values())


def test_5xx抛可重试错误且不落回执():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([FakeResponse(503, {})])
    client = build_client(store, session)

    with pytest.raises(WritebackRetryable) as excinfo:
        client.writeback(make_request(case.case_id))

    assert excinfo.value.context["http_status"] == 503
    assert store.receipt_for(case.case_id) is None
    assert store.count_writeback_requests() == 0


def test_读超时抛可重试错误():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([timeout_error()])
    client = build_client(store, session)

    with pytest.raises(WritebackRetryable):
        client.writeback(make_request(case.case_id))
    assert store.receipt_for(case.case_id) is None


def test_401鉴权失败不落回执():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([FakeResponse(401, {})])
    client = build_client(store, session)

    with pytest.raises(WritebackAuthFailed):
        client.writeback(make_request(case.case_id))
    assert store.receipt_for(case.case_id) is None


def test_缺凭据明确报环境变量名():
    store = StateStore(":memory:")
    client = WritebackClient(store, base_url="http://pharmacy.internal", token="", session=FakeSession([]))
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)

    with pytest.raises(ConfigMissing) as excinfo:
        client.writeback(make_request(case.case_id))
    assert "PHARMACY_TOKEN" in str(excinfo.value)


def test_坏响应缺回执号抛协议错():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([FakeResponse(200, {"items": []})])
    client = build_client(store, session)

    with pytest.raises(WritebackBadResponse):
        client.writeback(make_request(case.case_id))
    assert store.receipt_for(case.case_id) is None


def test_门控阻断时不发请求不落回执():
    store = StateStore(":memory:")
    case = confirmed_case(store, DISPENSE_NO, AUDIO_SHA)
    session = FakeSession([response_ok()])
    client = build_client(store, session)
    request = make_request(
        case.case_id,
        items=(
            WritebackItem(element_id="prepay_ratio", verdict=VERDICT_UNKNOWN, applicable=True),
        ),
    )

    with pytest.raises(WritebackGated) as excinfo:
        client.writeback(request)

    assert "prepay_ratio" in str(excinfo.value)
    assert len(session.calls) == 0
    assert store.receipt_for(case.case_id) is None
    assert store.count_writeback_requests() == 0


def test_数据库唯一索引拦截重复回执号():
    store = StateStore(":memory:")
    receipt = WritebackReceipt(receipt_no="DUP-1", case_id="c1", item_count=1)
    store.save_receipt(receipt)
    with pytest.raises(sqlite3.IntegrityError):
        store.save_receipt(receipt)
