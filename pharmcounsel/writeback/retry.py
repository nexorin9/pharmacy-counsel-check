"""写回失败恢复：指数退避重投、部分成功只重投未成功条目、人工复核队列。

失败绝不静默丢弃：
- **全部失败**（5xx / 超时，或全条目回执失败）→ 错误码 ``WRITEBACK_RETRYABLE``，
  退避重投上限 5 次；用尽后状态迁移到 ``writeback_retry``，连同全部请求与错误信息
  进人工复核队列并落审计。
- **部分成功** ``WRITEBACK_PARTIAL`` → 先落 ``writeback_retry``，只重投未成功条目；
  已成功条目不重复出现在重投请求体里，重投沿用同一幂等键；成功后回 ``written_back``。

两种失败的错误码与状态迁移路径不同，不混成一个状态。
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ..errors import WritebackPartial, WritebackRetryable
from ..models import (
    STATE_WRITEBACK_RETRY,
    STATE_WRITTEN_BACK,
    AuditEvent,
    WritebackReceipt,
)
from ..state import StateStore
from .client import WritebackClient, WritebackRequest

#: 重投上限（总尝试次数），与幂等键无关。
MAX_ATTEMPTS = 5
#: 默认指数退避秒数；测试注入零延迟与记录式 sleep。
DEFAULT_DELAYS: Tuple[float, ...] = (0.5, 1.0, 2.0, 4.0)


@dataclass
class Attempt:
    """一次写回尝试的完整痕迹（请求 + 错误 + 耗时）。"""

    attempt_no: int
    request_body: Dict[str, Any]
    ok: bool = False
    error_code: str = ""
    message: str = ""
    http_status: int = 0
    elapsed_ms: float = 0.0


@dataclass
class ManualReviewEntry:
    """人工复核队列条目：保留全部请求与错误信息。"""

    case_id: str
    attempts: List[Attempt] = field(default_factory=list)
    enqueued_at: datetime = field(default_factory=datetime.now)
    final_error_code: str = ""
    final_message: str = ""

    @property
    def request_bodies(self) -> List[Dict[str, Any]]:
        return [attempt.request_body for attempt in self.attempts]

    @property
    def error_messages(self) -> List[str]:
        return [attempt.message for attempt in self.attempts if attempt.message]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "final_error_code": self.final_error_code,
            "final_message": self.final_message,
            "enqueued_at": self.enqueued_at.isoformat(timespec="seconds"),
            "attempts": [
                {
                    "attempt_no": attempt.attempt_no,
                    "ok": attempt.ok,
                    "error_code": attempt.error_code,
                    "message": attempt.message,
                    "http_status": attempt.http_status,
                    "elapsed_ms": attempt.elapsed_ms,
                    "request_body": attempt.request_body,
                }
                for attempt in self.attempts
            ],
        }


@dataclass
class RetryOutcome:
    """一次写回恢复的结果（供 UI 与回放消费）。"""

    receipt: Optional[WritebackReceipt]
    state: str
    error_code: str
    attempts: List[Attempt] = field(default_factory=list)
    manual_entry: Optional[ManualReviewEntry] = None
    resend_body: Optional[Dict[str, Any]] = None


class _RetryExhausted(Exception):
    """内部信号：重投次数用尽。"""

    def __init__(self, attempts: List[Attempt], message: str) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.message = message


class WritebackRetryer:
    """包裹 :class:`WritebackClient`，提供退避重投与人工复核队列。"""

    def __init__(
        self,
        client: WritebackClient,
        store: StateStore,
        *,
        delays: Sequence[float] = DEFAULT_DELAYS,
        sleep: Optional[Callable[[float], None]] = None,
        manual_queue: Optional[List[ManualReviewEntry]] = None,
    ) -> None:
        self.client = client
        self.store = store
        self.delays = list(delays)
        self._sleep = sleep if sleep is not None else time.sleep
        self.manual_queue = manual_queue if manual_queue is not None else []

    def _send_with_retry(
        self,
        request: WritebackRequest,
        attempts: List[Attempt],
        actor: str,
        *,
        skip_cached: bool,
    ) -> Tuple[WritebackReceipt, List[Attempt]]:
        """反复发送直到成功 / 部分成功 / 次数用尽。"""
        for index in range(MAX_ATTEMPTS):
            body = request.body()
            started = time.perf_counter()
            try:
                receipt = self.client.writeback(
                    request,
                    allow_cached=not skip_cached and index == 0,
                    actor=actor,
                )
            except WritebackRetryable as exc:
                attempts.append(
                    Attempt(
                        attempt_no=index + 1,
                        request_body=body,
                        error_code=WritebackRetryable.code,
                        message=str(exc),
                        http_status=int(exc.context.get("http_status", 0) or 0),
                        elapsed_ms=round((time.perf_counter() - started) * 1000.0, 3),
                    )
                )
                if index < MAX_ATTEMPTS - 1:
                    self._sleep(self.delays[index])
                    continue
                raise _RetryExhausted(attempts, str(exc)) from exc

            attempts.append(
                Attempt(
                    attempt_no=index + 1,
                    request_body=body,
                    ok=receipt.status in ("ok", "partial"),
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 3),
                )
            )
            if receipt.status == "retry":
                # 服务端 200 但全条目失败：与 5xx / 超时同样按可重试失败处理。
                if index < MAX_ATTEMPTS - 1:
                    self._sleep(self.delays[index])
                    continue
                raise _RetryExhausted(attempts, "全部条目写回失败")
            return receipt, attempts
        raise _RetryExhausted(attempts, "重投次数用尽")

    def _enqueue_manual(
        self,
        case_id: str,
        attempts: List[Attempt],
        error_code: str,
        message: str,
        actor: str,
    ) -> ManualReviewEntry:
        """失败进人工复核队列，并把全部请求与错误信息落审计。"""
        entry = ManualReviewEntry(
            case_id=case_id,
            attempts=list(attempts),
            final_error_code=error_code,
            final_message=message,
        )
        self.manual_queue.append(entry)
        self.store.append_audit(
            AuditEvent(
                event_id=hashlib.sha256(
                    f"manual|{case_id}|{datetime.now().timestamp()}|{len(self.manual_queue)}"
                    .encode("utf-8")
                ).hexdigest()[:24],
                case_id=case_id,
                event_type="WRITEBACK_MANUAL_QUEUE",
                actor=actor,
                detail=json.dumps(entry.to_dict(), ensure_ascii=False, sort_keys=True),
                call_metadata={
                    "attempt_count": len(attempts),
                    "final_error_code": error_code,
                    "error_messages": entry.error_messages,
                },
            )
        )
        return entry

    def _transition_to_retry(self, case_id: str, error_code: str, detail: str, actor: str) -> None:
        case = self.store.get_case(case_id)
        if case is None:
            return
        if case.state == STATE_WRITEBACK_RETRY:
            # 已在重投态，只更新错误码，不自迁移。
            return
        self.store.transition(
            case_id, STATE_WRITEBACK_RETRY, actor=actor, error_code=error_code, detail=detail
        )

    def run(self, request: WritebackRequest, *, actor: str = "system") -> RetryOutcome:
        """完整恢复流程：退避重投 → 全失败入人工队列 / 部分成功补投。"""
        attempts: List[Attempt] = []
        try:
            receipt, attempts = self._send_with_retry(
                request, attempts, actor, skip_cached=False
            )
        except _RetryExhausted as exc:
            self._transition_to_retry(
                request.case_id,
                WritebackRetryable.code,
                f"写回重投 {MAX_ATTEMPTS} 次仍失败：{exc.message}",
                actor,
            )
            entry = self._enqueue_manual(
                request.case_id, exc.attempts, WritebackRetryable.code, exc.message, actor
            )
            return RetryOutcome(
                receipt=None,
                state=STATE_WRITEBACK_RETRY,
                error_code=WritebackRetryable.code,
                attempts=exc.attempts,
                manual_entry=entry,
            )

        if receipt.status == "partial":
            return self._recover_partial(receipt, request, attempts, actor)

        # 全条目成功：从已确认 / 重投态迁移到已写回。
        case = self.store.get_case(request.case_id)
        if case is not None and case.state != STATE_WRITTEN_BACK:
            self.store.transition(
                request.case_id,
                STATE_WRITTEN_BACK,
                actor=actor,
                detail=f"写回成功，回执 {receipt.receipt_no}",
            )
        return RetryOutcome(
            receipt=receipt,
            state=STATE_WRITTEN_BACK,
            error_code="",
            attempts=attempts,
        )

    def _recover_partial(
        self,
        receipt: WritebackReceipt,
        request: WritebackRequest,
        attempts: List[Attempt],
        actor: str,
    ) -> RetryOutcome:
        """部分成功：只重投未成功条目，已成功条目不重复写。"""
        self._transition_to_retry(
            request.case_id,
            WritebackPartial.code,
            f"部分成功，待补投：{receipt.receipt_no}",
            actor,
        )
        failed_ids = {
            element_id
            for element_id, info in receipt.per_item.items()
            if not info.get("ok", False)
        }
        succeeded_ids = set(receipt.per_item) - failed_ids
        reduced_items = tuple(
            item for item in request.items if item.element_id in failed_ids
        )
        # 硬断言：已成功条目不得出现在重投请求体里。
        resent_ids = {item.element_id for item in reduced_items}
        assert not (resent_ids & succeeded_ids), "已成功条目被重复写入重投请求"
        reduced_request = replace(request, items=reduced_items)

        resend_attempts: List[Attempt] = []
        try:
            resend_receipt, resend_attempts = self._send_with_retry(
                reduced_request, resend_attempts, actor, skip_cached=True
            )
            if resend_receipt.status == "retry":
                raise _RetryExhausted(resend_attempts, "补投条目全部失败")
        except _RetryExhausted as exc:
            entry = self._enqueue_manual(
                request.case_id,
                attempts + exc.attempts,
                WritebackPartial.code,
                exc.message,
                actor,
            )
            return RetryOutcome(
                receipt=receipt,
                state=STATE_WRITEBACK_RETRY,
                error_code=WritebackPartial.code,
                attempts=attempts + exc.attempts,
                manual_entry=entry,
                resend_body=reduced_request.body(),
            )

        merged_per_item: Dict[str, Mapping[str, Any]] = dict(receipt.per_item)
        merged_per_item.update(resend_receipt.per_item)
        all_ok = all(bool(info.get("ok", False)) for info in merged_per_item.values())
        merged = WritebackReceipt(
            receipt_no=f"{receipt.receipt_no}+{resend_receipt.receipt_no}",
            case_id=request.case_id,
            item_count=len(merged_per_item),
            written_at=max(receipt.written_at, resend_receipt.written_at),
            per_item=dict(merged_per_item),
            status="ok" if all_ok else "partial",
        )
        self.store.save_receipt(merged)
        if all_ok:
            self.store.transition(
                request.case_id,
                STATE_WRITTEN_BACK,
                actor=actor,
                detail=f"部分成功补投完成，回执 {merged.receipt_no}",
            )
        return RetryOutcome(
            receipt=merged,
            state=STATE_WRITTEN_BACK if all_ok else STATE_WRITEBACK_RETRY,
            error_code="" if all_ok else WritebackPartial.code,
            attempts=attempts + resend_attempts,
            resend_body=reduced_request.body(),
        )
