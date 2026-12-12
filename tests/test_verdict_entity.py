"""Task 30：药品实体对齐与医保 23 位编码校验的行为断言。"""

from __future__ import annotations

from pharmcounsel.models import CatalogEntry
from pharmcounsel.verdict.entity import (
    BASIS,
    MED_CODE_LENGTH,
    MED_CODE_SEGMENTS,
    bind_drug,
    binding_gate,
    same_class_for,
    validate_med_code,
)

VALID_CODE = "XJ0102KFXCPC025SH000456"


def _entry(code: str = VALID_CODE, name: str = "头孢呋辛酯片", spec: str = "0.25g*12片") -> CatalogEntry:
    return CatalogEntry(
        drug_code=code, generic_name=name, alias=[name.replace("片", "")], spec=spec,
    )


def test_唯一候选自动绑定():
    entry = _entry()
    binding = bind_drug("头孢呋辛酯片", VALID_CODE, [entry])
    assert binding.bound
    assert binding.entry is entry
    assert binding.reason == "BY_DRUG_CODE"
    assert binding_gate(binding) == "OK"
    assert binding.code_validation is not None and binding.code_validation.valid


def test_多候选拒歧义不猜规格():
    first = _entry(VALID_CODE, "头孢呋辛酯片", "0.25g*12片")
    second = _entry("XJ0102TFXSPC075SH000888", "头孢呋辛酯片", "0.1g*12片")
    binding = bind_drug("头孢呋辛酯片", "", [first, second])
    assert not binding.bound
    assert binding.needs_human_choice
    assert len(binding.candidates) == 2
    assert binding_gate(binding) == "AMBIGUOUS_MULTI_CANDIDATE"
    assert same_class_for(binding, [first, second]) == []


def test_编码位数错定位到具体位():
    broken = VALID_CODE[:-1]
    result = validate_med_code(broken)
    assert not result.valid
    assert any("位数应为 23 位" in issue.reason for issue in result.issues)
    assert result.first_issue is not None
    assert result.first_issue.position == MED_CODE_LENGTH
    assert len(VALID_CODE) == MED_CODE_LENGTH


def test_编码含非法字符定位到具体位():
    broken = VALID_CODE[:5] + "#" + VALID_CODE[6:]
    result = validate_med_code(broken)
    assert not result.valid
    illegal = [issue for issue in result.issues if issue.char == "#"]
    assert len(illegal) == 1
    assert illegal[0].position == 6
    assert illegal[0].segment == "药品类别码"
    assert "非法字符" in illegal[0].reason


def test_合法编码六段结构完整且错误结构被拒():
    result = validate_med_code(VALID_CODE)
    assert result.valid
    assert result.issues == ()
    assert set(result.segments) == {name for _, _, name in MED_CODE_SEGMENTS}
    assert result.segments["药品识别码"] == "X"
    assert result.segments["药品类别码"] == "J0102"

    wrong_prefix = validate_med_code("Y" + VALID_CODE[1:])
    assert any(issue.position == 1 and "识别码" in issue.reason for issue in wrong_prefix.issues)


def test_目录不可得与编码无效都不绑定():
    unavailable = bind_drug("头孢呋辛酯片", VALID_CODE, [])
    assert not unavailable.bound
    assert binding_gate(unavailable) == "CATALOG_UNAVAILABLE"
    assert same_class_for(unavailable, []) == []

    invalid = bind_drug("头孢呋辛酯片", VALID_CODE[:-1], [_entry()])
    assert not invalid.bound
    assert binding_gate(invalid) == "MED_CODE_INVALID"
    assert invalid.code_validation is not None and not invalid.code_validation.valid
    assert "医保发〔2019〕55号" in BASIS
