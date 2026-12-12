"""六条降级路径的可执行矩阵。

与 ``docs/degrade-matrix.md`` 一一对应：错误码 / 状态 / 是否出要素 /
是否可写回 四列，外加逐条依据（文件 + 文号 + 条款）。

失败纪律：不生成要素行、不改业务数据、不发写回请求；只允许状态按
冻结状态机的合法路径迁移，或追加只增不改的审计事件。写回部分成功时
只重投未成功条目，已成功条目绝不重复写。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from ..models import (
    STATE_CONFIRMED,
    STATE_INDETERMINATE,
    STATE_PENDING_REVIEW,
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBE_FAILED,
    STATE_WRITEBACK_RETRY,
    AuditEvent,
    WritebackReceipt,
)
from ..state import StateStore
from .dsl import (
    BASIS_CODE_DRUG,
    BASIS_NHSA_ART25,
    BASIS_RX_ART31,
    BASIS_RX_ART33,
    BasisRef,
)


@dataclass(frozen=True)
class DegradeRule:
    """一条降级路径。"""

    path_id: str
    name: str
    error_code: str
    from_state: str
    to_state: str
    emits_elements: bool
    writeback_allowed: bool
    basis: BasisRef
    note: str = ""


DEGRADE_RULES: Tuple[DegradeRule, ...] = (
    DegradeRule(
        "ASR_UNREACHABLE", "ASR 不可达 / 超时", "ASR_UNREACHABLE",
        STATE_PENDING_TRANSCRIBE, STATE_TRANSCRIBE_FAILED, False, False,
        BASIS_RX_ART33,
        "待转写 → 转写失败；不生成要素、不写回；退避重试后转人工。",
    ),
    DegradeRule(
        "ASR_NO_SPEAKER", "服务端不返回 speaker", "ASR_NO_SPEAKER",
        STATE_PENDING_REVIEW, STATE_PENDING_REVIEW, False, False,
        BASIS_RX_ART31,
        "全笔 unknown 且阻断写回；状态留在待核对，不退化成整段当药师说话。",
    ),
    DegradeRule(
        "CATALOG_UNAVAILABLE", "药品目录不可得 / 多候选未绑定", "CATALOG_UNAVAILABLE",
        STATE_PENDING_REVIEW, STATE_PENDING_REVIEW, False, False,
        BASIS_CODE_DRUG,
        "本笔不判定；状态留待核对，不写回；多候选转人工选规格。",
    ),
    DegradeRule(
        "COVERAGE_PARAM_MISSING", "医保参数缺该 drug_code", "COVERAGE_PARAM_MISSING",
        STATE_PENDING_REVIEW, STATE_PENDING_REVIEW, False, False,
        BASIS_NHSA_ART25,
        "R7 恒 unknown 且阻断写回；模型给的数值一律丢弃。",
    ),
    DegradeRule(
        "DISPENSE_AMBIGUOUS", "时间窗重叠超过两笔", "DISPENSE_AMBIGUOUS",
        STATE_PENDING_REVIEW, STATE_INDETERMINATE, False, False,
        BASIS_RX_ART33,
        "时间窗弱匹配为产品自有规则（spec.md §2 / plan.md §5）；"
        "冻结状态机无「待匹配」态，映射到「不可判定」；拒绝自动匹配转人工。",
    ),
    DegradeRule(
        "WRITEBACK_PARTIAL", "写回部分成功", "WRITEBACK_PARTIAL",
        STATE_CONFIRMED, STATE_WRITEBACK_RETRY, False, True,
        BASIS_RX_ART33,
        "写回闭环为产品自有（spec.md §4 / plan.md §5）；"
        "只重投未成功条目；已成功条目不重复写；不新增要素行。",
    ),
)

RULE_BY_PATH: Dict[str, DegradeRule] = {rule.path_id: rule for rule in DEGRADE_RULES}


@dataclass(frozen=True)
class DegradeOutcome:
    """降级动作的可核对结果。"""

    rule: DegradeRule
    state: str
    verdict_rows: int = 0
    writeback_requests: int = 0
    detail: str = ""


def rule_for(path_id: str) -> DegradeRule:
    try:
        return RULE_BY_PATH[path_id]
    except KeyError as exc:
        raise ValueError(f"未知降级路径：{path_id}") from exc


def apply_degrade(store: StateStore, case_id: str, path_id: str, actor: str = "system") -> DegradeOutcome:
    """按矩阵迁移状态并记录审计；不生成要素、不发起写回。"""
    rule = rule_for(path_id)
    case = store.get_case(case_id)
    if case is None:
        raise ValueError(f"找不到这笔：{case_id}")
    if case.state != rule.from_state:
        raise ValueError(f"状态前置不符：{case.state} ≠ {rule.from_state}")

    if rule.from_state != rule.to_state:
        store.transition(case_id, rule.to_state, actor, rule.error_code, rule.name)
    else:
        store.append_audit(
            AuditEvent(
                event_id=uuid.uuid4().hex[:24],
                case_id=case_id,
                event_type="DEGRADE",
                from_state=case.state,
                to_state=case.state,
                actor=actor,
                detail=f"{rule.error_code}:{rule.name}",
                basis_ref=rule.basis.label(),
            )
        )
    return DegradeOutcome(
        rule=rule,
        state=rule.to_state,
        detail=f"{rule.error_code}:{rule.to_state}",
    )


def partial_retry_items(receipt: WritebackReceipt, items: Sequence[dict]) -> List[dict]:
    """只挑出未成功条目；已成功条目绝不重投。"""
    failed_ids = {
        str(item_id)
        for item_id, status in (receipt.per_item or {}).items()
        if status != "ok"
    }
    if not receipt.per_item:
        # 没有逐条回执 ⇒ 保守重投全部，但绝不重复写已标成功的条目
        failed_ids = {str(item.get("item_id", "")) for item in items}
    seen: set = set()
    retry: List[dict] = []
    for item in items:
        item_id = str(item.get("item_id", ""))
        if item_id in failed_ids and item_id not in seen:
            seen.add(item_id)
            retry.append(item)
    return retry


def record_writeback_attempt(
    store: StateStore,
    case_id: str,
    items: Sequence[dict],
    actor: str = "system",
) -> str:
    """记一次写回出站（测试与上层用它证明「请求确实发出」）。"""
    event = AuditEvent(
        event_id=uuid.uuid4().hex[:24],
        case_id=case_id,
        event_type="WRITEBACK",
        actor=actor,
        detail="、".join(str(item.get("item_id", "")) for item in items),
        call_metadata={"item_ids": [str(item.get("item_id", "")) for item in items]},
    )
    return store.append_audit(event)
