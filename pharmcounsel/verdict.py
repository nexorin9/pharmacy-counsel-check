"""三态判定内核（本轮是四值互斥完备：命中 / 漏项 / 未判定 / 冲突）。

判定内核只回答一个问题：**药师这一笔该交代的要素说到了没有**。

三条硬规矩：
1. **未判定不等于漏项**。依据不足、数据缺失、角色判不准时一律判未判定；
   误报漏项会让药师不信任工具，比漏报代价大得多。
2. **不适用不等于未判定**。甲类药没有「乙类先行自付比例」这一说，
   目录里没有同类条目时也没有同类药可告知 —— 这两种情况不阻断写回。
3. **医保口径只认权威源**。乙类先行自付比例一律取医保支付参数表；
   发药明细里那一列只是导出内容，模型给的数值也一律丢弃。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .elements import ELEMENTS, EXTRACTORS, ElementSpec, extract_same_class
from .models import (
    SOURCE_RULE,
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_MISS,
    VERDICT_UNKNOWN,
    CatalogEntry,
    CoverageParam,
    DispenseRecord,
    DrugExpectation,
    ElementVerdict,
    Turn,
)

#: 先行自付比例比对容差（百分点）。来源：经验推断 · 待接入。
RATIO_TOLERANCE_PP = 0.5


@dataclass
class DispenseContext:
    """判定一笔发药所需的全部原料。"""

    record: DispenseRecord
    catalog_entry: Optional[CatalogEntry] = None
    same_class: List[CatalogEntry] = field(default_factory=list)
    expectation: Optional[DrugExpectation] = None
    coverage_param: Optional[CoverageParam] = None
    pharmacist_turns: List[Turn] = field(default_factory=list)
    patient_turns: List[Turn] = field(default_factory=list)
    role_note: str = "OK"
    role_confidence: float = 0.0


def _pharmacist_window(turns: Sequence[Turn]) -> Optional[Tuple[int, int]]:
    """药师话轮覆盖的时间范围，用于给漏项一个可回看的秒数区间。"""
    if not turns:
        return None
    return (turns[0].start_ms, turns[-1].end_ms)


def _evidence(turns: Sequence[Turn], slot) -> Tuple[str, Optional[int], Optional[int]]:
    """从语义槽取原话与秒级锚点。"""
    if slot is None:
        window = _pharmacist_window(turns)
        return "", window[0] if window else None, window[1] if window else None
    return slot.text, slot.start_ms, slot.end_ms


def _num(value: float) -> str:
    """数字排版：整数不带小数尾巴（2 而不是 2.0）。"""
    return f"{value:g}"


def _build(
    spec: ElementSpec,
    record: DispenseRecord,
    verdict: str,
    note: str = "",
    evidence: Tuple[str, Optional[int], Optional[int]] = ("", None, None),
    confidence: float = 0.0,
    applicable: bool = True,
) -> ElementVerdict:
    text, start_ms, end_ms = evidence
    return ElementVerdict(
        dispense_no=record.dispense_no,
        drug_name=record.drug_name,
        drug_code=record.drug_code,
        window_id=record.window_id,
        element_id=spec.element_id,
        element_name=spec.name,
        verdict=verdict,
        evidence_text=text,
        evidence_start_ms=start_ms,
        evidence_end_ms=end_ms,
        basis_ref=spec.basis_ref,
        basis_source=spec.basis_source,
        confidence=confidence,
        source=SOURCE_RULE,
        note=note,
        applicable=applicable,
    )


def _judge_dose(spec, ctx) -> ElementVerdict:
    exp = ctx.expectation
    if exp is None:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_EXPECTATION_CONFIG", confidence=0.0)
    if exp.dose_value is None:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_DOSE_CONFIG", confidence=0.0)

    slots = EXTRACTORS["dose"](ctx.pharmacist_turns)
    if not slots:
        return _build(spec, ctx.record, VERDICT_MISS, "未检出每次用量表述", _evidence(ctx.pharmacist_turns, None), 0.8)

    slot = slots.first
    if exp.dose_unit and slot.unit and exp.dose_unit != slot.unit:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"剂量单位不一致：交代「{slot.unit}」，院内配置「{exp.dose_unit}」",
            _evidence(ctx.pharmacist_turns, slot),
            0.9,
        )
    if abs(slot.value - exp.dose_value) > exp.dose_tolerance:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"剂量与院内配置不符：交代 {_num(slot.value)}{slot.unit}，配置 {_num(exp.dose_value)}{exp.dose_unit}",
            _evidence(ctx.pharmacist_turns, slot),
            0.9,
        )
    return _build(
        spec,
        ctx.record,
        VERDICT_HIT,
        f"每次 {_num(slot.value)}{slot.unit}",
        _evidence(ctx.pharmacist_turns, slot),
        0.9,
    )


def _judge_frequency(spec, ctx) -> ElementVerdict:
    exp = ctx.expectation
    if exp is None or exp.daily_times is None:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_FREQUENCY_CONFIG", confidence=0.0)

    slots = EXTRACTORS["frequency"](ctx.pharmacist_turns)
    if not slots:
        return _build(spec, ctx.record, VERDICT_MISS, "未检出每日次数表述", _evidence(ctx.pharmacist_turns, None), 0.8)

    slot = slots.first
    if int(slot.value) != exp.daily_times:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"每日次数与院内配置不符：交代 {int(slot.value)} 次，配置 {exp.daily_times} 次",
            _evidence(ctx.pharmacist_turns, slot),
            0.9,
        )
    return _build(spec, ctx.record, VERDICT_HIT, f"每日 {int(slot.value)} 次", _evidence(ctx.pharmacist_turns, slot), 0.9)


def _judge_course(spec, ctx) -> ElementVerdict:
    exp = ctx.expectation
    if exp is None:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_EXPECTATION_CONFIG", confidence=0.0)
    if exp.course_days is None and not exp.course_long_term:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_COURSE_CONFIG", confidence=0.0)

    slots = EXTRACTORS["course"](ctx.pharmacist_turns)
    if not slots:
        return _build(spec, ctx.record, VERDICT_MISS, "未检出疗程表述", _evidence(ctx.pharmacist_turns, None), 0.8)

    slot = slots.first
    long_term_slot = slot.value < 0
    if exp.course_long_term:
        if long_term_slot:
            return _build(spec, ctx.record, VERDICT_HIT, "交代为长期服用", _evidence(ctx.pharmacist_turns, slot), 0.85)
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"院内配置为长期服用，交代为固定 {int(slot.value)} 天",
            _evidence(ctx.pharmacist_turns, slot),
            0.85,
        )
    if long_term_slot:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"院内配置疗程 {exp.course_days} 天，交代为长期服用",
            _evidence(ctx.pharmacist_turns, slot),
            0.85,
        )
    if int(slot.value) != exp.course_days:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"疗程与院内配置不符：交代 {int(slot.value)} 天，配置 {exp.course_days} 天",
            _evidence(ctx.pharmacist_turns, slot),
            0.9,
        )
    return _build(spec, ctx.record, VERDICT_HIT, f"疗程 {int(slot.value)} 天", _evidence(ctx.pharmacist_turns, slot), 0.9)


def _judge_storage(spec, ctx) -> ElementVerdict:
    exp = ctx.expectation
    if exp is None:
        # 依据不足：院内没有该品种配置 ⇒ 恒未判定（不得判 hit，也不得判 miss）
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_EXPECTATION_CONFIG", confidence=0.0)
    if not exp.storage_points:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_STORAGE_POINTS_CONFIG", confidence=0.0)

    spoken = " ".join(turn.text for turn in ctx.pharmacist_turns)
    covered = [point for point in exp.storage_points if point in spoken]
    if not covered:
        return _build(
            spec,
            ctx.record,
            VERDICT_MISS,
            "未检出储存要点：" + "、".join(exp.storage_points),
            _evidence(ctx.pharmacist_turns, None),
            0.8,
        )
    slots = EXTRACTORS["storage"](ctx.pharmacist_turns)
    note = f"覆盖 {len(covered)}/{len(exp.storage_points)} 个要点"
    confidence = 0.9 if len(covered) == len(exp.storage_points) else 0.75
    return _build(spec, ctx.record, VERDICT_HIT, note, _evidence(ctx.pharmacist_turns, slots.first), confidence)


def _judge_same_class(spec, ctx) -> ElementVerdict:
    if ctx.catalog_entry is None:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "CATALOG_UNAVAILABLE", confidence=0.0)
    if not ctx.same_class:
        # 目录里确实没有同类条目 ⇒ 本笔没有可告知的同类药，不算漏项、不阻断写回
        return _build(
            spec,
            ctx.record,
            VERDICT_UNKNOWN,
            "NO_SAME_CLASS_CANDIDATE",
            confidence=0.0,
            applicable=False,
        )

    slots = extract_same_class(ctx.pharmacist_turns)
    if slots:
        return _build(spec, ctx.record, VERDICT_HIT, "有同类提示语义", _evidence(ctx.pharmacist_turns, slots.first), 0.85)

    spoken = " ".join(turn.text for turn in ctx.pharmacist_turns)
    for candidate in ctx.same_class:
        for name in candidate.all_names():
            if name and name in spoken:
                return _build(
                    spec,
                    ctx.record,
                    VERDICT_HIT,
                    f"点到了同类条目：{name}",
                    (name, ctx.pharmacist_turns[0].start_ms, ctx.pharmacist_turns[-1].end_ms),
                    0.85,
                )

    names = "、".join(candidate.generic_name for candidate in ctx.same_class[:3])
    return _build(
        spec,
        ctx.record,
        VERDICT_MISS,
        f"未告知同类药品信息（目录同类条目：{names}）",
        _evidence(ctx.pharmacist_turns, None),
        0.8,
    )


def _judge_insurance_class(spec, ctx) -> ElementVerdict:
    record_class = (ctx.record.insurance_class or "").strip()
    if not record_class:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "DATA_MISSING_INSURANCE_CLASS", confidence=0.0)

    slots = EXTRACTORS["insurance_class"](ctx.pharmacist_turns)
    if not slots:
        return _build(
            spec,
            ctx.record,
            VERDICT_MISS,
            f"未告知医保类别（本笔为{record_class}）",
            _evidence(ctx.pharmacist_turns, None),
            0.8,
        )

    slot = slots.first
    spoken_class = slot.unit
    if spoken_class != record_class:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"医保类别与本笔不一致：交代「{spoken_class}」，本笔为「{record_class}」",
            _evidence(ctx.pharmacist_turns, slot),
            0.9,
        )
    return _build(spec, ctx.record, VERDICT_HIT, f"交代医保类别 {spoken_class}", _evidence(ctx.pharmacist_turns, slot), 0.9)


def _judge_prepay_ratio(spec, ctx) -> ElementVerdict:
    record_class = (ctx.record.insurance_class or "").strip()
    if not record_class:
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "DATA_MISSING_INSURANCE_CLASS", confidence=0.0)
    if record_class != "乙类":
        # 甲类 / 自费没有「先行自付比例」这一说 ⇒ 本笔不适用，不阻断写回
        return _build(
            spec,
            ctx.record,
            VERDICT_UNKNOWN,
            f"NOT_APPLICABLE_{record_class}",
            confidence=0.0,
            applicable=False,
        )

    param = ctx.coverage_param
    if param is None:
        # 参数缺失 ⇒ 恒未判定并阻断写回；模型给出的任何数值一律丢弃
        return _build(spec, ctx.record, VERDICT_UNKNOWN, "COVERAGE_PARAM_MISSING", confidence=0.0)
    if param.effective_date is not None and ctx.record.dispense_time.date() < param.effective_date:
        return _build(
            spec,
            ctx.record,
            VERDICT_UNKNOWN,
            f"COVERAGE_PARAM_NOT_EFFECTIVE（{param.effective_date.isoformat()} 起生效）",
            confidence=0.0,
        )

    slots = EXTRACTORS["prepay_ratio"](ctx.pharmacist_turns)
    if not slots:
        return _build(
            spec,
            ctx.record,
            VERDICT_MISS,
            "未告知乙类先行自付比例",
            _evidence(ctx.pharmacist_turns, None),
            0.8,
        )

    slot = slots.first
    expected_pp = param.pre_pay_ratio * 100
    if abs(slot.value - expected_pp) > RATIO_TOLERANCE_PP:
        return _build(
            spec,
            ctx.record,
            VERDICT_CONFLICT,
            f"先行自付比例与参数表不符：交代 {slot.value:g}%，参数表 {expected_pp:g}%（{param.param_version}）",
            _evidence(ctx.pharmacist_turns, slot),
            0.9,
        )
    return _build(
        spec,
        ctx.record,
        VERDICT_HIT,
        f"先行自付比例 {expected_pp:g}%（参数版本 {param.param_version}）",
        _evidence(ctx.pharmacist_turns, slot),
        0.9,
    )


_JUDGES = {
    "dose": _judge_dose,
    "frequency": _judge_frequency,
    "course": _judge_course,
    "storage": _judge_storage,
    "same_class": _judge_same_class,
    "insurance_class": _judge_insurance_class,
    "prepay_ratio": _judge_prepay_ratio,
}


def judge_dispense(ctx: DispenseContext) -> List[ElementVerdict]:
    """判定一笔发药的 7 项要素，返回 7 条互斥完备的结论。"""
    verdicts: List[ElementVerdict] = []

    role_failed = ctx.role_note not in ("OK", "")
    no_turns = not ctx.pharmacist_turns

    for spec in ELEMENTS:
        if role_failed:
            verdict = _build(spec, ctx.record, VERDICT_UNKNOWN, f"ROLE_UNKNOWN:{ctx.role_note}", confidence=0.0)
        elif no_turns:
            verdict = _build(spec, ctx.record, VERDICT_UNKNOWN, "NO_TURNS_FOR_DISPENSE", confidence=0.0)
        else:
            verdict = _JUDGES[spec.element_id](spec, ctx)
        verdicts.append(verdict)

    # 写回 gating：本笔存在「适用的未判定项」时不允许写回。
    # 不适用的要素（如甲类药的先行自付比例）不算数 —— 否则甲类药永远写不回去。
    ready = not any(v.verdict == VERDICT_UNKNOWN and v.applicable for v in verdicts)
    for verdict in verdicts:
        verdict.writeback_ready = ready
    return verdicts


def summarize(verdicts: Sequence[ElementVerdict]) -> dict:
    """统计口径：命中 / 漏项 / 未判定 / 冲突，拒判单独成列。"""
    summary = {
        VERDICT_HIT: 0,
        VERDICT_MISS: 0,
        VERDICT_UNKNOWN: 0,
        VERDICT_CONFLICT: 0,
    }
    for verdict in verdicts:
        summary[verdict.verdict] = summary.get(verdict.verdict, 0) + 1
    summary["total"] = len(verdicts)
    summary["not_applicable"] = sum(1 for v in verdicts if not v.applicable)
    summary["writeback_ready"] = (
        not any(v.verdict == VERDICT_UNKNOWN and v.applicable for v in verdicts) if verdicts else False
    )
    return summary
