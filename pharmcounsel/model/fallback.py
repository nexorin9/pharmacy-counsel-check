"""确定性兜底：模型不可达时仍给出可核对结果，但拒判而非误判。

三条兜底路径全部复用已有确定性逻辑，不重新发明判定：
* 药名候选 → reuse :func:`pharmcounsel.align.align_catalog`（目录精确匹配）；
* 要素证据 → reuse :mod:`pharmcounsel.elements` 的 EXTRACTORS 关键词表；
* 语义角色 → reuse :func:`pharmcounsel.role.attribute_roles`。

纪律（不可退让）：
1. 兜底命中只作「低置信·待人工复核」的候选证据，verdict 恒 unknown；
2. 未命中一律 unknown，**绝不判漏项**——误报漏项会让药师不信任工具；
3. 模型中给出的任何数值（尤其先行自付比例）一律不采信，兜底只取原话证据，
   不取 EXTRACTORS 抽出的数值槽；
4. 多候选药名不猜规格，全部低置信列候选转人工选。

本模块同时承载调用审计与人工否决回写，形成「模型说 → 人改」链。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from ..align import align_catalog
from ..elements import EXTRACTORS
from ..models import (
    ROLE_UNKNOWN,
    SOURCE_RULE,
    VERDICT_UNKNOWN,
    CatalogEntry,
    Turn,
)
from ..role import attribute_roles
from .audit import AuditStore, CallAudit, HumanOverride, hash_request, new_call_id
from .schemas import (
    FALLBACK_CONFIDENCE,
    DrugCandidate,
    DrugCandidateResponse,
    FallbackElementVerdict,
    RoleAssignment,
    RoleClassifyResponse,
)

#: 兜底路径的模型名字段：审计里能和真实模型名区分开
FALLBACK_MODEL_NAME = "deterministic-fallback"

#: 默认审计仓：调用方不传 store 时用本仓，便于「按 call_id 改判」直接调用
_default_audit_store = AuditStore()


def get_default_audit_store() -> AuditStore:
    """返回进程级默认审计仓（生产由网关注入具体 store，测试可自行新建）。"""
    return _default_audit_store


# ---------------------------------------------------------------------------
# 三件兜底
# ---------------------------------------------------------------------------


def fallback_classify_roles(turns: Sequence[Turn]) -> RoleClassifyResponse:
    """角色兜底：复用交互线索打分；置信不足一律 unknown，不猜哪侧是药师。"""
    roles, confidence, reason = attribute_roles(list(turns))
    assignments: List[RoleAssignment] = []
    for spk in sorted({turn.spk for turn in turns if turn.spk}):
        role = roles.get(spk, ROLE_UNKNOWN)
        # 规则命中也只给低置信候选；低置信/线索打架时 confidence 直接为 0
        score = min(FALLBACK_CONFIDENCE, confidence) if reason == "OK" else 0.0
        assignments.append(
            RoleAssignment(
                spk=spk,
                role=role,
                confidence=round(score, 3),
                evidence="",
                source=SOURCE_RULE,
                note=f"低置信·待人工复核（{reason}）" if reason == "OK" else f"无法判定（{reason}）",
            )
        )
    return RoleClassifyResponse(assignments=assignments, reason=reason, source=SOURCE_RULE)


def fallback_extract_elements(
    turns: Sequence[Turn],
    element_ids: Sequence[str],
    drug_name: str = "",
) -> List[FallbackElementVerdict]:
    """要素兜底：复用 EXTRACTORS 关键词表。

    命中项只写候选证据 + 低置信 + 待人工复核；未命中项 verdict 仍为
    ``unknown``。返回值里不会出现 ``miss``，也不会坐实 ``hit``。
    """
    results: List[FallbackElementVerdict] = []
    del drug_name  # 关键词兜底不依赖药名；数值槽一律不采信
    for element_id in element_ids:
        extractor = EXTRACTORS.get(element_id)
        slotset = extractor(list(turns)) if extractor else None
        slot = slotset.first if slotset else None
        if slot is not None:
            results.append(
                FallbackElementVerdict(
                    element_id=element_id,
                    verdict=VERDICT_UNKNOWN,
                    candidate_hit=True,
                    # 只取原话与秒数，丢弃 slot.value（模型/规则给出的任何数值都不采信）
                    evidence_text=slot.text,
                    evidence_start_ms=slot.start_ms,
                    evidence_end_ms=slot.end_ms,
                    confidence=FALLBACK_CONFIDENCE,
                    source=SOURCE_RULE,
                    note="低置信·待人工复核",
                )
            )
        else:
            results.append(
                FallbackElementVerdict(
                    element_id=element_id,
                    verdict=VERDICT_UNKNOWN,
                    candidate_hit=False,
                    confidence=0.0,
                    source=SOURCE_RULE,
                    note="未命中→未判定，非漏项",
                )
            )
    return results


def fallback_resolve_drug_candidates(
    names: Sequence[str],
    catalog: Sequence[CatalogEntry],
) -> DrugCandidateResponse:
    """药名兜底：复用 align_catalog 做目录精确匹配，多候选列候选不猜规格。"""
    candidates: List[DrugCandidate] = []
    for name in names:
        result = align_catalog(name, "", list(catalog))
        if result.entry is not None:
            candidates.append(
                DrugCandidate(
                    drug_code=result.entry.drug_code,
                    confidence=FALLBACK_CONFIDENCE,
                    matched_name=name,
                    source=SOURCE_RULE,
                    note=f"低置信·待人工复核（{result.reason}）",
                )
            )
        elif result.candidates:
            # 同一通用名多规格：全部列候选，交人工选规格，不自动绑定
            candidates.extend(
                DrugCandidate(
                    drug_code=entry.drug_code,
                    confidence=FALLBACK_CONFIDENCE,
                    matched_name=name,
                    source=SOURCE_RULE,
                    note="目录多候选·拒歧义待人工选规格",
                )
                for entry in result.candidates
            )
        # 未命中：不造候选、不判漏项，交由上层按「未绑定/未判定」处理
    return DrugCandidateResponse(candidates=candidates, source=SOURCE_RULE)


# ---------------------------------------------------------------------------
# 兜底调用的审计与人工否决回写
# ---------------------------------------------------------------------------


def record_fallback_call(
    store: AuditStore,
    operation: str,
    payload: Dict[str, Any],
    error_code: str,
    *,
    http_status: Optional[int] = None,
) -> CallAudit:
    """模型失败转兜底时落一条审计：六字段齐全，并记下触发兜底的错误码。"""
    audit = CallAudit(
        call_id=new_call_id(),
        operation=operation,
        model_name=FALLBACK_MODEL_NAME,
        input_hash=hash_request(payload),
        elapsed_ms=0,
        http_status=http_status,
        source=SOURCE_RULE,
        attempts=0,
        retry_count=0,
        error_code=error_code,
        fallback_reason="MODEL_FAILED",
    )
    return store.record(audit)


def apply_human_override(
    call_id: str,
    reviewer: str,
    *,
    store: Optional[AuditStore] = None,
    original: Optional[Dict[str, Any]] = None,
    revised: Optional[Dict[str, Any]] = None,
    note: str = "",
) -> CallAudit:
    """把否决标记与改判人回写到对应 call_id，返回可核对记录。

    签名为 ``(call_id, reviewer, ...)``；业务/界面层可用 ``store=`` 指定
    具体审计仓（例如 ``gateway.audit_store``）。委托给
    :meth:`AuditStore.apply_human_override`，形成「模型说 → 人改」链。
    """
    target = store if store is not None else _default_audit_store
    return target.apply_human_override(
        call_id, reviewer, original=original, revised=revised, note=note
    )


__all__ = [
    "FALLBACK_MODEL_NAME",
    "get_default_audit_store",
    "fallback_classify_roles",
    "fallback_extract_elements",
    "fallback_resolve_drug_candidates",
    "record_fallback_call",
    "apply_human_override",
    "AuditStore",
    "CallAudit",
    "HumanOverride",
]
