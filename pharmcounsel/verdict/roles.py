"""匿名 spk → 药师侧 / 患者侧的语义角色映射。

只判「哪一侧是药师」，不判说话人执业资质或身份。模型辅助是可选加速档：
模型不可达、响应不合法或置信度低于阈值时，一律退回确定性线索；
仍然判不准就整笔 unknown，绝不退化成「整段当药师说话」。

人工改判只返回留痕记录，不写冻结的 state.py —— 由上层落库。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ..models import ROLE_PATIENT, ROLE_PHARMACIST, ROLE_UNKNOWN, Turn
from ..role import attribute_roles, split_by_role
from . import DispenseContext

#: 低于该阈值即降为未判定
DEFAULT_CONFIDENCE_THRESHOLD = 0.6

_ALLOWED_ROLES = frozenset({ROLE_PHARMACIST, ROLE_PATIENT, ROLE_UNKNOWN})

#: 模型辅助入口：(turns) -> (spk→角色, 置信度, 说明)
ModelRoleHint = Callable[[Sequence[Turn]], Tuple[Dict[str, str], float, str]]


@dataclass
class RoleDecision:
    """一次角色判定的结果。"""

    roles: Dict[str, str] = field(default_factory=dict)
    confidence: float = 0.0
    source: str = "rule"
    note: str = "OK"
    model_call_id: str = ""

    @property
    def all_unknown(self) -> bool:
        return not self.roles or all(role == ROLE_UNKNOWN for role in self.roles.values())

    @property
    def pharmacist_side(self) -> List[str]:
        return sorted(spk for spk, role in self.roles.items() if role == ROLE_PHARMACIST)


@dataclass(frozen=True)
class RoleOverrideRecord:
    """人工改判留痕，交给上层落库；本模块不碰状态库。"""

    call_id: str
    spk: str
    from_role: str
    to_role: str
    actor: str
    reason: str = ""
    created_at: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True)
class OverrideOutcome:
    """人工改判的返回值：新判定 + 留痕记录。"""

    decision: RoleDecision
    record: RoleOverrideRecord


def _unknown_decision(speakers: Sequence[str], note: str, confidence: float = 0.0,
                      source: str = "rule", call_id: str = "") -> RoleDecision:
    return RoleDecision(
        roles={spk: ROLE_UNKNOWN for spk in speakers},
        confidence=confidence,
        source=source,
        note=note,
        model_call_id=call_id,
    )


def _sanitize_model_hint(hint: object, speakers: Sequence[str]) -> Optional[Tuple[Dict[str, str], float]]:
    """只收角色字符串与置信度；模型给的数值/资质字段一律丢弃。"""
    if not isinstance(hint, tuple) or len(hint) < 2:
        return None
    raw_roles, raw_confidence = hint[0], hint[1]
    if not isinstance(raw_roles, dict) or not isinstance(raw_confidence, (int, float)):
        return None
    roles: Dict[str, str] = {}
    for spk in speakers:
        role = raw_roles.get(spk)
        if role not in _ALLOWED_ROLES:
            return None
        roles[spk] = role
    # 只保留四个允许的角色值，模型附带的 dose_value/ratio/qualification 等字段不进业务层
    return roles, float(raw_confidence)


def decide_roles(
    turns: Sequence[Turn],
    model_hint: Optional[ModelRoleHint] = None,
    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> RoleDecision:
    """先试模型，失败/低置信退回确定性线索；仍判不准就全 unknown。"""
    speakers = sorted({turn.spk for turn in turns if turn.spk})
    if not speakers:
        return _unknown_decision([], "ASR_NO_SPEAKER")

    if model_hint is not None:
        try:
            raw = model_hint(list(turns))
            sanitized = _sanitize_model_hint(raw, speakers)
            if sanitized is not None:
                roles, confidence = sanitized
                if confidence >= threshold and not all(r == ROLE_UNKNOWN for r in roles.values()):
                    return RoleDecision(
                        roles=roles, confidence=round(confidence, 3), source="model",
                        note="OK", model_call_id=str(raw[2]) if len(raw) > 2 else "",
                    )
                return _unknown_decision(speakers, "MODEL_LOW_CONFIDENCE", confidence, "model")
        except Exception:
            pass  # 模型不可达 ⇒ 退回确定性线索，不猜

    roles, confidence, note = attribute_roles(list(turns))
    if confidence < threshold or note != "OK":
        return _unknown_decision(speakers, note or "LOW_CONFIDENCE", confidence, "rule")
    return RoleDecision(roles=roles, confidence=confidence, source="rule", note="OK")


def role_note_for(decision: RoleDecision, threshold: float = DEFAULT_CONFIDENCE_THRESHOLD) -> str:
    """喂给 DispenseContext.role_note 的值：OK 才放行判定。"""
    if decision.all_unknown or decision.confidence < threshold:
        return decision.note or "ROLE_UNKNOWN"
    return "OK"


def role_context_kwargs(turns: Sequence[Turn], decision: RoleDecision) -> Tuple[List[Turn], List[Turn]]:
    """按判定切出药师侧 / 患者侧话轮（复制话轮，不改入参）。"""
    copied = [turn.model_copy(update={"role": decision.roles.get(turn.spk, ROLE_UNKNOWN)}) for turn in turns]
    return split_by_role(copied)


def record_override(
    decision: RoleDecision,
    spk: str,
    to_role: str,
    actor: str,
    call_id: str = "",
    reason: str = "",
) -> OverrideOutcome:
    """人工改判入口：返回新判定与留痕记录，供上层落库。"""
    if to_role not in _ALLOWED_ROLES:
        raise ValueError(f"非法角色：{to_role}")
    from_role = decision.roles.get(spk, ROLE_UNKNOWN)
    new_roles = dict(decision.roles)
    new_roles[spk] = to_role
    new_decision = RoleDecision(
        roles=new_roles,
        confidence=1.0,
        source="human",
        note=f"HUMAN_OVERRIDE:{spk}->{to_role}",
        model_call_id=decision.model_call_id,
    )
    record = RoleOverrideRecord(
        call_id=call_id,
        spk=spk,
        from_role=from_role,
        to_role=to_role,
        actor=actor,
        reason=reason,
    )
    return OverrideOutcome(decision=new_decision, record=record)


def apply_override_to_context(ctx: DispenseContext, decision: RoleDecision) -> DispenseContext:
    """把角色判定装进判定上下文（新建 ctx，不改原对象）。"""
    pharmacist, patient = role_context_kwargs(
        [*ctx.pharmacist_turns, *ctx.patient_turns], decision
    )
    return DispenseContext(
        record=ctx.record,
        catalog_entry=ctx.catalog_entry,
        same_class=list(ctx.same_class),
        expectation=ctx.expectation,
        coverage_param=ctx.coverage_param,
        pharmacist_turns=pharmacist,
        patient_turns=patient,
        role_note=role_note_for(decision),
        role_confidence=decision.confidence,
    )
