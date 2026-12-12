"""取数适配层。

本轮先落地「文件投递」这一种真实形态的样例读取：
发药明细 xlsx + 院内药品目录 CSV + 医保支付参数 CSV + 转写结果 JSON。

数据库视图（只读 SQL）与正式接口（HTTP JSON）两种形态在后续任务里补上，
届时三条路必须产出同一个 :class:`~pharmcounsel.models.DispenseRecord` 结构，
并有逐字段相等的 conformance 测试。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..models import CatalogEntry, CoverageParam, DispenseRecord, DrugExpectation, SkippedRow
from .csv_tables import load_catalog, load_coverage_params, load_expectations
from .textio import read_text_auto, split_multi
from .turns_json import TurnsResult, load_turns_json
from .xlsx_dispense import read_dispense_xlsx

DISPENSE_XLSX = "pharmacy_dispense_sample.xlsx"
CATALOG_CSV = "drug_catalog_sample.csv"
PARAMS_CSV = "insurance_params_sample.csv"
TURNS_JSON = "turns_sample.json"


@dataclass
class SampleBundle:
    """一份样例输入里的全部原料。"""

    records: List[DispenseRecord] = field(default_factory=list)
    skipped_rows: List[SkippedRow] = field(default_factory=list)
    catalog: List[CatalogEntry] = field(default_factory=list)
    coverage_params: Dict[str, CoverageParam] = field(default_factory=dict)
    expectations: Dict[str, DrugExpectation] = field(default_factory=dict)
    turns: TurnsResult = field(default_factory=TurnsResult)
    source_dir: str = ""


def load_sample_bundle(
    sample_dir: str | Path,
    expectations_path: Optional[str | Path] = None,
) -> SampleBundle:
    """从样例目录读出判定链路需要的全部原料。"""
    root = Path(sample_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"样例目录不存在：{root}")

    bundle = SampleBundle(source_dir=str(root))

    dispense_path = root / DISPENSE_XLSX
    if dispense_path.exists():
        bundle.records, bundle.skipped_rows = read_dispense_xlsx(dispense_path)

    catalog_path = root / CATALOG_CSV
    if catalog_path.exists():
        bundle.catalog = load_catalog(catalog_path)

    params_path = root / PARAMS_CSV
    if params_path.exists():
        bundle.coverage_params = load_coverage_params(params_path)

    turns_path = root / TURNS_JSON
    if turns_path.exists():
        bundle.turns = load_turns_json(turns_path)

    if expectations_path is not None:
        exp_path = Path(expectations_path)
        if exp_path.exists():
            bundle.expectations = load_expectations(exp_path)

    return bundle


__all__ = [
    "SampleBundle",
    "load_sample_bundle",
    "load_catalog",
    "load_coverage_params",
    "load_expectations",
    "read_dispense_xlsx",
    "load_turns_json",
    "read_text_auto",
    "split_multi",
    "TurnsResult",
]
