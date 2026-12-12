"""转写重试、退避、人工队列与零副作用审计。

硬边界：``ASR_UNREACHABLE`` / ``ASR_TIMEOUT`` 时本笔退回待转写，指数退避
重试 2 次，仍失败进人工队列；全程**不生成任何要素、不发任何写回**。
审计元数据固定记录端点、HTTP 状态、耗时、重试次数与最终错误码。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol

from ..errors import (
    AsrAudioInvalid,
    AsrAuthFailed,
    AsrBadResponse,
    AsrNoSpeaker,
    AsrTimeout,
    AsrUnreachable,
    PharmCounselError,
)
from ..models import (
    STATE_INDETERMINATE,
    STATE_PENDING_REVIEW,
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBE_FAILED,
    STATE_TRANSCRIBING,
    AuditEvent,
    CaseRecord,
    DispenseRecord,
)
from ..state import StateStore
from .client import AsrOutcome
from .probe import build_no_speaker_verdicts

#: 指数退避上限与基数（秒）
DEFAULT_MAX_RETRIES = 2
DEFAULT_BASE_DELAY = 0.05

#: 只有这两个码重试，其余错误码不重试（改配置/补数据才有意义）
RETRYABLE_ERROR_CODES = frozenset({AsrUnreachable.code, AsrTimeout.code})

#: 错误语义映射表：服务端返回什么 → 本产品怎么降级。
#: verdicts: False=不生成任何要素；"unknown_only"=全要素未判定。
ERROR_SEMANTICS: Dict[str, Dict[str, Any]] = {
    AsrUnreachable.code: {
        "retryable": True,
        "target_state": STATE_PENDING_TRANSCRIBE,
        "verdicts": False,
        "writeback": False,
        "manual_queue": True,
        "hint": "ASR 服务不可达，请检查端点与内网连通",
    },
    AsrTimeout.code: {
        "retryable": True,
        "target_state": STATE_PENDING_TRANSCRIBE,
        "verdicts": False,
        "writeback": False,
        "manual_queue": True,
        "hint": "ASR 读超时，已退避重试，仍失败转人工",
    },
    AsrBadResponse.code: {
        "retryable": False,
        "target_state": STATE_PENDING_TRANSCRIBE,
        "verdicts": False,
        "writeback": False,
        "manual_queue": True,
        "hint": "ASR 响应字段不符协议，请核对字段规范文档",
    },
    AsrAuthFailed.code: {
        "retryable": False,
        "target_state": STATE_PENDING_TRANSCRIBE,
        "verdicts": False,
        "writeback": False,
        "manual_queue": True,
        "hint": "ASR 鉴权失败，请检查 $ASR_API_KEY",
    },
    AsrNoSpeaker.code: {
        "retryable": False,
        "target_state": STATE_INDETERMINATE,
        "verdicts": "unknown_only",
        "writeback": False,
        "manual_queue": True,
        "hint": "请信息科确认院内 ASR 是否启用说话人分离",
    },
    AsrAudioInvalid.code: {
        "retryable": False,
        "target_state": STATE_TRANSCRIBE_FAILED,
        "verdicts": False,
        "writeback": False,
        "manual_queue": True,
        "hint": "音频损坏或格式不符，请重新投递录音",
    },
}


class _ClientLike(Protocol):
    def transcribe(self, audio_path: str | Path) -> AsrOutcome: ...


@dataclass
class RetryAudit:
    """一次转写（含重试）的审计元数据。"""

    endpoint: str
    http_status: Optional[int] = None
    elapsed_ms: int = 0
    retries: int = 0
    final_error_code: str = ""
    max_retries: int = DEFAULT_MAX_RETRIES
    attempts: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "http_status": self.http_status,
            "elapsed_ms": self.elapsed_ms,
            "retries": self.retries,
            "final_error_code": self.final_error_code,
            "max_retries": self.max_retries,
            "attempts": list(self.attempts),
        }


@dataclass
class RetryResult:
    """重试流程的最终结果（不抛异常，便于逐项断言副作用）。"""

    ok: bool
    outcome: Optional[AsrOutcome]
    error: Optional[PharmCounselError]
    audit: RetryAudit


def _endpoint_of(client: _ClientLike) -> str:
    settings = getattr(client, "settings", None)
    if settings is not None and getattr(settings, "asr_base_url", ""):
        return settings.asr_endpoint
    return ""


def _attempt_meta(
    attempt: int,
    *,
    error: Optional[PharmCounselError],
    outcome: Optional[AsrOutcome],
    elapsed_ms: int,
) -> Dict[str, Any]:
    status: Optional[int] = None
    code = ""
    if outcome is not None:
        status = outcome.metadata.get("http_status")
    elif error is not None:
        status = error.context.get("http_status")
        code = type(error).code
    return {
        "attempt": attempt + 1,
        "http_status": status,
        "elapsed_ms": elapsed_ms,
        "error_code": code,
    }


def transcribe_with_retry(
    client: _ClientLike,
    audio_path: str | Path,
    *,
    max_retries: int = DEFAULT_MAX_RETRIES,
    base_delay: float = DEFAULT_BASE_DELAY,
    sleep: Callable[[float], None] = time.sleep,
) -> RetryResult:
    """指数退避重试（上限 ``max_retries`` 次，即最多发 ``n+1`` 次请求）。

    只对 ``ASR_UNREACHABLE`` / ``ASR_TIMEOUT`` 重试；其余错误码一次即止。
    """
    endpoint = _endpoint_of(client)
    attempts: List[Dict[str, Any]] = []
    total_started = time.monotonic()
    last_error: Optional[PharmCounselError] = None
    retries_done = 0

    for attempt in range(max_retries + 1):
        started = time.monotonic()
        try:
            outcome = client.transcribe(audio_path)
        except PharmCounselError as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            attempts.append(
                _attempt_meta(attempt, error=exc, outcome=None, elapsed_ms=elapsed)
            )
            last_error = exc
            if type(exc).code not in RETRYABLE_ERROR_CODES:
                break
            if attempt >= max_retries:
                break
            retries_done += 1
            sleep(base_delay * (2 ** attempt))
        else:
            elapsed = int((time.monotonic() - started) * 1000)
            attempts.append(
                _attempt_meta(attempt, error=None, outcome=outcome, elapsed_ms=elapsed)
            )
            audit = RetryAudit(
                endpoint=endpoint or outcome.metadata.get("endpoint", ""),
                http_status=outcome.metadata.get("http_status"),
                elapsed_ms=int((time.monotonic() - total_started) * 1000),
                retries=retries_done,
                final_error_code="",
                max_retries=max_retries,
                attempts=attempts,
            )
            return RetryResult(ok=True, outcome=outcome, error=None, audit=audit)

    code = type(last_error).code if last_error is not None else ""
    last_status = (
        last_error.context.get("http_status") if last_error is not None else None
    )
    audit = RetryAudit(
        endpoint=endpoint,
        http_status=last_status,
        elapsed_ms=int((time.monotonic() - total_started) * 1000),
        retries=retries_done,
        final_error_code=code,
        max_retries=max_retries,
        attempts=attempts,
    )
    return RetryResult(ok=False, outcome=None, error=last_error, audit=audit)


@dataclass
class QueueItem:
    """人工队列条目。"""

    case_id: str
    error_code: str
    detail: Dict[str, Any] = field(default_factory=dict)
    queued_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


class ManualQueue:
    """失败进人工队列（内存实现，落库路径由调用方持久化）。

    失败零副作用：入队不是要素写入，也不是写回请求。
    """

    def __init__(self) -> None:
        self._items: List[QueueItem] = []

    def put(self, case_id: str, error_code: str, detail: Dict[str, Any]) -> QueueItem:
        item = QueueItem(case_id=case_id, error_code=error_code, detail=detail)
        self._items.append(item)
        return item

    def items(self) -> List[QueueItem]:
        return list(self._items)

    def clear(self) -> None:
        self._items.clear()


def _append_call_audit(
    store: StateStore,
    case_id: str,
    *,
    event_type: str,
    audit: RetryAudit,
    detail: str,
    actor: str = "system",
) -> str:
    event = AuditEvent(
        event_id=uuid.uuid4().hex[:24],
        case_id=case_id,
        event_type=event_type,
        detail=detail,
        actor=actor,
        call_metadata=audit.to_dict(),
    )
    return store.append_audit(event)


def mark_transcribing(store: StateStore, case_id: str) -> CaseRecord:
    """开始转写：待转写 → 转写中。"""
    return store.transition(case_id, STATE_TRANSCRIBING, actor="asr_client")


def apply_success(store: StateStore, case_id: str, *, actor: str = "asr_client") -> CaseRecord:
    """转写成功且有 speaker：转写中 → 待核对。"""
    return store.transition(case_id, STATE_PENDING_REVIEW, actor=actor)


def apply_failure(
    store: StateStore,
    case_id: str,
    result: RetryResult,
    *,
    queue: Optional[ManualQueue] = None,
    actor: str = "asr_client",
) -> CaseRecord:
    """失败落库：退回待转写、落审计、进人工队列。

    零副作用：不生成要素、不发写回请求。
    """
    if result.ok or result.error is None:
        raise ValueError("apply_failure 只接受失败结果")
    code = type(result.error).code
    semantics = ERROR_SEMANTICS.get(code, {})
    current = store.get_case(case_id)
    if current is None:
        raise ValueError(f"找不到这笔：{case_id}")
    # 转写中或待转写都先落到「转写失败」，再退回待转写。
    if current.state == STATE_TRANSCRIBING:
        store.transition(case_id, STATE_TRANSCRIBE_FAILED, actor=actor, error_code=code)
    elif current.state == STATE_PENDING_TRANSCRIBE:
        store.transition(case_id, STATE_TRANSCRIBE_FAILED, actor=actor, error_code=code)
    case = store.transition(
        case_id,
        semantics.get("target_state", STATE_PENDING_TRANSCRIBE),
        actor=actor,
        error_code=code,
        detail=result.error.message,
    )
    _append_call_audit(
        store,
        case_id,
        event_type="ASR_TRANSCRIBE_FAILED",
        audit=result.audit,
        detail=f"{code}：{result.error.message}",
    )
    if queue is not None and semantics.get("manual_queue"):
        queue.put(case_id, code, result.audit.to_dict())
    return case


def apply_no_speaker(
    store: StateStore,
    case_id: str,
    record: Optional[DispenseRecord] = None,
    *,
    queue: Optional[ManualQueue] = None,
    actor: str = "asr_client",
) -> CaseRecord:
    """探测不到 speaker：全要素未判定、阻断写回。

    与不可达/超时不同，这里会写 unknown 要素草稿（不是 hit/miss），
    且 ``writeback_ready=False``；状态经待核对落到不可判定。
    """
    verdicts = build_no_speaker_verdicts(record)
    current = store.get_case(case_id)
    if current is None:
        raise ValueError(f"找不到这笔：{case_id}")
    if current.state == STATE_TRANSCRIBING:
        store.transition(case_id, STATE_PENDING_REVIEW, actor=actor, error_code=AsrNoSpeaker.code)
    case = store.transition(
        case_id,
        STATE_INDETERMINATE,
        actor=actor,
        error_code=AsrNoSpeaker.code,
        detail="ASR_NO_SPEAKER：全要素未判定，阻断写回",
    )
    store.save_verdicts(case_id, verdicts)
    audit = RetryAudit(
        endpoint="",
        final_error_code=AsrNoSpeaker.code,
        attempts=[{"attempt": 1, "error_code": AsrNoSpeaker.code}],
    )
    _append_call_audit(
        store,
        case_id,
        event_type="ASR_NO_SPEAKER",
        audit=audit,
        detail="探测不到 speaker，全笔未判定并阻断写回",
    )
    if queue is not None:
        queue.put(case_id, AsrNoSpeaker.code, audit.to_dict())
    return case


def assert_zero_side_effects(store: StateStore, case_id: str) -> None:
    """失败路径零副作用断言：无要素、无回执、无写回请求。"""
    verdicts = store.verdicts_for(case_id)
    if verdicts:
        raise AssertionError(f"失败路径不得生成要素，实际 {len(verdicts)} 条")
    if store.receipt_for(case_id) is not None:
        raise AssertionError("失败路径不得生成写回回执")
    if store.count_writeback_requests() != 0:
        raise AssertionError("失败路径不得发出写回请求")


__all__ = [
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_BASE_DELAY",
    "RETRYABLE_ERROR_CODES",
    "ERROR_SEMANTICS",
    "RetryAudit",
    "RetryResult",
    "QueueItem",
    "ManualQueue",
    "transcribe_with_retry",
    "mark_transcribing",
    "apply_success",
    "apply_failure",
    "apply_no_speaker",
    "assert_zero_side_effects",
]
