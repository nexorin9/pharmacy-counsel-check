"""金标准夹具的装载器（供判定质量对拍 task 33 直接复用）。

本模块只做一件事：把 ``cases.jsonl`` 里的一行 ``input`` 还原成
:class:`pharmcounsel.verdict.DispenseContext`，使判定内核 ``judge_dispense``
可以原样消费。夹具本身是人工标注产物，这里不含任何造数逻辑。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterator, List

from pharmcounsel.models import (
    CatalogEntry,
    CoverageParam,
    DispenseRecord,
    DrugExpectation,
    Turn,
)
from pharmcounsel.verdict import DispenseContext

GOLD_PATH = Path(__file__).resolve().parent / "cases.jsonl"

#: 7 个 element_id 固定顺序，跨文档以它为准
ELEMENT_IDS = (
    "dose", "frequency", "course", "storage",
    "same_class", "insurance_class", "prepay_ratio",
)


def load_cases(path: str | Path | None = None) -> List[dict]:
    """读金标准夹具，逐行返回 dict。"""
    target = Path(path) if path else GOLD_PATH
    with target.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def iter_cases(path: str | Path | None = None) -> Iterator[dict]:
    target = Path(path) if path else GOLD_PATH
    with target.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _turns(rows: List[dict]) -> List[Turn]:
    return [
        Turn(
            turn_id=row["turn_id"],
            spk=row.get("spk", "SPK0"),
            start_ms=int(row["start_ms"]),
            end_ms=int(row["end_ms"]),
            text=row.get("text", ""),
            role=row.get("role"),
        )
        for row in (rows or [])
    ]


def _entry(row: dict | None) -> CatalogEntry | None:
    if row is None:
        return None
    return CatalogEntry(
        drug_code=row.get("drug_code", ""),
        generic_name=row.get("generic_name", ""),
        brand_names=list(row.get("brand_names") or []),
        alias=list(row.get("alias") or []),
        spec=row.get("spec", ""),
        hospital_code=row.get("hospital_code", ""),
        catalog_version=row.get("catalog_version", ""),
    )


def build_context(case: dict) -> DispenseContext:
    """把夹具的 input 还原成判定内核可直接消费的 DispenseContext。"""
    raw = case["input"]
    record = DispenseRecord(**raw["record"])
    expectation = raw.get("expectation")
    coverage = raw.get("coverage_param")
    return DispenseContext(
        record=record,
        catalog_entry=_entry(raw.get("catalog_entry")),
        same_class=[_entry(row) for row in (raw.get("same_class") or []) if row],
        expectation=DrugExpectation(**expectation) if expectation else None,
        coverage_param=CoverageParam(**coverage) if coverage else None,
        pharmacist_turns=_turns(raw.get("pharmacist_turns")),
        patient_turns=_turns(raw.get("patient_turns")),
        role_note=raw.get("role_note", "OK"),
        role_confidence=float(raw.get("role_confidence", 0.0)),
    )


def verdict_map(case: dict) -> Dict[str, str]:
    return dict(case["expected_verdict"])


__all__ = ["ELEMENT_IDS", "GOLD_PATH", "build_context", "iter_cases", "load_cases", "verdict_map"]
