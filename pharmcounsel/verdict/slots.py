"""语义槽与冲突分支强化。

三处最容易误判的地方在这里单独收紧：

1. 剂量数值槽与院内配置比对：单位先归一，容差读院内配置，缺省 0 走保守口径；
2. 医保类别词与本笔 ``insurance_class`` 一致性：一致命中、不一致冲突、
   类别词缺失未判定（口语漏检不冒充漏项）；
3. 疗程与储存要点：院内无该品种配置时恒未判定。

每条冲突都返回原话锚点（话轮 id + 毫秒区间）与冲突双方的值，
便于药师点回那一秒复核。本模块只判断「药师说了没说」，
不判适宜性、不下诊断。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from ..elements import EXTRACTORS, Slot, SlotSet
from ..errors import PharmCounselError
from ..models import (
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_UNKNOWN,
    DrugExpectation,
    ElementVerdict,
    Turn,
)
from . import RATIO_TOLERANCE_PP, DispenseContext, judge_dispense

#: 剂量单位归一表：同义写法归到同一 canonical 值，避免「毫升/ml」被误判冲突
UNIT_ALIASES: Dict[str, str] = {
    "毫升": "ml", "ml": "ml", "mL": "ml", "ML": "ml",
    "克": "g", "g": "g", "G": "g",
    "毫克": "mg", "mg": "mg", "MG": "mg",
    "片": "片", "粒": "粒", "袋": "袋", "支": "支",
}


def normalize_unit(unit: str) -> str:
    raw = (unit or "").strip()
    return UNIT_ALIASES.get(raw, raw)


class ConflictAnchorError(PharmCounselError):
    """冲突缺原话锚点，不许出表。"""

    code = "CONFLICT_ANCHOR_MISSING"


@dataclass(frozen=True)
class Comparison:
    """一条语义槽的比对结果。"""

    element_id: str
    verdict: str
    spoken: str
    expected: str
    note: str
    slot: Optional[Slot] = None

    @property
    def has_anchor(self) -> bool:
        return self.slot is not None and bool(self.slot.text)


@dataclass(frozen=True)
class ConflictReport:
    """一条带原话锚点的冲突：冲突双方的值都能看到。"""

    element_id: str
    spoken: str
    expected: str
    note: str
    evidence_text: str
    evidence_start_ms: Optional[int]
    evidence_end_ms: Optional[int]
    turn_id: str = ""

    @property
    def has_anchor(self) -> bool:
        return bool(self.evidence_text) and self.turn_id != ""


def slots_for(turns: Sequence[Turn], element_id: str) -> SlotSet:
    """复用既有抽取器取槽，不另造一套正则。"""
    extractor = EXTRACTORS[element_id]
    return extractor(list(turns))


def compare_dose(ctx: DispenseContext, tolerance: Optional[float] = None) -> Comparison:
    """剂量数值槽 vs 院内配置：先查单位，再查容差。院内无配置恒未判定。"""
    exp: Optional[DrugExpectation] = ctx.expectation
    if exp is None or exp.dose_value is None:
        return Comparison("dose", VERDICT_UNKNOWN, "", "", "NO_DOSE_CONFIG")
    slot_set = slots_for(ctx.pharmacist_turns, "dose")
    if not slot_set:
        return Comparison("dose", VERDICT_UNKNOWN, "", f"{exp.dose_value:g}{exp.dose_unit}", "NO_DOSE_SPOKEN")
    slot = slot_set.first
    assert slot is not None
    tol = exp.dose_tolerance if tolerance is None else tolerance
    spoken_unit = normalize_unit(slot.unit)
    expected_unit = normalize_unit(exp.dose_unit)
    if expected_unit and spoken_unit and spoken_unit != expected_unit:
        return Comparison(
            "dose",
            VERDICT_CONFLICT,
            f"{slot.value:g}{slot.unit}",
            f"{exp.dose_value:g}{exp.dose_unit}",
            f"剂量单位不符：交代「{slot.unit}」，配置「{exp.dose_unit}」",
            slot,
        )
    if abs(slot.value - exp.dose_value) > tol:
        return Comparison(
            "dose",
            VERDICT_CONFLICT,
            f"{slot.value:g}{slot.unit}",
            f"{exp.dose_value:g}{exp.dose_unit}",
            f"剂量超出容差（±{tol:g}）",
            slot,
        )
    return Comparison(
        "dose",
        VERDICT_HIT,
        f"{slot.value:g}{slot.unit}",
        f"{exp.dose_value:g}{exp.dose_unit}",
        f"剂量一致（容差 ±{tol:g}）",
        slot,
    )


def compare_insurance_class(ctx: DispenseContext) -> Comparison:
    """医保类别一致性：词缺失未判定，归一后不一致冲突。"""
    record_class = (ctx.record.insurance_class or "").strip()
    if not record_class:
        return Comparison("insurance_class", VERDICT_UNKNOWN, "", "", "DATA_MISSING_INSURANCE_CLASS")
    slot_set = slots_for(ctx.pharmacist_turns, "insurance_class")
    if not slot_set:
        return Comparison("insurance_class", VERDICT_UNKNOWN, "", record_class, "NO_CLASS_WORD")
    slot = slot_set.first
    assert slot is not None
    spoken_class = normalize_unit(slot.unit)  # 类别词已在抽取器里归一到 甲/乙/自费
    if spoken_class != record_class:
        return Comparison(
            "insurance_class",
            VERDICT_CONFLICT,
            spoken_class,
            record_class,
            "医保类别与本笔不一致",
            slot,
        )
    return Comparison(
        "insurance_class", VERDICT_HIT, spoken_class, record_class, "医保类别一致", slot
    )


def compare_course(ctx: DispenseContext) -> Comparison:
    """疗程一致性：院内无配置恒未判定；长期与固定天数冲突。"""
    exp: Optional[DrugExpectation] = ctx.expectation
    if exp is None or (exp.course_days is None and not exp.course_long_term):
        return Comparison("course", VERDICT_UNKNOWN, "", "", "NO_COURSE_CONFIG")
    slot_set = slots_for(ctx.pharmacist_turns, "course")
    if not slot_set:
        return Comparison("course", VERDICT_UNKNOWN, "", str(exp.course_days), "NO_COURSE_SPOKEN")
    slot = slot_set.first
    assert slot is not None
    spoken_long = slot.value < 0
    if exp.course_long_term:
        verdict = VERDICT_HIT if spoken_long else VERDICT_CONFLICT
        spoken = "长期服用" if spoken_long else f"{int(slot.value)}天"
        expected = "长期服用"
    else:
        verdict = VERDICT_HIT if not spoken_long and int(slot.value) == exp.course_days else VERDICT_CONFLICT
        spoken = "长期服用" if spoken_long else f"{int(slot.value)}天"
        expected = f"{exp.course_days}天"
    return Comparison(
        "course", verdict, spoken, expected,
        "疗程一致" if verdict == VERDICT_HIT else "疗程与院内配置冲突", slot,
    )


def compare_prepay_ratio(ctx: DispenseContext) -> Comparison:
    """比例只认医保参数表；参数缺失恒未判定，模型数值永不参与。"""
    record_class = (ctx.record.insurance_class or "").strip()
    if record_class != "乙类":
        return Comparison("prepay_ratio", VERDICT_UNKNOWN, "", "", f"NOT_APPLICABLE_{record_class}")
    param = ctx.coverage_param
    if param is None:
        return Comparison("prepay_ratio", VERDICT_UNKNOWN, "", "", "COVERAGE_PARAM_MISSING")
    slot_set = slots_for(ctx.pharmacist_turns, "prepay_ratio")
    if not slot_set:
        return Comparison("prepay_ratio", VERDICT_UNKNOWN, "", f"{param.pre_pay_ratio * 100:g}%", "NO_RATIO_SPOKEN")
    slot = slot_set.first
    assert slot is not None
    expected_pp = param.pre_pay_ratio * 100
    if abs(slot.value - expected_pp) > RATIO_TOLERANCE_PP:
        return Comparison(
            "prepay_ratio", VERDICT_CONFLICT,
            f"{slot.value:g}%", f"{expected_pp:g}%",
            f"比例与参数表冲突（{param.param_version}）", slot,
        )
    return Comparison(
        "prepay_ratio", VERDICT_HIT,
        f"{slot.value:g}%", f"{expected_pp:g}%",
        f"比例一致（{param.param_version}）", slot,
    )


_COMPARATORS = {
    "dose": compare_dose,
    "insurance_class": compare_insurance_class,
    "course": compare_course,
    "prepay_ratio": compare_prepay_ratio,
}


def anchor_for(evidence_text: str, turns: Sequence[Turn]) -> Optional[Turn]:
    """把原话锚到具体话轮：先精确包含，再按片段回退。"""
    if not evidence_text:
        return None
    for turn in turns:
        if evidence_text in turn.text:
            return turn
    fragment = evidence_text[:6]
    if fragment:
        for turn in turns:
            if fragment in turn.text:
                return turn
    return None


def conflict_reports(ctx: DispenseContext) -> List[ConflictReport]:
    """从判定结果里挑出冲突，补齐原话锚点与冲突双方的值。"""
    verdicts: List[ElementVerdict] = judge_dispense(ctx)
    reports: List[ConflictReport] = []
    for verdict in verdicts:
        if verdict.verdict != VERDICT_CONFLICT:
            continue
        turn = anchor_for(verdict.evidence_text, ctx.pharmacist_turns)
        comparator = _COMPARATORS.get(verdict.element_id)
        comparison = comparator(ctx) if comparator else None
        reports.append(
            ConflictReport(
                element_id=verdict.element_id,
                spoken=comparison.spoken if comparison else verdict.evidence_text,
                expected=comparison.expected if comparison else "",
                note=verdict.note,
                evidence_text=verdict.evidence_text,
                evidence_start_ms=verdict.evidence_start_ms,
                evidence_end_ms=verdict.evidence_end_ms,
                turn_id=turn.turn_id if turn else "",
            )
        )
    return reports


def assert_conflicts_anchored(reports: Sequence[ConflictReport]) -> None:
    """守卫：任何一条冲突没有原话锚点就拒绝出表。"""
    for report in reports:
        if not report.has_anchor:
            raise ConflictAnchorError(
                f"{report.element_id} 冲突缺原话锚点", element_id=report.element_id
            )
        if report.evidence_start_ms is None or report.evidence_end_ms is None:
            raise ConflictAnchorError(
                f"{report.element_id} 冲突缺秒级锚点", element_id=report.element_id
            )
