"""状态机守卫与端到端流程回放。

守卫是对 :meth:`StateStore.transition` 的薄封装：迁移前按
``ALLOWED_TRANSITIONS`` 预检，非法迁移抛 :class:`IllegalTransition` 并给出
可读原因（当前态、允许去哪、想去哪），绝不静默改状态。

回放把真实形态的录音元数据 + 发药明细 + 目录 + 参数按队列跑完整条链，
逐步落状态与耗时，产可核对记录。记录只含状态、耗时、错误码与回执号，
不含音频本体、音频路径与患者可识别明细。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .config import Settings
from .errors import IllegalTransition, WritebackGated, WritebackRetryable
from .ingest import load_sample_bundle
from .models import (
    ALLOWED_TRANSITIONS,
    CASE_STATES,
    STATE_CONFIRMED,
    STATE_PENDING_REVIEW,
    STATE_TRANSCRIBING,
    STATE_WRITTEN_BACK,
    CaseRecord,
    ElementVerdict,
)
from .pipeline import DEFAULT_EXPECTATIONS, project_root, run_check
from .state import StateStore
from .writeback.client import WritebackClient, WritebackRequest, build_items
from .writeback.gating import (
    append_audit_chain,
    assert_no_pii_fields,
    check_writeback_gate,
)


class StateMachine:
    """状态迁移单点守卫（复用 StateStore.transition 与 ALLOWED_TRANSITIONS）。"""

    def __init__(self, store: StateStore) -> None:
        self.store = store

    def legal_next(self, case_id: str) -> Tuple[str, ...]:
        case = self.store.get_case(case_id)
        if case is None:
            raise IllegalTransition(f"找不到这笔：{case_id}", case_id=case_id)
        return tuple(sorted(ALLOWED_TRANSITIONS.get(case.state, set())))

    def transition(
        self,
        case_id: str,
        to_state: str,
        actor: str = "system",
        error_code: str = "",
        detail: str = "",
    ) -> CaseRecord:
        """预检合法性后迁移；非法迁移给出可读原因，不改状态。"""
        case = self.store.get_case(case_id)
        if case is None:
            raise IllegalTransition(f"找不到这笔：{case_id}", case_id=case_id)
        if to_state not in CASE_STATES:
            raise IllegalTransition(
                f"未知状态 {to_state}；合法状态：{'、'.join(CASE_STATES)}",
                case_id=case_id,
                to_state=to_state,
            )
        allowed = ALLOWED_TRANSITIONS.get(case.state, set())
        if to_state not in allowed:
            next_text = "、".join(sorted(allowed)) if allowed else "无"
            raise IllegalTransition(
                f"非法迁移：当前「{case.state}」只允许迁往 [{next_text}]，"
                f"不能迁往「{to_state}」",
                case_id=case_id,
                from_state=case.state,
                to_state=to_state,
                allowed=",".join(sorted(allowed)),
            )
        return self.store.transition(
            case_id, to_state, actor=actor, error_code=error_code, detail=detail
        )


@dataclass
class ReplayStep:
    """回放中的一步：动作名、落库后的状态、耗时（毫秒）、错误码。"""

    step: str
    state: str
    elapsed_ms: int
    error_code: str = ""
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step": self.step,
            "state": self.state,
            "elapsed_ms": self.elapsed_ms,
            "error_code": self.error_code,
            "detail": self.detail,
        }


@dataclass
class ReplayRecord:
    """一笔的可核对回放记录。"""

    case_id: str
    dispense_no: str
    audio_sha256: str
    steps: List[ReplayStep] = field(default_factory=list)
    final_state: str = ""
    total_elapsed_ms: int = 0
    receipt_no: str = ""
    item_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "dispense_no": self.dispense_no,
            "audio_sha256": self.audio_sha256,
            "steps": [step.to_dict() for step in self.steps],
            "final_state": self.final_state,
            "total_elapsed_ms": self.total_elapsed_ms,
            "receipt_no": self.receipt_no,
            "item_count": self.item_count,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


def assert_replay_clean(record: ReplayRecord, audio_path: str = "") -> None:
    """回放记录脱敏断言：无音频本体、无音频路径、无患者可识别字段。"""
    payload = record.to_dict()
    text = json.dumps(payload, ensure_ascii=False)
    for forbidden in ("audio_body", "audio_path", "waveform", "pcm", "base64"):
        assert forbidden not in text, f"回放记录含音频本体痕迹：{forbidden}"
    assert_no_pii_fields([payload, *(step.to_dict() for step in record.steps)])
    if audio_path:
        assert audio_path not in text, "回放记录含音频文件路径"


def replay_case(
    store: StateStore,
    case: CaseRecord,
    verdicts: Sequence[ElementVerdict],
    client: WritebackClient,
    *,
    actor: str = "system",
    confirmed_by: str = "药师甲",
    param_version: str = "",
    catalog_version: str = "",
    model_metadata: Optional[Dict[str, Any]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> ReplayRecord:
    """把一笔从待转写跑到写回回执，逐步落状态与耗时。"""
    now = clock if clock is not None else time.perf_counter
    guard = StateMachine(store)
    record = ReplayRecord(
        case_id=case.case_id,
        dispense_no=case.dispense_no,
        audio_sha256=case.audio_sha256,
    )

    def step(name: str, error_code: str = "", detail: str = "") -> None:
        current = store.get_case(case.case_id)
        state = current.state if current is not None else ""
        record.steps.append(
            ReplayStep(
                step=name,
                state=state,
                elapsed_ms=int((now() - started) * 1000.0),
                error_code=error_code,
                detail=detail,
            )
        )

    started = now()
    guard.transition(case.case_id, STATE_TRANSCRIBING, actor=actor, detail="投递目录录音进入转写队列")
    step("转写开始")

    store.save_verdicts(
        case.case_id,
        [verdict.model_dump(mode="json") for verdict in verdicts],
    )
    step("落草稿要素", detail=f"{len(verdicts)} 条要素判定（未确认前不是已生效事实）")

    guard.transition(case.case_id, STATE_PENDING_REVIEW, actor=actor, detail="转写完成，待药师逐条核对")
    step("待核对")

    try:
        check_writeback_gate(verdicts)
    except WritebackGated as exc:
        step("写回门控", error_code=WritebackGated.code, detail=str(exc))
        record.final_state = record.steps[-1].state
        record.total_elapsed_ms = record.steps[-1].elapsed_ms
        return record
    step("门控通过")

    guard.transition(
        case.case_id, STATE_CONFIRMED, actor=confirmed_by, detail="药师逐条确认完成"
    )
    step("已确认")

    append_audit_chain(
        store,
        case.case_id,
        verdicts,
        actor=confirmed_by,
        param_version=param_version,
        catalog_version=catalog_version,
        model_metadata=model_metadata,
    )
    step("审计链落库", detail="只增不改，含依据/秒数/确认人/版本快照")

    request = WritebackRequest(
        case_id=case.case_id,
        dispense_no=case.dispense_no,
        audio_sha256=case.audio_sha256,
        items=build_items(
            verdicts,
            confirmed_by=confirmed_by,
            param_version=param_version,
            catalog_version=catalog_version,
        ),
    )
    try:
        receipt = client.writeback(request, actor=confirmed_by)
    except WritebackRetryable as exc:
        step("写回失败", error_code=WritebackRetryable.code, detail=str(exc))
        record.final_state = record.steps[-1].state
        record.total_elapsed_ms = record.steps[-1].elapsed_ms
        return record

    guard.transition(
        case.case_id, STATE_WRITTEN_BACK, actor=actor, detail=f"写回回执 {receipt.receipt_no}"
    )
    record.receipt_no = receipt.receipt_no
    record.item_count = receipt.item_count
    step("写回回执", detail=f"回执 {receipt.receipt_no}，条目 {receipt.item_count}")
    record.final_state = STATE_WRITTEN_BACK
    record.total_elapsed_ms = record.steps[-1].elapsed_ms
    assert_replay_clean(record)
    return record


def replay(
    sample_dir: str | Path,
    expectations_path: Optional[str | Path] = None,
    *,
    store: Optional[StateStore] = None,
    client: Optional[WritebackClient] = None,
    actor: str = "system",
    confirmed_by: str = "药师甲",
    param_version: str = "",
    catalog_version: str = "",
    model_metadata: Optional[Dict[str, Any]] = None,
    clock: Optional[Callable[[], float]] = None,
) -> List[ReplayRecord]:
    """从投递目录到写回回执，按笔回放整条链。"""
    if expectations_path is None:
        default = project_root() / DEFAULT_EXPECTATIONS
        expectations_path = default if default.exists() else None

    bundle = load_sample_bundle(sample_dir, expectations_path)
    result = run_check(sample_dir, expectations_path)
    own_store = store is None
    store = store if store is not None else StateStore(":memory:")
    try:
        if client is None:
            # 生产回放从环境变量取 PHARMACY_BASE_URL / PHARMACY_TOKEN；
            # 测试通过 client 参数注入替身，替身不进入生产路径。
            client = WritebackClient(store, settings=Settings.from_env())
        audio_sha256 = bundle.turns.recording.audio_sha256
        audio_path = bundle.turns.recording.audio_path
        by_dispense: Dict[str, List[ElementVerdict]] = {}
        for verdict in result.verdicts:
            by_dispense.setdefault(verdict.dispense_no, []).append(verdict)

        records: List[ReplayRecord] = []
        for dispense_no, verdicts in by_dispense.items():
            case = store.create_case(dispense_no, audio_sha256, audio_path=audio_path)
            record = replay_case(
                store,
                case,
                verdicts,
                client,
                actor=actor,
                confirmed_by=confirmed_by,
                param_version=param_version,
                catalog_version=catalog_version,
                model_metadata=model_metadata,
                clock=clock,
            )
            assert_replay_clean(record, audio_path=audio_path)
            records.append(record)
        return records
    finally:
        if own_store:
            store.close()


def write_replay(records: Sequence[ReplayRecord], out_path: str | Path) -> Path:
    """落可核对回放记录（JSON，UTF-8，不含患者可识别明细）。"""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = [record.to_dict() for record in records]
    for record in payload:
        assert_no_pii_fields([record, *(step for step in record["steps"])])
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return target
