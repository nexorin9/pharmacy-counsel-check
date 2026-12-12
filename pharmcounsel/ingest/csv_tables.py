"""取数形态二：文件投递 CSV（院内药品目录 / 医保支付参数）。

三个表都按「列名随版本改」的实际情况处理：列名别名映射 + 缺列报错。
"""

from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..errors import IngestSchemaError
from ..models import CatalogEntry, CoverageParam, DrugExpectation
from .textio import read_text_auto, split_multi

CATALOG_ALIASES: Dict[str, Tuple[str, ...]] = {
    "drug_code": ("drug_code", "药品编码", "医保编码", "国家医保编码", "药品代码"),
    "generic_name": ("generic_name", "通用名", "药品名称", "药品通用名"),
    "brand_names": ("brand_names", "商品名", "商品名列表", "商品名称"),
    "alias": ("alias", "别名", "别名列表", "院内别名"),
    "spec": ("spec", "规格", "规格型号"),
    "hospital_code": ("hospital_code", "院内码", "院内编码", "本院药品编码"),
    "catalog_version": ("catalog_version", "目录版本", "版本号", "生效版本"),
}

PARAM_ALIASES: Dict[str, Tuple[str, ...]] = {
    "drug_code": ("drug_code", "药品编码", "医保编码"),
    "pre_pay_ratio": ("pre_pay_ratio", "乙类先行自付比例", "先行自付比例", "自付比例"),
    "param_version": ("param_version", "参数版本", "版本号"),
    "effective_date": ("effective_date", "生效日期", "执行日期", "生效时间"),
}

EXPECTATION_ALIASES: Dict[str, Tuple[str, ...]] = {
    "drug_code": ("drug_code", "药品编码", "医保编码"),
    "daily_times": ("daily_times", "每日次数", "每天次数", "频次"),
    "dose_value": ("dose_value", "每次用量", "每次剂量", "单次用量"),
    "dose_unit": ("dose_unit", "剂量单位", "用量单位"),
    "dose_tolerance": ("dose_tolerance", "剂量容差", "容差"),
    "course_days": ("course_days", "疗程天数", "疗程"),
    "course_long_term": ("course_long_term", "长期服用", "长期"),
    "storage_points": ("storage_points", "储存要点", "储存条件", "注意事项"),
    "note": ("note", "备注", "说明"),
}


def _read_dict_rows(path: str | Path) -> List[Dict[str, str]]:
    text, _encoding = read_text_auto(path)
    reader = csv.DictReader(text.splitlines())
    rows: List[Dict[str, str]] = []
    for raw in reader:
        row: Dict[str, str] = {}
        for key, value in raw.items():
            if key is None:
                continue
            row[key.strip()] = (value or "").strip()
        rows.append(row)
    return rows


def _map_columns(
    rows: Sequence[Dict[str, str]],
    aliases: Dict[str, Tuple[str, ...]],
    required: Sequence[str],
    path: str | Path,
) -> Dict[str, str]:
    """把实际列名映射到内部字段名。"""
    if not rows:
        raise IngestSchemaError(f"文件没有数据行：{path}", path=str(path))
    actual = [k for k in rows[0].keys() if k]
    mapping: Dict[str, str] = {}
    for field_name, candidates in aliases.items():
        for candidate in candidates:
            if candidate in actual:
                mapping[field_name] = candidate
                break
    missing = [f for f in required if f not in mapping]
    if missing:
        raise IngestSchemaError(
            f"缺必需列：{'、'.join(missing)}",
            path=str(path),
            actual_columns="|".join(actual),
        )
    return mapping


def load_catalog(path: str | Path) -> List[CatalogEntry]:
    """读院内药品目录。保留别名数组、院内码与目录版本。"""
    rows = _read_dict_rows(path)
    mapping = _map_columns(rows, CATALOG_ALIASES, ("drug_code", "generic_name"), path)

    entries: List[CatalogEntry] = []
    for row in rows:
        code = row.get(mapping["drug_code"], "")
        if not code:
            continue
        entries.append(
            CatalogEntry(
                drug_code=code,
                generic_name=row.get(mapping.get("generic_name", ""), ""),
                brand_names=split_multi(row.get(mapping.get("brand_names", ""))),
                alias=split_multi(row.get(mapping.get("alias", ""))),
                spec=row.get(mapping.get("spec", ""), ""),
                hospital_code=row.get(mapping.get("hospital_code", ""), ""),
                catalog_version=row.get(mapping.get("catalog_version", ""), ""),
            )
        )
    return entries


def load_coverage_params(path: str | Path) -> Dict[str, CoverageParam]:
    """读医保支付参数表，按 drug_code 索引。"""
    rows = _read_dict_rows(path)
    mapping = _map_columns(rows, PARAM_ALIASES, ("drug_code", "pre_pay_ratio"), path)

    params: Dict[str, CoverageParam] = {}
    for row in rows:
        code = row.get(mapping["drug_code"], "")
        if not code:
            continue
        raw_date = row.get(mapping.get("effective_date", ""), "")
        effective: Optional[date] = None
        if raw_date:
            for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
                try:
                    effective = datetime.strptime(raw_date, fmt).date()
                    break
                except ValueError:
                    continue
        params[code] = CoverageParam(
            drug_code=code,
            pre_pay_ratio=row.get(mapping["pre_pay_ratio"], "0") or "0",
            param_version=row.get(mapping.get("param_version", ""), ""),
            effective_date=effective,
        )
    return params


def load_expectations(path: str | Path) -> Dict[str, DrugExpectation]:
    """读院内品种交代要点配置。"""
    rows = _read_dict_rows(path)
    mapping = _map_columns(rows, EXPECTATION_ALIASES, ("drug_code",), path)

    expectations: Dict[str, DrugExpectation] = {}
    for row in rows:
        code = row.get(mapping["drug_code"], "")
        if not code:
            continue
        daily_raw = row.get(mapping.get("daily_times", ""), "")
        dose_raw = row.get(mapping.get("dose_value", ""), "")
        tolerance_raw = row.get(mapping.get("dose_tolerance", ""), "")
        course_raw = row.get(mapping.get("course_days", ""), "")
        long_term_raw = row.get(mapping.get("course_long_term", ""), "")

        expectations[code] = DrugExpectation(
            drug_code=code,
            daily_times=int(daily_raw) if daily_raw.isdigit() else None,
            dose_value=float(dose_raw) if dose_raw and _is_float(dose_raw) else None,
            dose_unit=row.get(mapping.get("dose_unit", ""), ""),
            dose_tolerance=float(tolerance_raw) if tolerance_raw and _is_float(tolerance_raw) else 0.0,
            course_days=int(course_raw) if course_raw.isdigit() else None,
            course_long_term=_truthy(long_term_raw),
            storage_points=split_multi(row.get(mapping.get("storage_points", ""))),
            note=row.get(mapping.get("note", ""), ""),
        )
    return expectations


def _is_float(raw: str) -> bool:
    try:
        float(raw)
    except ValueError:
        return False
    return True


def _truthy(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "y", "是", "长期"}
