"""转写重试与零副作用单测：不可达、超时、重试后成功三条路径。"""

from __future__ import annotations

import pytest

from pharmcounsel.asr.client import AsrOutcome
from pharmcounsel.asr.retry import (
    DEFAULT_BASE_DELAY,
    ERROR_SEMANTICS,
    RETRYABLE_ERROR_CODES,
    ManualQueue,
    apply_failure,
    apply_no_speaker,
    apply_success,
    assert_zero_side_effects,
    mark_transcribing,
    transcribe_with_retry,
)
from pharmcounsel.config import Settings
from pharmcounsel.errors import (
    AsrAuthFailed,
    AsrNoSpeaker,
    AsrTimeout,
    AsrUnreachable,
)
from pharmcounsel.ingest.turns_json import parse_turns
from pharmcounsel.models import VERDICT_UNKNOWN
from pharmcounsel.state import StateStore


def make_outcome():
    payload = {
        "duration": 10.0,
        "segments": [{"start": 1.0, "end": 2.0, "text": "交代", "speaker": "SPK0"}],
    }
    return AsrOutcome(raw=payload, turns=parse_turns(payload), metadata={"http_status": 200})


class FakeClient:
    """按脚本抛错或返回成功；settings 提供端点供审计取用。"""

    def __init__(self, script, outcome=None):
        self.script = list(script)
        self.outcome = outcome if outcome is not None else make_outcome()
        self.settings = Settings(asr_base_url="http://asr.test", asr_api_key="k")
        self.calls = 0

    def transcribe(self, audio_path):
        index = self.calls
        self.calls += 1
        item = self.script[index] if index < len(self.script) else None
        if isinstance(item, BaseException):
            raise item
        return self.outcome if item is None else item


def unreachable(status=503):
    return AsrUnreachable("服务不可达", endpoint="http://asr.test/v1/audio/transcriptions", http_status=status)


def timeout():
    return AsrTimeout("读超时", endpoint="http://asr.test/v1/audio/transcriptions", http_status=None)


def recording_delays():
    delays = []
    return delays, lambda seconds: delays.append(seconds)


def test_unreachable_exhausts_two_retries_with_audit():
    client = FakeClient([unreachable(), unreachable(), unreachable()])
    delays, sleeper = recording_delays()
    result = transcribe_with_retry(client, "a.wav", sleep=sleeper)
    assert result.ok is False
    assert result.error is not None
    assert type(result.error) is AsrUnreachable
    assert result.audit.retries == 2
    assert len(result.audit.attempts) == 3
    assert result.audit.final_error_code == "ASR_UNREACHABLE"
    assert result.audit.http_status == 503
    assert result.audit.endpoint == "http://asr.test/v1/audio/transcriptions"
    assert result.audit.elapsed_ms >= 0
    assert delays == [DEFAULT_BASE_DELAY, DEFAULT_BASE_DELAY * 2]


def test_timeout_exhausts_two_retries():
    client = FakeClient([timeout(), timeout(), timeout()])
    result = transcribe_with_retry(client, "a.wav", sleep=lambda _: None)
    assert result.ok is False
    assert type(result.error) is AsrTimeout
    assert result.audit.retries == 2
    assert result.audit.final_error_code == "ASR_TIMEOUT"
    assert result.audit.http_status is None


def test_retry_then_success():
    client = FakeClient([timeout(), unreachable(), None])
    result = transcribe_with_retry(client, "a.wav", sleep=lambda _: None)
    assert result.ok is True
    assert result.outcome is not None
    assert result.error is None
    assert result.audit.retries == 2
    assert len(result.audit.attempts) == 3
    assert result.audit.final_error_code == ""


def test_auth_failure_is_not_retried():
    client = FakeClient([AsrAuthFailed("401")])
    result = transcribe_with_retry(client, "a.wav", sleep=lambda _: None)
    assert result.ok is False
    assert result.audit.retries == 0
    assert len(result.audit.attempts) == 1
    assert result.audit.final_error_code == "ASR_AUTH_FAILED"


def test_apply_failure_zero_side_effects_and_audit():
    store = StateStore(":memory:")
    case = store.create_case("RX001", "sha-1")
    mark_transcribing(store, case.case_id)
    client = FakeClient([unreachable(), unreachable(), unreachable()])
    result = transcribe_with_retry(client, "a.wav", sleep=lambda _: None)
    queue = ManualQueue()
    updated = apply_failure(store, case.case_id, result, queue=queue)

    assert updated.state == "pending_transcribe"
    assert_zero_side_effects(store, case.case_id)
    assert len(queue.items()) == 1
    assert queue.items()[0].error_code == "ASR_UNREACHABLE"

    audits = store.audit_for(case.case_id)
    call_audits = [a for a in audits if a.event_type == "ASR_TRANSCRIBE_FAILED"]
    assert len(call_audits) == 1
    meta = call_audits[0].call_metadata
    assert set(meta) >= {"endpoint", "http_status", "elapsed_ms", "retries", "final_error_code"}
    assert meta["retries"] == 2
    assert meta["final_error_code"] == "ASR_UNREACHABLE"
    store.close()


def test_apply_success_no_manual_queue():
    store = StateStore(":memory:")
    case = store.create_case("RX002", "sha-2")
    mark_transcribing(store, case.case_id)
    client = FakeClient([None])
    result = transcribe_with_retry(client, "a.wav", sleep=lambda _: None)
    assert result.ok is True
    queue = ManualQueue()
    updated = apply_success(store, case.case_id)
    assert updated.state == "pending_review"
    assert queue.items() == []
    store.close()


def test_apply_no_speaker_all_unknown_blocks_writeback():
    store = StateStore(":memory:")
    case = store.create_case("RX003", "sha-3")
    mark_transcribing(store, case.case_id)
    queue = ManualQueue()
    updated = apply_no_speaker(store, case.case_id, queue=queue)

    verdicts = store.verdicts_for(case.case_id)
    assert len(verdicts) == 7
    assert {v["verdict"] for v in verdicts} == {VERDICT_UNKNOWN}
    assert all(v["writeback_ready"] is False for v in verdicts)
    assert updated.state == "indeterminate"
    assert store.count_writeback_requests() == 0
    assert store.receipt_for(case.case_id) is None
    assert queue.items()[0].error_code == AsrNoSpeaker.code
    store.close()


def test_assert_zero_side_effects_detects_verdict_violation():
    store = StateStore(":memory:")
    case = store.create_case("RX004", "sha-4")
    store.save_verdicts(case.case_id, [{"element_id": "e1", "verdict": "hit"}])
    with pytest.raises(AssertionError, match="不得生成要素"):
        assert_zero_side_effects(store, case.case_id)
    store.close()


def test_error_semantics_table_complete():
    expected = {"ASR_UNREACHABLE", "ASR_TIMEOUT", "ASR_BAD_RESPONSE", "ASR_AUTH_FAILED",
                "ASR_NO_SPEAKER", "ASR_AUDIO_INVALID"}
    assert set(ERROR_SEMANTICS) == expected
    assert RETRYABLE_ERROR_CODES == {"ASR_UNREACHABLE", "ASR_TIMEOUT"}
    for code, semantics in ERROR_SEMANTICS.items():
        assert "retryable" in semantics
        assert "target_state" in semantics
        assert "verdicts" in semantics
        assert semantics["writeback"] is False
