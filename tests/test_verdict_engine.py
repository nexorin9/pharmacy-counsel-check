"""Task 27：四值互斥完备判定引擎守卫的行为断言。"""

from __future__ import annotations

import pytest

from pharmcounsel.models import (
    VERDICT_CONFLICT,
    VERDICT_HIT,
    VERDICT_MISS,
    VERDICT_UNKNOWN,
    CoverageParam,
    DispenseRecord,
    ElementVerdict,
    Turn,
)
from pharmcounsel.verdict import DispenseContext
from pharmcounsel.verdict.engine import (
    VerdictInvariantError,
    assert_complete,
    assert_exclusive,
    enforce_confidence_floor,
    guard_batch,
    judge_guarded,
    summarize_exclusive,
    verdict_of,
)


def _copy(v: ElementVerdict, **changes: object) -> ElementVerdict:
    return v.model_copy(update=changes)


def _record(no: str) -> DispenseRecord:
    return DispenseRecord(
        dispense_no=no,
        drug_code="XJ0102KFXCPC025SH000456",
        drug_name="头孢呋辛酯片",
        insurance_class="乙类",
        window_id="W01",
        dispense_time="2026-11-20 09:00:00",
    )


def _turn(text: str) -> Turn:
    return Turn(turn_id="t0", spk="SPK0", start_ms=0, end_ms=1000, text=text)


def _param(ratio: float = 0.10) -> CoverageParam:
    return CoverageParam(
        drug_code="XJ0102KFXCPC025SH000456", pre_pay_ratio=ratio, param_version="2026-Q3"
    )


def _four_contexts():
    """四类输入各一笔：hit / miss / unknown / conflict。"""
    return [
        DispenseContext(
            record=_record("HIT"),
            coverage_param=_param(),
            pharmacist_turns=[_turn("自己先付一成")],
            role_note="OK",
        ),
        DispenseContext(
            record=_record("MISS"),
            coverage_param=_param(),
            pharmacist_turns=[_turn("拿好，慢走")],
            role_note="OK",
        ),
        DispenseContext(
            record=_record("UNKNOWN"),
            pharmacist_turns=[_turn("这个药是自费")],
            role_note="OK",
        ),
        DispenseContext(
            record=_record("CONFLICT"),
            coverage_param=_param(),
            pharmacist_turns=[_turn("自己先付三成")],
            role_note="OK",
        ),
    ]


def test_四值各至少一例且互斥完备():
    result = guard_batch(_four_contexts())
    mapping = {
        "HIT": VERDICT_HIT,
        "MISS": VERDICT_MISS,
        "UNKNOWN": VERDICT_UNKNOWN,
        "CONFLICT": VERDICT_CONFLICT,
    }
    for dispense_no, expected in mapping.items():
        verdict = verdict_of(result, dispense_no, "prepay_ratio")
        assert verdict is not None
        assert verdict.verdict == expected, f"{dispense_no} 期望 {expected}，实际 {verdict.verdict}"
    assert {v.verdict for v in result.verdicts} == set(mapping.values())
    for value in mapping.values():
        assert result.summary[value] >= 1
    assert result.summary["total"] == sum(result.summary[v] for v in mapping.values())
    assert result.summary["unknown_not_counted_as_miss"] == 1
    assert result.downgraded == []


def test_同一要素同一时刻只有一个值_非法输入被拒():
    result = judge_guarded(_four_contexts()[0])
    good = result.verdicts[0]
    with pytest.raises(VerdictInvariantError):
        assert_exclusive([good, _copy(good)])
    with pytest.raises(VerdictInvariantError):
        assert_exclusive([_copy(good, verdict="maybe")])
    with pytest.raises(VerdictInvariantError):
        summarize_exclusive([_copy(good, verdict="hit-manual")])
    with pytest.raises(VerdictInvariantError):
        assert_complete(result.verdicts[:-1])


def test_低置信降级为未判定且清掉原话():
    result = judge_guarded(_four_contexts()[0])
    hit = verdict_of(result, "HIT", "prepay_ratio")
    assert hit is not None and hit.verdict == VERDICT_HIT
    weak = _copy(hit, confidence=0.1, evidence_text="自己先付一成")
    downgraded = enforce_confidence_floor([weak])
    assert weak.verdict == VERDICT_UNKNOWN
    assert weak.confidence == 0.0
    assert weak.evidence_text == ""
    assert "LOW_CONFIDENCE" in weak.note
    assert len(downgraded) == 1


def test_统计口径未判定单独成列不计漏项():
    base = judge_guarded(_four_contexts()[3]).verdicts  # 含冲突，无适用未判定
    before = summarize_exclusive(base)
    extra = _copy(base[0], dispense_no="EXTRA", verdict=VERDICT_UNKNOWN)
    after = summarize_exclusive([*base, extra])
    assert after[VERDICT_MISS] == before[VERDICT_MISS]
    assert after[VERDICT_UNKNOWN] == before[VERDICT_UNKNOWN] + 1
    assert after["total"] == before["total"] + 1


def test_角色不可用时全笔未判定且不阻断其他笔():
    ctx = _four_contexts()[0]
    ctx.role_note = "SINGLE_SPEAKER"
    result = judge_guarded(ctx)
    assert all(v.verdict == VERDICT_UNKNOWN for v in result.verdicts)
    assert result.summary[VERDICT_HIT] == 0
    assert result.summary["writeback_ready"] == 0
