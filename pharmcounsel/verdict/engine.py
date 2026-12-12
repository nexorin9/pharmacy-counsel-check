"""四值判定引擎守卫（命中 / 漏项 / 未判定 / 冲突，互斥且完备）。

本模块不重写判定逻辑，而是给冻结的 ``judge_dispense`` 套一层守卫：

* 四值互斥完备：同一笔同一要素同一时刻只能有一个值，且必须是四值之一；
* 低置信降级：命中/漏项/冲突的置信度低于 DSL 下限时降为未判定（不误报漏项）；
* 未判定单列：统计口径里 unknown 单独成列，绝不计入 miss；
* 非法输入拒绝：值非法、要素重复、要素缺失都抛错，不静默出表。

只回答「药师说了没说」，不判适宜性、不出诊断、不判执业资质。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ..errors import PharmCounselError
from ..models import (
    VERDICTS,
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_MISS,
    VERDICT_UNKNOWN,
    ElementVerdict,
)
from . import DispenseContext, judge_dispense
from .dsl import ELEMENT_RULES, RULE_BY_ID

#: 参与置信度降级的四个值（unknown 本身就是保守结果，无需再降级）
_DEGRADABLE = (VERDICT_HIT, VERDICT_MISS, VERDICT_CONFLICT)
_EXPECTED_IDS = tuple(rule.element_id for rule in ELEMENT_RULES)


class VerdictInvariantError(PharmCounselError):
    """四值互斥完备性被破坏。"""

    code = "VERDICT_INVARIANT"


@dataclass
class GuardResult:
    """一次守卫后的产物与降级留痕。"""

    verdicts: List[ElementVerdict] = field(default_factory=list)
    summary: Dict[str, int] = field(default_factory=dict)
    downgraded: List[str] = field(default_factory=list)


def assert_valid_value(verdict: ElementVerdict) -> None:
    if verdict.verdict not in VERDICTS:
        raise VerdictInvariantError(
            f"非法判定值：{verdict.verdict!r}",
            element_id=verdict.element_id,
            verdict=verdict.verdict,
        )


def assert_exclusive(verdicts: Sequence[ElementVerdict]) -> None:
    """同一 (dispense_no, element_id) 只能有一条，且值必须合法。"""
    seen: Dict[Tuple[str, str], str] = {}
    for verdict in verdicts:
        assert_valid_value(verdict)
        key = (verdict.dispense_no, verdict.element_id)
        if key in seen:
            raise VerdictInvariantError(
                f"同一笔同一要素出现两条判定：{key}",
                dispense_no=key[0],
                element_id=key[1],
                values=f"{seen[key]}|{verdict.verdict}",
            )
        seen[key] = verdict.verdict


def assert_complete(verdicts: Sequence[ElementVerdict]) -> None:
    """每个 dispense_no 都必须齐备 7 项要素，一项不多一项不少。"""
    by_dispense: Dict[str, set] = {}
    for verdict in verdicts:
        by_dispense.setdefault(verdict.dispense_no, set()).add(verdict.element_id)
    for dispense_no, ids in by_dispense.items():
        missing = set(_EXPECTED_IDS) - ids
        extra = ids - set(_EXPECTED_IDS)
        if missing or extra:
            raise VerdictInvariantError(
                f"要素不齐备：{dispense_no}",
                dispense_no=dispense_no,
                missing="、".join(sorted(missing)),
                extra="、".join(sorted(extra)),
            )


def validate_verdicts(verdicts: Sequence[ElementVerdict]) -> None:
    assert_exclusive(verdicts)
    assert_complete(verdicts)


def enforce_confidence_floor(verdicts: Iterable[ElementVerdict]) -> List[str]:
    """置信度低于 DSL 下限时降为未判定，返回降级留痕。"""
    downgraded: List[str] = []
    for verdict in verdicts:
        rule = RULE_BY_ID.get(verdict.element_id)
        if rule is None or verdict.verdict not in _DEGRADABLE:
            continue
        if verdict.confidence >= rule.confidence_floor:
            continue
        downgraded.append(
            f"{verdict.dispense_no}/{verdict.element_id}: "
            f"{verdict.verdict}@{verdict.confidence:g} → {VERDICT_UNKNOWN}"
        )
        verdict.note = f"LOW_CONFIDENCE:{verdict.verdict}@{verdict.confidence:g}; {verdict.note}".strip("; ")
        verdict.verdict = VERDICT_UNKNOWN
        verdict.confidence = 0.0
        verdict.evidence_text = ""
        verdict.evidence_start_ms = None
        verdict.evidence_end_ms = None
        verdict.writeback_ready = False
    return downgraded


def summarize_exclusive(verdicts: Sequence[ElementVerdict]) -> Dict[str, int]:
    """四值统计：未判定单独成列，四值之和恒等于总数。"""
    summary = {
        VERDICT_HIT: 0,
        VERDICT_MISS: 0,
        VERDICT_UNKNOWN: 0,
        VERDICT_CONFLICT: 0,
    }
    for verdict in verdicts:
        assert_valid_value(verdict)
        summary[verdict.verdict] += 1
    total = len(verdicts)
    if sum(summary.values()) != total:
        raise VerdictInvariantError("四值统计不完备", total=total, summary=str(summary))
    summary["total"] = total
    summary["not_applicable"] = sum(1 for verdict in verdicts if not verdict.applicable)
    summary["unknown_not_counted_as_miss"] = 1
    summary["writeback_ready"] = int(
        bool(verdicts)
        and not any(v.verdict == VERDICT_UNKNOWN and v.applicable for v in verdicts)
    )
    return summary


def judge_guarded(ctx: DispenseContext, enforce_floor: bool = True) -> GuardResult:
    """判定一笔并做互斥完备守卫。"""
    verdicts = judge_dispense(ctx)
    downgraded = enforce_confidence_floor(verdicts) if enforce_floor else []
    validate_verdicts(verdicts)
    return GuardResult(verdicts=verdicts, summary=summarize_exclusive(verdicts), downgraded=downgraded)


def guard_batch(ctxs: Sequence[DispenseContext], enforce_floor: bool = True) -> GuardResult:
    """批量判定：跨笔校验互斥，按笔校验完备。"""
    verdicts: List[ElementVerdict] = []
    downgraded: List[str] = []
    for ctx in ctxs:
        result = judge_guarded(ctx, enforce_floor=enforce_floor)
        verdicts.extend(result.verdicts)
        downgraded.extend(result.downgraded)
    validate_verdicts(verdicts)  # 跨笔也不允许同键重复
    return GuardResult(verdicts=verdicts, summary=summarize_exclusive(verdicts), downgraded=downgraded)


def verdict_of(
    result: GuardResult, dispense_no: str, element_id: str
) -> Optional[ElementVerdict]:
    for verdict in result.verdicts:
        if verdict.dispense_no == dispense_no and verdict.element_id == element_id:
            return verdict
    return None
