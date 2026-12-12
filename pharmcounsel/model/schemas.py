"""模型网关的结构化请求与响应 schema。

三件事（语义角色 / 要素抽取 / 药名候选）各有固定的输入输出形状，
全部用 pydantic v2 定义：响应不满足 schema 即判 ModelUnparsable，
不静默修补、不猜字段。

两条硬边界写在本模块的形状里：
1. schema 里**没有任何业务数值槽**（剂量值、先行自付比例等）。模型只回
   「要素 id + 证据句 + 置信度」，数值一律由确定性规则从话轮里抽。
2. 兜底结果用独立的 FallbackElementVerdict：verdict 恒为 unknown，
   命中只记候选证据（candidate_hit=True），绝不输出漏项或坐实命中。
"""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..models import ROLE_PATIENT, ROLE_PHARMACIST, ROLE_UNKNOWN, VERDICT_UNKNOWN

#: 结果来源：模型辅助 / 确定性规则
SOURCE_AI = "ai"
SOURCE_RULE = "rule"

#: 兜底置信度上限：规则命中只作「低置信·待人工复核」，不做高置信判定
FALLBACK_CONFIDENCE = 0.35

#: 三件语义角色取值（药师侧 / 患者侧 / 无法判定）
ROLE_VALUES = (ROLE_PHARMACIST, ROLE_PATIENT, ROLE_UNKNOWN)


class StrictModel(BaseModel):
    """禁止额外字段：模型多塞一个数值槽也会触发 schema 失败，不被静默忽略。"""

    model_config = ConfigDict(extra="forbid")


def _check_confidence(value: float) -> float:
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"置信度必须落在 [0, 1]：{value!r}")
    return number


# ---------------------------------------------------------------------------
# 通用话轮（请求侧的最小形状，不把秒数以外的业务字段送给模型）
# ---------------------------------------------------------------------------


class SpeechTurn(StrictModel):
    """送给模型的一句话轮：只带匿名 spk、文本与 turn_id。"""

    turn_id: str
    spk: str
    text: str


# ---------------------------------------------------------------------------
# 第一件：匿名 spk → 药师侧 / 患者侧 / 无法判定
# ---------------------------------------------------------------------------


class RoleClassifyRequest(StrictModel):
    turns: List[SpeechTurn] = Field(default_factory=list)


class RoleAssignment(StrictModel):
    """一个匿名 spk 的语义角色归属。"""

    spk: str
    role: str = ROLE_UNKNOWN
    confidence: float = 0.0
    evidence: str = ""
    source: str = SOURCE_AI
    note: str = ""

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str) -> str:
        if value not in ROLE_VALUES:
            raise ValueError(f"角色只能是三值之一：{ROLE_VALUES}，收到 {value!r}")
        return value

    @field_validator("confidence")
    @classmethod
    def _check_confidence(cls, value: float) -> float:
        return _check_confidence(value)


class RoleClassifyResponse(StrictModel):
    assignments: List[RoleAssignment] = Field(default_factory=list)
    reason: str = ""
    source: str = SOURCE_AI


# ---------------------------------------------------------------------------
# 第二件：口语改述 → 要素 id（只回证据句与置信度，不回任何业务数值）
# ---------------------------------------------------------------------------


class ElementExtractRequest(StrictModel):
    turns: List[SpeechTurn] = Field(default_factory=list)
    element_ids: List[str] = Field(default_factory=list)
    drug_name: str = ""


class ElementHit(StrictModel):
    """一个要素的口语证据。刻意不设 value/ratio/number 字段：模型不给数值。"""

    element_id: str
    evidence_text: str = ""
    confidence: float = 0.0
    turn_id: str = ""
    source: str = SOURCE_AI
    note: str = ""

    @field_validator("confidence")
    @classmethod
    def _check_confidence(cls, value: float) -> float:
        return _check_confidence(value)


class ElementExtractResponse(StrictModel):
    items: List[ElementHit] = Field(default_factory=list)
    source: str = SOURCE_AI


# ---------------------------------------------------------------------------
# 第三件：药名别名 → 目录候选 drug_code
# ---------------------------------------------------------------------------


class CatalogHint(StrictModel):
    """送给模型的目录候选：院内码 + 可比对的名字集合。"""

    drug_code: str
    names: List[str] = Field(default_factory=list)


class DrugCandidateRequest(StrictModel):
    names: List[str] = Field(default_factory=list)
    catalog: List[CatalogHint] = Field(default_factory=list)


class DrugCandidate(StrictModel):
    """一个目录候选。置信度是「这条候选可信吗」，不是任何医保/剂量数值。"""

    drug_code: str
    confidence: float = 0.0
    matched_name: str = ""
    source: str = SOURCE_AI
    note: str = ""

    @field_validator("confidence")
    @classmethod
    def _check_confidence(cls, value: float) -> float:
        return _check_confidence(value)


class DrugCandidateResponse(StrictModel):
    candidates: List[DrugCandidate] = Field(default_factory=list)
    source: str = SOURCE_AI


# ---------------------------------------------------------------------------
# 兜底专用：只输出候选证据与未判定，绝不输出漏项
# ---------------------------------------------------------------------------


class FallbackElementVerdict(StrictModel):
    """确定性兜底的一条要素结果。

    ``verdict`` 恒为 ``unknown``：关键词命中只记为候选证据
    （``candidate_hit=True`` + 低置信 + 待人工复核），未命中也仍是
    ``unknown``。兜底永远不判漏项，也永远不坐实命中——两者都不能越过
    药师逐条确认这一步。
    """

    element_id: str
    verdict: str = VERDICT_UNKNOWN
    candidate_hit: bool = False
    evidence_text: str = ""
    evidence_start_ms: Optional[int] = None
    evidence_end_ms: Optional[int] = None
    confidence: float = 0.0
    source: str = SOURCE_RULE
    note: str = ""
    applicable: bool = True
