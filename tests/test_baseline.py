"""纯关键词表基线判定器的行为测试。

守的是「基线只做关键词命中」这条边界：它必须比本产品判定内核弱，
否则 reports/gold-matrix.md 里的对照就失去意义。
"""

from __future__ import annotations

from typing import Any, Dict

from pharmcounsel.baseline import BASELINE_SOURCE, baseline_judge, build_context_from_input
from pharmcounsel.models import (
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_MISS,
    VERDICT_UNKNOWN,
)
from pharmcounsel.verdict import judge_dispense

_CODE = "XJ0101AMXICJ025SH000123"


def _raw(text: str, **overrides: Any) -> Dict[str, Any]:
    raw: Dict[str, Any] = {
        "dispense_no": "FY-BASE-001",
        "drug_name": "阿莫西林胶囊",
        "drug_code": _CODE,
        "insurance_class": "乙类",
        "pharmacist_turns": [text] if text else [],
        "expectation": {
            "drug_code": _CODE,
            "daily_times": 3,
            "dose_value": 2,
            "dose_unit": "粒",
            "dose_tolerance": 0,
            "course_days": 3,
            "storage_points": ["阴凉干燥"],
        },
        "coverage_param": {"drug_code": _CODE, "pre_pay_ratio": 0.10, "param_version": "T"},
        "catalog_entry": {"drug_code": _CODE, "generic_name": "阿莫西林胶囊"},
        "same_class": [{"drug_code": _CODE + "-S", "generic_name": "头孢克肟"}],
    }
    raw.update(overrides)
    return raw


def _by_id(verdicts):
    return {verdict.element_id: verdict for verdict in verdicts}


def test_基线命中和漏项只由关键词决定():
    ctx = build_context_from_input(_raw("一天三次，每次两粒。"))
    base = _by_id(baseline_judge(ctx))
    assert base["dose"].verdict == VERDICT_HIT
    assert base["frequency"].verdict == VERDICT_HIT
    assert base["course"].verdict == VERDICT_MISS
    assert base["insurance_class"].verdict == VERDICT_MISS
    assert all(verdict.verdict in (VERDICT_HIT, VERDICT_MISS) for verdict in base.values())
    assert base["dose"].note.startswith("BASELINE_KEYWORD:")


def test_基线命中时保留原话秒数():
    raw = _raw("一天三次，每次两粒。")
    raw["pharmacist_turns"] = [{"speaker": "SPK0", "start": 1.0, "end": 2.5, "text": "每次两粒"}]
    ctx = build_context_from_input(raw)
    dose = _by_id(baseline_judge(ctx))["dose"]
    assert dose.verdict == VERDICT_HIT
    assert dose.evidence_start_ms == 1000
    assert dose.evidence_end_ms == 2500
    assert dose.evidence_text == "每次两粒"


def test_基线不做配置比对_剂量与配置冲突仍判命中():
    raw = _raw("每次两粒。", expectation={"drug_code": _CODE, "dose_value": 5, "dose_unit": "粒"})
    ctx = build_context_from_input(raw)
    assert _by_id(judge_dispense(ctx))["dose"].verdict == VERDICT_CONFLICT
    assert _by_id(baseline_judge(ctx))["dose"].verdict == VERDICT_HIT


def test_基线不做医保参数校验_参数缺失仍按关键词给结论():
    ctx = build_context_from_input(_raw("自己先付一成。", coverage_param=None))
    product = _by_id(judge_dispense(ctx))["prepay_ratio"]
    baseline = _by_id(baseline_judge(ctx))["prepay_ratio"]
    assert product.verdict == VERDICT_UNKNOWN, product.note
    assert product.note == "COVERAGE_PARAM_MISSING"
    assert baseline.verdict == VERDICT_HIT
    assert baseline.note.endswith("自己先付一成")


def test_基线无拒判能力_角色失败仍给七条确定结论():
    ctx = build_context_from_input(_raw("拿好，这是阿莫西林胶囊。", role_note="ASR_NO_SPEAKER"))
    product = judge_dispense(ctx)
    baseline = baseline_judge(ctx)
    assert all(verdict.verdict == VERDICT_UNKNOWN for verdict in product)
    assert len(baseline) == 7
    assert all(verdict.verdict in (VERDICT_HIT, VERDICT_MISS) for verdict in baseline)
    assert not any(verdict.verdict == VERDICT_UNKNOWN for verdict in baseline)


def test_基线不做目录对齐_点到同类药名但无同类词判漏项():
    ctx = build_context_from_input(_raw("头孢克肟这个也可以。"))
    assert _by_id(judge_dispense(ctx))["same_class"].verdict == VERDICT_HIT
    assert _by_id(baseline_judge(ctx))["same_class"].verdict == VERDICT_MISS


def test_build_context_from_input_识别秒单位与说话人():
    raw = _raw("")
    raw["asr_response"] = {
        "duration": 10.0,
        "segments": [
            {"start": 1.5, "end": 2.5, "text": "每次两粒", "speaker": "SPK0"},
            {"start": 3.0, "end": 4.0, "text": "一天几次？", "speaker": "SPK1"},
        ],
    }
    raw["pharmacist_spk"] = "SPK0"
    ctx = build_context_from_input(raw)
    assert [turn.start_ms for turn in ctx.pharmacist_turns] == [1500]
    assert [turn.start_ms for turn in ctx.patient_turns] == [3000]


def test_基线来源标记与内核来源不同():
    ctx = build_context_from_input(_raw("每次两粒。"))
    assert BASELINE_SOURCE == "baseline_keyword"
    assert {verdict.note.split(":")[0] for verdict in baseline_judge(ctx)} == {
        "BASELINE_KEYWORD_MISS",
        "BASELINE_KEYWORD",
    }
