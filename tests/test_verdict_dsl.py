"""Task 26：要素清单 DSL 与依据表的行为断言。"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from pharmcounsel.elements import ELEMENTS
from pharmcounsel.verdict.dsl import (
    BASIS_REFS,
    ELEMENT_RULES,
    EXPERIENCE_PENDING,
    PENDING_CONFIRM,
    RULE_BY_ID,
    validate_all,
    validate_rule,
    resolve_basis_path,
)

EXPECTED_IDS = {
    "dose", "frequency", "course", "storage", "same_class", "insurance_class", "prepay_ratio",
}


def test_七项要素都有依据引用判定算子语义槽与置信度下限():
    assert {rule.element_id for rule in ELEMENT_RULES} == EXPECTED_IDS
    assert {spec.element_id for spec in ELEMENTS} == EXPECTED_IDS
    assert validate_all() == {element_id: [] for element_id in EXPECTED_IDS}
    for rule in ELEMENT_RULES:
        assert rule.name
        assert rule.slots, f"{rule.element_id} 缺语义槽"
        assert rule.operator.strip(), f"{rule.element_id} 缺判定算子"
        assert rule.basis, f"{rule.element_id} 缺依据引用"
        assert 0.0 <= rule.confidence_floor <= 1.0
        for item in rule.basis:
            assert item.path and item.doc_no and item.clause
        assert rule.element_id in RULE_BY_ID


def test_依据逐条落到真实文件文号与条款号():
    """文件存在 + 文号可查 + 条款号可查，缺一即失败。"""
    expectations = {
        "RX_ART31": ("卫生部令第53号", "第三十一条"),
        "RX_ART33": ("卫生部令第53号", "第三十三条"),
        "RX_ART41": ("卫生部令第53号", "第四十一条"),
        "NHSA_ART24": ("国家医疗保障局令第1号", "第二十四条"),
        "NHSA_ART25": ("国家医疗保障局令第1号", "第二十五条"),
        "CODE_DRUG": ("医保发〔2019〕55号", "西药编码"),
    }
    for key, ref in BASIS_REFS.items():
        path = resolve_basis_path(ref.path)
        assert path is not None, f"依据文件不存在：{ref.path}"
        text = re.sub(r"\s+", "", path.read_text(encoding="utf-8", errors="replace"))
        doc_no, clause = expectations[key]
        assert re.sub(r"\s+", "", doc_no) in text, f"{key} 文号未命中"
        assert re.sub(r"\s+", "", clause) in text, f"{key} 条款未命中"
        assert ref.label().endswith(ref.clause)


def test_缺依据或缺算子的DSL被校验拒绝():
    good = RULE_BY_ID["dose"]
    assert validate_rule(good) == []
    assert "缺依据引用" in validate_rule(replace(good, basis=()))
    assert "缺判定算子" in validate_rule(replace(good, operator=""))
    assert "缺语义槽定义" in validate_rule(replace(good, slots=()))
    assert "置信度下限越界" in validate_rule(replace(good, confidence_floor=1.5))
    broken_basis = replace(good.basis[0], doc_no="")
    assert "依据缺文号" in validate_rule(replace(good, basis=(broken_basis,)))


def test_经验推断项进待确认清单且不混入硬规则():
    assert PENDING_CONFIRM
    for item in PENDING_CONFIRM:
        assert item.label == EXPERIENCE_PENDING
        assert item.missing
    for rule in ELEMENT_RULES:
        assert EXPERIENCE_PENDING not in rule.operator
    assert any(item.element_id == "prepay_ratio" for item in PENDING_CONFIRM)
    tolerance = RULE_BY_ID["prepay_ratio"].tolerance
    assert "待接入" in tolerance.source or "待接入" in tolerance.note


def test_每条规则只引用本要素应有的条款():
    assert {item.clause for item in RULE_BY_ID["same_class"].basis} == {"第四十一条"}
    assert {item.clause for item in RULE_BY_ID["insurance_class"].basis} == {"第二十四条"}
    assert {item.clause for item in RULE_BY_ID["prepay_ratio"].basis} == {"第二十五条"}
    for element_id in ("dose", "frequency", "course", "storage"):
        assert {item.clause for item in RULE_BY_ID[element_id].basis} == {"第三十三条"}
