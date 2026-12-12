"""要素清单 DSL（机器可读版）与条款依据表。

把 ``spec.md`` §3 的 7 项规则表落成可直接消费的数据结构：
``element_id`` / 语义槽 / 容差 / 判定算子 / 依据引用 / 置信度下限 / 可判定性。

三条纪律：
1. 依据逐条写「文件路径 + 文号 + 条款号」，并标注该条款本身能否机器判定；
2. 无明文依据的细化项（容差取值、储存要点、说明书一致性校验等）一律标
   「经验推断 · 待接入」进待确认清单，不混进硬规则；
3. 医保口径只认参数表，DSL 里只描述「数值必须等于参数表」这一算子，
   不给任何硬编码比例。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..elements import (
    BASIS_CODE,
    BASIS_NHSA,
    BASIS_RX,
    REF_NHSA_ART24,
    REF_NHSA_ART25,
    REF_RX_ART31,
    REF_RX_ART33,
    REF_RX_ART41,
    ELEMENTS,
)

#: 经验推断项的统一标记（不得改写为别的说法）
EXPERIENCE_PENDING = "经验推断 · 待接入"

DOC_NO_RX = "卫生部令第53号"
DOC_NO_NHSA = "国家医疗保障局令第1号"
DOC_NO_CODE = "医保发〔2019〕55号"


@dataclass(frozen=True)
class BasisRef:
    """一条可溯源的判定依据。"""

    path: str
    doc_no: str
    clause: str
    determinable: bool
    quote: str = ""
    note: str = ""

    def label(self) -> str:
        return f"{self.path} · {self.doc_no} · {self.clause}"


@dataclass(frozen=True)
class SemanticSlot:
    """一个语义槽定义：从哪里取什么值，用什么算子判定。"""

    slot_id: str
    definition: str
    operator: str
    required: bool = True
    note: str = ""


@dataclass(frozen=True)
class Tolerance:
    """容差定义。数值缺省走保守口径；来源必须写清。"""

    value: float
    source: str
    note: str = ""


@dataclass(frozen=True)
class ElementRule:
    """一项要素的机器可读定义。"""

    element_id: str
    name: str
    slots: Tuple[SemanticSlot, ...]
    tolerance: Tolerance
    operator: str
    basis: Tuple[BasisRef, ...]
    confidence_floor: float
    determinable: bool
    note: str = ""

    @property
    def basis_labels(self) -> Tuple[str, ...]:
        return tuple(item.label() for item in self.basis)


@dataclass(frozen=True)
class PendingItem:
    """无明文依据 / 需外生数据的待确认项。"""

    item_id: str
    element_id: str
    missing: str
    label: str = EXPERIENCE_PENDING


# ---------------------------------------------------------------------------
# 依据表
# ---------------------------------------------------------------------------

BASIS_RX_ART31 = BasisRef(
    path=BASIS_RX,
    doc_no=DOC_NO_RX,
    clause="第三十一条",
    determinable=False,
    quote="负责处方审核、评估、核对、发药以及安全用药指导",
    note="辅助规则 A：只用于「哪一侧是药师」，条款本身不判执业资质，也不是要素。",
)
BASIS_RX_ART33 = BasisRef(
    path=BASIS_RX,
    doc_no=DOC_NO_RX,
    clause="第三十三条",
    determinable=False,
    quote="向患者交付药品时，按照药品说明书或者处方用法，进行用药交待与指导，"
          "包括每种药品的用法、用量、注意事项等",
    note="规定义务而非机器可判定阈值；具体阈值须院内品种配置。",
)
BASIS_RX_ART41 = BasisRef(
    path=BASIS_RX,
    doc_no=DOC_NO_RX,
    clause="第四十一条",
    determinable=False,
    quote="医疗机构应当将本机构基本用药供应目录内同类药品相关信息告知患者",
    note="同类条目须对齐院内目录，条款本身不给出候选集。",
)
BASIS_NHSA_ART24 = BasisRef(
    path=BASIS_NHSA,
    doc_no=DOC_NO_NHSA,
    clause="第二十四条",
    determinable=True,
    quote="国家《药品目录》中的西药和中成药分为「甲类药品」和「乙类药品」",
    note="类别词可机器判定，须与本笔 insurance_class 一致。",
)
BASIS_NHSA_ART25 = BasisRef(
    path=BASIS_NHSA,
    doc_no=DOC_NO_NHSA,
    clause="第二十五条",
    determinable=True,
    quote="使用「乙类药品」……先由参保人自付一定比例后……比例由省级或统筹地区"
          "医疗保障行政部门确定",
    note="规则可判定，但比例数值只能取医保参数表，资产层无该表。",
)
BASIS_CODE_DRUG = BasisRef(
    path=BASIS_CODE,
    doc_no=DOC_NO_CODE,
    clause="第 4 节 西药编码（23 位，6 部分）",
    determinable=True,
    quote="药品识别码 1 位 + 药品类别码 5 位 + 药品名称码 4 位 + 剂型码 + "
          "规格包装码 + 企业码",
    note="辅助规则 B：药名对齐与编码结构校验前置，不是要素。",
)

#: 依据键 → 依据引用。测试据此逐条核对文件、文号与条款号。
BASIS_REFS: Dict[str, BasisRef] = {
    "RX_ART31": BASIS_RX_ART31,
    "RX_ART33": BASIS_RX_ART33,
    "RX_ART41": BASIS_RX_ART41,
    "NHSA_ART24": BASIS_NHSA_ART24,
    "NHSA_ART25": BASIS_NHSA_ART25,
    "CODE_DRUG": BASIS_CODE_DRUG,
}

# 既有 elements.py 里的引用串，保留为交叉核对锚点（不允许两处条款漂移）
_ELEMENT_REF_BY_ID = {
    "dose": REF_RX_ART33,
    "frequency": REF_RX_ART33,
    "course": REF_RX_ART33,
    "storage": REF_RX_ART33,
    "same_class": REF_RX_ART41,
    "insurance_class": REF_NHSA_ART24,
    "prepay_ratio": REF_NHSA_ART25,
}


# ---------------------------------------------------------------------------
# 要素 DSL
# ---------------------------------------------------------------------------

def _rules() -> Tuple[ElementRule, ...]:
    """从既有 ELEMENTS 逐项生成 DSL，保证 element_id 是唯一绑定键。"""
    by_id = {spec.element_id: spec for spec in ELEMENTS}
    common = (
        SemanticSlot("pharmacist_side", "只取药师侧话轮，患者提问不构成交代", "话轮角色过滤"),
    )

    def rule(
        element_id: str,
        slots: Sequence[SemanticSlot],
        tolerance: Tolerance,
        basis: Tuple[BasisRef, ...],
        confidence_floor: float,
        determinable: bool = True,
        note: str = "",
    ) -> ElementRule:
        spec = by_id[element_id]
        return ElementRule(
            element_id=element_id,
            name=spec.name,
            slots=common + tuple(slots),
            tolerance=tolerance,
            operator=spec.operator,
            basis=basis,
            confidence_floor=confidence_floor,
            determinable=determinable,
            note=note,
        )

    return (
        rule(
            "dose",
            (
                SemanticSlot("dose_value", "每次几片/几粒/几毫升的数值槽", "cn_number 解析数值"),
                SemanticSlot("dose_unit", "剂量单位槽（片/粒/毫升/mg 等）", "单位归一后与院内配置比对"),
            ),
            Tolerance(
                value=0.0,
                source="院内配置 DrugExpectation.dose_tolerance",
                note=f"容差取值标「{EXPERIENCE_PENDING}」；院内未配时取 0 走保守口径。",
            ),
            (BASIS_RX_ART33,),
            0.75,
            note=f"与说明书的一致性校验标「{EXPERIENCE_PENDING}」，不进硬规则。",
        ),
        rule(
            "frequency",
            (SemanticSlot("daily_times", "每日/一天几次的数值槽", "整数比对院内配置"),),
            Tolerance(0.0, "无需容差：次数为整数"),
            (BASIS_RX_ART33,),
            0.75,
        ),
        rule(
            "course",
            (
                SemanticSlot("course_days", "吃/服几天的疗程天数槽", "整数比对院内配置"),
                SemanticSlot("course_long_term", "长期服用 / 按医嘱等语义槽", "长期标记比对院内配置"),
            ),
            Tolerance(0.0, "无需容差：天数为整数"),
            (BASIS_RX_ART33,),
            0.75,
        ),
        rule(
            "storage",
            (SemanticSlot("storage_points", "阴凉干燥/避光/冷藏等储存要点语义槽", "院内要点集语义覆盖"),),
            Tolerance(0.0, "要点集：覆盖或缺失，无数值容差"),
            (BASIS_RX_ART33,),
            0.75,
            note="院内无该品种配置 ⇒ 恒 unknown，不判 hit 也不判 miss。",
        ),
        rule(
            "same_class",
            (SemanticSlot("same_class_hint", "同类/替代/其他牌子等提示语义", "语义命中且对齐目录同类条目"),),
            Tolerance(0.0, "无数值容差"),
            (BASIS_RX_ART41,),
            0.8,
            note="目录无同类条目 ⇒ 不适用（applicable=False），不计漏项。",
        ),
        rule(
            "insurance_class",
            (SemanticSlot("insurance_class_word", "甲类/乙类/自费/医保不报/自己掏等类别词", "归一后与本笔类别比对"),),
            Tolerance(0.0, "类别为枚举，无容差"),
            (BASIS_NHSA_ART24,),
            0.8,
        ),
        rule(
            "prepay_ratio",
            (SemanticSlot("prepay_ratio_value", "一成/10%/百分之十等比例槽", "数值必须等于医保参数表；模型数值一律丢弃"),),
            Tolerance(
                value=0.5,
                source=f"{EXPERIENCE_PENDING}（RATIO_TOLERANCE_PP，百分点）",
                note="比例为百分点容差，仅用于口语四舍五入；参数缺失 ⇒ unknown 且阻断写回。",
            ),
            (BASIS_NHSA_ART25,),
            0.8,
            note="比例数值只能取医保参数表；资产层无该表，见待确认清单。",
        ),
    )


ELEMENT_RULES: Tuple[ElementRule, ...] = _rules()
RULE_BY_ID: Dict[str, ElementRule] = {rule.element_id: rule for rule in ELEMENT_RULES}


# ---------------------------------------------------------------------------
# 待确认清单（无明文依据 / 需外生数据）
# ---------------------------------------------------------------------------

PENDING_CONFIRM: Tuple[PendingItem, ...] = (
    PendingItem("P1", "prepay_ratio", "乙类先行自付比例数值表：资产层无该表，须医保办下发参数（生效日期 + 版本）。"),
    PendingItem("P2", "dose", "剂量容差取值：院内药事部门未给出明文阈值，当前按 0 保守处理。"),
    PendingItem("P3", "prepay_ratio", "比例口语容差 RATIO_TOLERANCE_PP=0.5 个百分点，无明文依据。"),
    PendingItem("P4", "dose", "与药品说明书用量的自动一致性校验：说明书全文为厂商授权资产，须按需接入授权数据源。"),
    PendingItem("P5", "frequency", "与药品说明书频次的一致性校验：同上，须接入授权数据源。"),
    PendingItem("P6", "course", "与药品说明书疗程的一致性校验：同上，须接入授权数据源。"),
    PendingItem("P7", "storage", "各品种储存要点集：条款只写「注意事项」，具体要点须院内配置维护。"),
    PendingItem("P8", "same_class", "院内目录同类条目完整性与版本：须对齐目录版本快照。"),
    PendingItem("P9", "", "患者是否听懂、药师执业合规性、临床适宜性、措辞规范性：本产品一律不判。"),
)


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

def resolve_basis_path(path: str) -> Optional[Path]:
    """把 DSL 里的相对路径解析到实际语料文件（兼容 ROOT 与其父级软链）。"""
    root = Path(__file__).resolve().parents[2]
    relative = path.strip().lstrip("./")
    for base in (root, root.parent):
        candidate = base / relative
        if candidate.is_file():
            return candidate
    return None


def validate_rule(rule: ElementRule) -> List[str]:
    """校验一条 DSL：缺依据、缺算子、缺槽、置信度越界都算失败。"""
    issues: List[str] = []
    if not rule.element_id:
        issues.append("缺 element_id")
    if not rule.slots:
        issues.append("缺语义槽定义")
    if not rule.operator.strip():
        issues.append("缺判定算子")
    if not rule.basis:
        issues.append("缺依据引用")
    for item in rule.basis:
        if not item.path.strip():
            issues.append("依据缺文件路径")
        if not item.doc_no.strip():
            issues.append("依据缺文号")
        if not item.clause.strip():
            issues.append("依据缺条款号")
    if not 0.0 <= rule.confidence_floor <= 1.0:
        issues.append("置信度下限越界")
    if not rule.tolerance.source.strip():
        issues.append("容差缺来源说明")
    expected_ref = _ELEMENT_REF_BY_ID.get(rule.element_id)
    if expected_ref:
        # 引用串末段即条款号，核对 DSL 与 elements.py 没有漂移
        expected_clause = expected_ref.split()[-1]
        if not any(expected_clause == item.clause for item in rule.basis):
            issues.append("依据条款号与 elements.py 不一致")
    return issues


def validate_all(rules: Sequence[ElementRule] = ELEMENT_RULES) -> Dict[str, List[str]]:
    """返回 element_id → 问题列表；空列表表示该要素 DSL 完整。"""
    return {rule.element_id: validate_rule(rule) for rule in rules}


def pending_for(element_id: str) -> Tuple[PendingItem, ...]:
    return tuple(item for item in PENDING_CONFIRM if item.element_id == element_id)
