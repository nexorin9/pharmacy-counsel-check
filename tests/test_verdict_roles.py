"""Task 29：说话人语义角色映射与人工改判留痕的行为断言。"""

from __future__ import annotations

from dataclasses import fields

import pytest

from pharmcounsel.models import ROLE_PATIENT, ROLE_PHARMACIST, ROLE_UNKNOWN, Turn
from pharmcounsel.verdict.roles import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    RoleOverrideRecord,
    apply_override_to_context,
    decide_roles,
    record_override,
    role_context_kwargs,
    role_note_for,
)
from pharmcounsel.verdict import DispenseContext
from pharmcounsel.models import DispenseRecord


def _turns(pharm_spk: str = "SPK0", patient_spk: str = "SPK1") -> list[Turn]:
    return [
        Turn(turn_id="t0", spk=pharm_spk, start_ms=0, end_ms=2000,
             text="这是您的药，每次两片，一天三次，注意医保乙类"),
        Turn(turn_id="t1", spk=patient_spk, start_ms=2100, end_ms=3500,
             text="多少钱？怎么吃？能报销吗？"),
    ]


def test_单一说话人判无法判定不默认整段药师():
    turns = [Turn(turn_id="t0", spk="SPK0", start_ms=0, end_ms=1000, text="每次两片")]
    decision = decide_roles(turns)
    assert decision.all_unknown
    assert decision.note == "SINGLE_SPEAKER"
    assert role_note_for(decision) == "SINGLE_SPEAKER"
    assert decision.pharmacist_side == []


def test_角色互换时按交互线索判定而不是按spk编号():
    normal = decide_roles(_turns())
    swapped = decide_roles(_turns(pharm_spk="SPK9", patient_spk="SPK2"))
    assert normal.roles == {"SPK0": ROLE_PHARMACIST, "SPK1": ROLE_PATIENT}
    assert swapped.roles == {"SPK9": ROLE_PHARMACIST, "SPK2": ROLE_PATIENT}
    assert normal.confidence >= DEFAULT_CONFIDENCE_THRESHOLD
    pharmacist, patient = role_context_kwargs(_turns(), normal)
    assert [turn.turn_id for turn in pharmacist] == ["t0"]
    assert [turn.turn_id for turn in patient] == ["t1"]


def test_模型不可达时退回确定性线索():
    def unreachable(turns):
        raise RuntimeError("model offline")

    decision = decide_roles(_turns(), model_hint=unreachable)
    assert decision.source == "rule"
    assert decision.roles == {"SPK0": ROLE_PHARMACIST, "SPK1": ROLE_PATIENT}
    assert role_note_for(decision) == "OK"


def test_模型置信度不足时降为未判定():
    def low_confidence(turns):
        return {"SPK0": ROLE_PHARMACIST, "SPK1": ROLE_PATIENT}, 0.2, "call-low"

    decision = decide_roles(_turns(), model_hint=low_confidence)
    assert decision.all_unknown
    assert decision.note == "MODEL_LOW_CONFIDENCE"
    assert decision.source == "model"
    assert role_note_for(decision) == "MODEL_LOW_CONFIDENCE"


def test_模型附带数值与资质字段一律丢弃():
    def noisy(turns):
        return (
            {
                "SPK0": ROLE_PHARMACIST, "SPK1": ROLE_PATIENT,
                "dose_value": 99.0, "prepay_ratio": 0.99, "qualification": "某某资格",
            },
            0.95,
            "call-noisy",
        )

    decision = decide_roles(_turns(), model_hint=noisy)
    assert set(decision.roles) == {"SPK0", "SPK1"}
    assert decision.source == "model"
    assert decision.model_call_id == "call-noisy"
    assert "资质" not in decision.note
    field_names = {item.name for item in fields(RoleOverrideRecord)}
    assert not any("qualification" in name or "资质" in name for name in field_names)


def test_人工改判返回留痕记录且不直接落库():
    decision = decide_roles(_turns())
    outcome = record_override(
        decision, spk="SPK0", to_role=ROLE_PATIENT, actor="药师甲",
        call_id="call-9", reason="现场核实说话人标签互换",
    )
    assert isinstance(outcome.record, RoleOverrideRecord)
    assert outcome.record.call_id == "call-9"
    assert outcome.record.actor == "药师甲"
    assert outcome.record.from_role == ROLE_PHARMACIST
    assert outcome.record.to_role == ROLE_PATIENT
    assert outcome.decision.source == "human"
    assert outcome.decision.roles["SPK0"] == ROLE_PATIENT

    ctx = DispenseContext(
        record=DispenseRecord(dispense_no="FY-ROLE", dispense_time="2026-11-20 09:00:00"),
        pharmacist_turns=_turns(), role_note="OK",
    )
    updated = apply_override_to_context(ctx, outcome.decision)
    assert updated.role_note == "OK"
    assert updated.pharmacist_turns == [] or all(
        turn.spk != "SPK0" for turn in updated.pharmacist_turns
    )
    assert ctx.role_note == "OK", "改判不修改原上下文"
