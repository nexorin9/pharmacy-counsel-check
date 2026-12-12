"""药品实体对齐与医保 23 位编码校验。

药名 → drug_code 是判定前置：目录别名 / 通用名 / 商品名 / 院内码比对；
唯一候选自动绑定，多候选（同一通用名多规格）拒绝自动绑定并转人工选规格，
不猜。医保编码按 ``domain/dictionaries/医保编码规则_ICD与药品.md``
（医保发〔2019〕55号，西药 23 位 6 部分）做结构校验，报错定位到具体位。

ASR 热词不能替代权威目录绑定 —— 目录取不到就判未绑定，不靠热词猜。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from ..align import align_catalog, same_class_candidates
from ..models import CatalogEntry
from .dsl import BASIS_CODE_DRUG

MED_CODE_LENGTH = 23

#: 23 位 6 部分。字典第 4 节明确给出前 3 段（1 + 5 + 4 位），
#: 后 3 段原文标「见原文规则」，其长度按 23 位总额与公开编码实例校准。
MED_CODE_SEGMENTS: Tuple[Tuple[int, int, str], ...] = (
    (1, 1, "药品识别码"),
    (2, 6, "药品类别码"),
    (7, 10, "药品名称码"),
    (11, 13, "剂型码"),
    (14, 18, "规格包装码"),
    (19, 23, "企业码"),
)

_ALLOWED_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


@dataclass(frozen=True)
class CodeIssue:
    """一处编码缺陷，position 从 1 开始，便于直接定位到具体位。"""

    position: int
    segment: str
    reason: str
    char: str = ""


@dataclass(frozen=True)
class CodeValidation:
    """编码校验结果。"""

    code: str
    valid: bool
    issues: Tuple[CodeIssue, ...] = ()
    segments: Dict[str, str] = field(default_factory=dict)

    @property
    def first_issue(self) -> Optional[CodeIssue]:
        return self.issues[0] if self.issues else None


def _segment_name(position: int) -> str:
    for start, end, name in MED_CODE_SEGMENTS:
        if start <= position <= end:
            return name
    return "编码尾部"


def validate_med_code(code: str) -> CodeValidation:
    """校验位数、结构与非法字符；每条错误都带 1-based 位号。"""
    raw = (code or "").strip()
    issues: List[CodeIssue] = []
    if not raw:
        return CodeValidation(code=raw, valid=False, issues=(CodeIssue(1, "药品识别码", "编码为空"),))

    if len(raw) != MED_CODE_LENGTH:
        issues.append(
            CodeIssue(
                position=min(len(raw) + 1, MED_CODE_LENGTH + 1),
                segment="整体",
                reason=f"位数应为 {MED_CODE_LENGTH} 位，实际 {len(raw)} 位",
                char="",
            )
        )

    for index, char in enumerate(raw):
        if char not in _ALLOWED_CHARS:
            issues.append(
                CodeIssue(
                    position=index + 1,
                    segment=_segment_name(index + 1),
                    reason=f"非法字符「{char}」，只允许大写字母与数字",
                    char=char,
                )
            )

    if raw[0] != "X":
        issues.append(CodeIssue(1, "药品识别码", "药品识别码应为大写字母 X", raw[0]))
    if len(raw) >= 2 and not raw[1].isalpha():
        issues.append(CodeIssue(2, "药品类别码", "药品类别码首位应为大写字母", raw[1]))
    if len(raw) >= 10:
        name_code = raw[6:10]
        for offset, char in enumerate(name_code):
            if not char.isalpha():
                issues.append(
                    CodeIssue(7 + offset, "药品名称码", "药品名称码应为大写字母", char)
                )

    segments = {
        name: raw[start - 1:end]
        for start, end, name in MED_CODE_SEGMENTS
        if len(raw) >= end
    }
    return CodeValidation(code=raw, valid=not issues, issues=tuple(issues), segments=segments)


@dataclass
class DrugBinding:
    """药名对齐结果。未绑定时绝不猜规格。"""

    entry: Optional[CatalogEntry] = None
    reason: str = "OK"
    candidates: List[CatalogEntry] = field(default_factory=list)
    code_validation: Optional[CodeValidation] = None

    @property
    def bound(self) -> bool:
        return self.entry is not None

    @property
    def needs_human_choice(self) -> bool:
        return not self.bound and len(self.candidates) > 1


def bind_drug(
    drug_name: str,
    drug_code: str,
    catalog: Sequence[CatalogEntry],
    validate_code: bool = True,
) -> DrugBinding:
    """唯一候选自动绑定；多候选拒歧义；目录不可得则未绑定。"""
    validation = validate_med_code(drug_code) if drug_code and validate_code else None
    if validation is not None and not validation.valid:
        return DrugBinding(reason="MED_CODE_INVALID", code_validation=validation)

    result = align_catalog(drug_name, drug_code, catalog)
    if result.entry is not None:
        return DrugBinding(entry=result.entry, reason=result.reason, code_validation=validation)
    if result.reason == "CATALOG_UNAVAILABLE":
        return DrugBinding(reason="CATALOG_UNAVAILABLE", code_validation=validation)
    if result.candidates:
        return DrugBinding(
            reason="AMBIGUOUS_MULTI_CANDIDATE", candidates=result.candidates,
            code_validation=validation,
        )
    return DrugBinding(reason="UNBOUND", code_validation=validation)


def binding_gate(binding: DrugBinding) -> str:
    """把绑定结果转成判定前置说明：OK 才允许进入要素判定。"""
    if binding.bound:
        return "OK"
    if binding.needs_human_choice:
        return "AMBIGUOUS_MULTI_CANDIDATE"
    return binding.reason or "UNBOUND"


def same_class_for(binding: DrugBinding, catalog: Sequence[CatalogEntry]) -> List[CatalogEntry]:
    """同类条目只从权威目录取，未绑定时返回空（判未判定，不猜）。"""
    if not binding.bound:
        return []
    return same_class_candidates(binding.entry, catalog)


BASIS = BASIS_CODE_DRUG.label()
