"""Task 28：语义槽抽取与冲突分支强化的行为断言。"""

from __future__ import annotations

import pytest

from pharmcounsel.models import (
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_UNKNOWN,
    CoverageParam,
    DispenseRecord,
    DrugExpectation,
    Turn,
)
from pharmcounsel.verdict import DispenseContext, judge_dispense
from pharmcounsel.verdict.slots import (
    ConflictAnchorError,
    ConflictReport,
    assert_conflicts_anchored,
    compare_course,
    compare_dose,
    compare_insurance_class,
    compare_prepay_ratio,
    conflict_reports,
    normalize_unit,
)


def _ctx(text: str, **kwargs: object) -> DispenseContext:
    record = DispenseRecord(
        dispense_no="FY-SLOT",
        drug_code="XJ0102KFXCPC025SH000456",
        drug_name="头孢呋辛酯片",
        insurance_class=str(kwargs.pop("insurance_class", "乙类")),
        window_id="W01",
        dispense_time="2026-11-20 09:00:00",
    )
    return DispenseContext(
        record=record,
        pharmacist_turns=[Turn(turn_id="s0", spk="SPK0", start_ms=1200, end_ms=3600, text=text)],
        role_note="OK",
        **kwargs,  # type: ignore[arg-type]
    )


def _dose_exp(value: float = 2.0, unit: str = "片", tolerance: float = 0.5) -> DrugExpectation:
    return DrugExpectation(
        drug_code="XJ0102KFXCPC025SH000456", dose_value=value,
        dose_unit=unit, dose_tolerance=tolerance,
    )


def test_剂量单位归一与容差内命中():
    assert normalize_unit("毫升") == normalize_unit("ml") == "ml"
    ctx = _ctx("每次两片", expectation=_dose_exp())
    result = compare_dose(ctx)
    assert result.verdict == VERDICT_HIT
    assert result.spoken == "2片" and result.expected == "2片"
    assert result.has_anchor


def test_容差外与剂量单位不符判冲突():
    ctx = _ctx("每次五片", expectation=_dose_exp())
    result = compare_dose(ctx)
    assert result.verdict == VERDICT_CONFLICT
    assert "±0.5" in result.note

    unit_ctx = _ctx("每次两毫升", expectation=_dose_exp())
    unit_result = compare_dose(unit_ctx)
    assert unit_result.verdict == VERDICT_CONFLICT
    assert unit_result.spoken == "2毫升" and unit_result.expected == "2片"
    assert "单位不符" in unit_result.note
    assert unit_result.has_anchor


def test_医保类别一致命中不一致冲突缺失未判定():
    hit = compare_insurance_class(_ctx("这是乙类药"))
    assert hit.verdict == VERDICT_HIT and hit.spoken == "乙类"

    conflict = compare_insurance_class(_ctx("这是甲类药"))
    assert conflict.verdict == VERDICT_CONFLICT
    assert conflict.spoken == "甲类" and conflict.expected == "乙类"
    assert conflict.has_anchor

    missing = compare_insurance_class(_ctx("拿好，慢走"))
    assert missing.verdict == VERDICT_UNKNOWN
    assert missing.note == "NO_CLASS_WORD"


def test_疗程冲突与无配置恒未判定():
    exp = DrugExpectation(drug_code="XJ0102KFXCPC025SH000456", course_days=7)
    conflict = compare_course(_ctx("吃三天", expectation=exp))
    assert conflict.verdict == VERDICT_CONFLICT
    assert conflict.spoken == "3天" and conflict.expected == "7天"

    no_config = _ctx("吃三天")
    assert compare_course(no_config).verdict == VERDICT_UNKNOWN
    assert compare_dose(no_config).verdict == VERDICT_UNKNOWN
    storage = next(v for v in judge_dispense(no_config) if v.element_id == "storage")
    assert storage.verdict == VERDICT_UNKNOWN


def test_比例只认参数表_参数缺失恒未判定():
    ctx = _ctx("自己先付三成")
    assert compare_prepay_ratio(ctx).verdict == VERDICT_UNKNOWN
    ctx.coverage_param = CoverageParam(
        drug_code=ctx.record.drug_code, pre_pay_ratio=0.10, param_version="2026-Q3"
    )
    conflict = compare_prepay_ratio(ctx)
    assert conflict.verdict == VERDICT_CONFLICT
    assert conflict.spoken == "30%" and conflict.expected == "10%"


def test_每条冲突带原话锚点与冲突双方值():
    ctx = _ctx("每次两毫升", expectation=_dose_exp(unit="片"))
    reports = conflict_reports(ctx)
    assert reports, "剂量单位不符应产生冲突"
    assert_conflicts_anchored(reports)
    report = reports[0]
    assert report.element_id == "dose"
    assert report.turn_id == "s0"
    assert report.evidence_start_ms == 1200 and report.evidence_end_ms == 3600
    assert report.spoken == "2毫升" and report.expected == "2片"
    assert report.evidence_text in ctx.pharmacist_turns[0].text

    broken = ConflictReport(
        element_id="dose", spoken="2毫升", expected="2片", note="x",
        evidence_text="", evidence_start_ms=None, evidence_end_ms=None,
    )
    with pytest.raises(ConflictAnchorError):
        assert_conflicts_anchored([broken])
