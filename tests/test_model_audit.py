"""调用审计：六字段齐全、人工改判链可追溯、失败重试计数进审计。"""

from __future__ import annotations

import requests
import pytest

from pharmcounsel.config import Settings
from pharmcounsel.errors import ModelTimeout
from pharmcounsel.model import (
    AuditStore,
    CallAudit,
    ModelGateway,
    apply_human_override,
    hash_request,
    record_fallback_call,
)
from pharmcounsel.model.schemas import SOURCE_RULE
from pharmcounsel.models import Turn

from _model_fakes import FakeSession, chat_response

SIX_FIELDS = {
    "call_id",
    "model_name",
    "input_hash",
    "elapsed_ms",
    "http_status",
    "human_overridden",
}


def _turn() -> Turn:
    return Turn(turn_id="t1", spk="SPK0", start_ms=0, end_ms=1000, text="每次两片")


def _gateway(session: FakeSession, **kwargs) -> ModelGateway:
    settings = Settings(
        model_base_url="https://model.test",
        model_api_key="secret-key",
        model_name="audit-model",
        model_timeout=2.0,
    )
    defaults = dict(sleep=lambda _: None, max_retries=0)
    defaults.update(kwargs)
    return ModelGateway(settings, session=session, **defaults)


# ---------------------------------------------------------------------------
# 六字段齐全
# ---------------------------------------------------------------------------


def test_成功调用审计六字段齐全():
    response = {"assignments": [{"spk": "SPK0", "role": "pharmacist", "confidence": 0.8}]}
    gateway = _gateway(FakeSession([chat_response(response)]))
    gateway.classify_roles([_turn()])

    audit = gateway.audit_store.list_all()[0]
    six = audit.six_fields()
    assert set(six) == SIX_FIELDS
    assert six["call_id"]
    assert six["model_name"] == "audit-model"
    assert len(six["input_hash"]) == 64
    assert all(ch in "0123456789abcdef" for ch in six["input_hash"])
    assert isinstance(six["elapsed_ms"], int) and six["elapsed_ms"] >= 0
    assert six["http_status"] == 200
    assert six["human_overridden"] is False
    assert audit.operation == "classify_roles"
    assert audit.retry_count == 0


def test_输入哈希对键顺序稳定_对不同输入变化():
    first = {"b": 2, "a": 1}
    same = {"a": 1, "b": 2}
    other = {"a": 1, "b": 3}
    assert hash_request(first) == hash_request(same)
    assert hash_request(first) != hash_request(other)


def test_兜底调用也落齐六字段并标明来源():
    store = AuditStore()
    audit = record_fallback_call(
        store, "extract_elements", {"element_ids": ["frequency"]}, "MODEL_UNPARSABLE"
    )
    assert set(audit.six_fields()) == SIX_FIELDS
    assert audit.source == SOURCE_RULE
    assert audit.fallback_reason == "MODEL_FAILED"
    assert audit.error_code == "MODEL_UNPARSABLE"
    assert audit.model_name == "deterministic-fallback"
    assert store.get(audit.call_id).call_id == audit.call_id


# ---------------------------------------------------------------------------
# 人工改判链可追溯
# ---------------------------------------------------------------------------


def test_人工改判按call_id回写且原始事实不变():
    response = {"assignments": [{"spk": "SPK0", "role": "pharmacist", "confidence": 0.8}]}
    gateway = _gateway(FakeSession([chat_response(response)]))
    gateway.classify_roles([_turn()])
    original_audit = gateway.audit_store.list_all()[0]

    original_value = {"role": "pharmacist"}
    revised_value = {"role": "patient"}
    updated = apply_human_override(
        original_audit.call_id,
        "药师乙",
        store=gateway.audit_store,
        original=original_value,
        revised=revised_value,
        note="回听原话后改判",
    )
    assert updated.human_overridden is True
    assert updated.override is not None
    assert updated.override.reviewer == "药师乙"
    assert updated.override.original == original_value
    assert updated.override.revised == revised_value
    assert updated.override.note == "回听原话后改判"

    # 按 call_id 可找回同一条链
    fetched = gateway.audit_store.get(original_audit.call_id)
    assert fetched.human_overridden is True
    assert fetched.override is not None and fetched.override.reviewer == "药师乙"
    assert fetched.override.revised == {"role": "patient"}

    # 模型调用原始事实不被改判覆盖
    assert fetched.model_name == original_audit.model_name
    assert fetched.input_hash == original_audit.input_hash
    assert fetched.elapsed_ms == original_audit.elapsed_ms
    assert fetched.http_status == original_audit.http_status
    assert fetched.error_code == original_audit.error_code


def test_未知call_id回写报错且不造幽灵记录():
    store = AuditStore()
    with pytest.raises(KeyError):
        store.apply_human_override("no-such-call", "药师甲")
    with pytest.raises(KeyError):
        apply_human_override("no-such-call", "药师甲")
    with pytest.raises(KeyError):
        store.get("no-such-call")
    assert store.list_all() == []


def test_空改判人被拒():
    store = AuditStore()
    audit = CallAudit(call_id="c1", model_name="m", input_hash="h")
    store.record(audit)
    with pytest.raises(ValueError):
        store.apply_human_override("c1", "   ")


def test_重复call_id登记被拒不覆盖既有审计():
    store = AuditStore()
    audit = CallAudit(call_id="c1", model_name="m", input_hash="h")
    store.record(audit)
    with pytest.raises(ValueError):
        store.record(audit)
    assert len(store.list_all()) == 1


# ---------------------------------------------------------------------------
# 重试计数进审计
# ---------------------------------------------------------------------------


def test_失败调用的重试计数进审计():
    session = FakeSession([requests.exceptions.Timeout("timeout") for _ in range(3)])
    gateway = _gateway(
        session, max_retries=2, backoff_base=0.5, sleep=lambda _: None
    )
    with pytest.raises(ModelTimeout):
        gateway.classify_roles([_turn()])

    audit = gateway.audit_store.list_all()[0]
    assert set(audit.six_fields()) == SIX_FIELDS
    assert audit.attempts == 3
    assert audit.retry_count == 2
    assert audit.error_code == "MODEL_TIMEOUT"
    assert audit.http_status is None
    assert audit.human_overridden is False


def test_重试成功后审计记录最终成功状态():
    response = {"assignments": [{"spk": "SPK0", "role": "patient", "confidence": 0.7}]}
    session = FakeSession(
        [requests.exceptions.Timeout("timeout"), requests.exceptions.ConnectionError("down"), chat_response(response)]
    )
    gateway = _gateway(session, max_retries=2, sleep=lambda _: None)
    result = gateway.classify_roles([_turn()])

    assert result.assignments[0].role == "patient"
    audit = gateway.audit_store.list_all()[0]
    assert audit.attempts == 3
    assert audit.retry_count == 2
    assert audit.http_status == 200
    assert audit.error_code == ""
