"""取数形态一：发药明细 xlsx（合并表头 + 多表头 + 空值 + 脏行）。

真实导出长这样：第 1 行是合并的大标题，第 2 行是分组表头（合并单元格），
第 3 行才是真正的列名。本模块自己认出表头行，不写死行号。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from openpyxl import load_workbook

from ..errors import IngestSchemaError
from ..models import DispenseRecord, SkippedRow

#: 内部字段 ← 院内表头别名。列名随版本改时只改这张表。
HEADER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "dispense_no": ("发药单号", "发药号", "发药流水号", "单据号", "发药单据号"),
    "prescription_no": ("处方号", "处方单号", "处方笺号"),
    "drug_code": ("药品编码", "医保编码", "药品代码", "国家医保编码"),
    "drug_name": ("药品名称", "药品名", "通用名", "药品通用名"),
    "spec": ("规格", "规格型号", "药品规格"),
    "qty": ("数量", "发药数量", "发药量"),
    "insurance_class": ("医保类别", "甲乙分类", "医保分类", "支付类别"),
    "pre_pay_ratio": ("乙类先行自付比例", "先行自付比例", "自付比例", "先行自付"),
    "window_id": ("窗口号", "发药窗口", "窗口", "窗口编号"),
    "dispense_time": ("发药时间", "发药日期时间", "发药时刻", "发药日期"),
}

#: 没有这四列就没法把话轮归到某一笔上，直接报错而不是填空
REQUIRED_FIELDS: Tuple[str, ...] = ("dispense_no", "drug_name", "window_id", "dispense_time")


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _detect_header(rows: Sequence[Sequence[Any]]) -> Tuple[int, Dict[str, int]]:
    """在前几行里找出列名最齐的那一行当表头。"""
    best_index, best_map, best_score = -1, {}, 0
    for index, row in enumerate(rows[:6]):
        mapping: Dict[str, int] = {}
        for column, cell in enumerate(row):
            text = _cell_text(cell)
            if not text:
                continue
            for field_name, aliases in HEADER_ALIASES.items():
                if field_name in mapping:
                    continue
                if text in aliases:
                    mapping[field_name] = column
                    break
        if len(mapping) > best_score:
            best_index, best_map, best_score = index, mapping, len(mapping)
    return best_index, best_map


def _to_float(value: Any) -> Optional[float]:
    text = _cell_text(value)
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def read_dispense_xlsx(
    path: str | Path,
    sheet: Optional[str] = None,
) -> Tuple[List[DispenseRecord], List[SkippedRow]]:
    """读发药明细 xlsx，返回 ``(有效记录, 跳过的行)``。

    跳过的行一律带原因，不静默丢行。
    """
    target = Path(path)
    try:
        workbook = load_workbook(target, data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001 - 文件级问题统一转成产品错误码
        raise IngestSchemaError(f"xlsx 不可读：{target}", path=str(target)) from exc

    try:
        worksheet = workbook[sheet] if sheet else workbook.worksheets[0]
        rows = [list(row) for row in worksheet.iter_rows(values_only=True)]
    finally:
        workbook.close()

    if not rows:
        raise IngestSchemaError(f"xlsx 没有数据行：{target}", path=str(target))

    header_index, column_map = _detect_header(rows)
    if header_index < 0:
        raise IngestSchemaError(f"表头无法识别：{target}", path=str(target))

    missing = [f for f in REQUIRED_FIELDS if f not in column_map]
    if missing:
        actual = [_cell_text(c) for c in rows[header_index] if _cell_text(c)]
        raise IngestSchemaError(
            f"发药明细缺必需列：{'、'.join(missing)}",
            path=str(target),
            actual_columns="|".join(actual),
        )

    records: List[DispenseRecord] = []
    skipped: List[SkippedRow] = []

    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if not any(_cell_text(cell) for cell in row):
            continue

        def cell(field_name: str) -> str:
            column = column_map.get(field_name)
            if column is None or column >= len(row):
                return ""
            return _cell_text(row[column])

        dispense_no = cell("dispense_no")
        if not dispense_no:
            skipped.append(SkippedRow(row=offset, reason="MISSING_DISPENSE_NO", detail="发药单号为空，无法定位到一笔发药"))
            continue

        raw_time = row[column_map["dispense_time"]] if column_map["dispense_time"] < len(row) else None
        try:
            dispense_time = DispenseRecord._parse_dispense_time(raw_time)  # type: ignore[attr-defined]
        except ValueError:
            skipped.append(
                SkippedRow(
                    row=offset,
                    reason="BAD_DISPENSE_TIME",
                    detail=f"发药时间无法解析：{_cell_text(raw_time)!r}",
                )
            )
            continue

        records.append(
            DispenseRecord(
                dispense_no=dispense_no,
                drug_code=cell("drug_code"),
                drug_name=cell("drug_name"),
                spec=cell("spec"),
                qty=cell("qty"),
                insurance_class=cell("insurance_class") or None,
                pre_pay_ratio=_to_float(cell("pre_pay_ratio")),
                prescription_no=cell("prescription_no"),
                window_id=cell("window_id"),
                dispense_time=dispense_time,
            )
        )

    return records, skipped
