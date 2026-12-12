"""取数形态二：药学部 / 医保办下发的文件投递（xlsx / CSV）。

xlsx 侧复用 :func:`read_dispense_xlsx`（合并表头、多表头、Ⅱ/Ⅲ 等字符），
CSV 侧复用 :func:`read_text_auto`（UTF-8 / GB18030 有序回退）与共用字段映射。
列名随版本改时只改 :mod:`dispense_fields` 的白名单表，不改 adapter。

脏行不静默丢：每一条被跳过的行都记行号 + 原因 + 明细，调用方可据计数核对。
产出结构与数据库视图 adapter 逐字段相等（见 conformance 测试）。
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from ..errors import IngestSchemaError
from ..models import DispenseRecord, SkippedRow
from .dispense_fields import map_columns, record_from_row
from .textio import read_text_auto
from .xlsx_dispense import read_dispense_xlsx


@dataclass
class FileDropResult:
    """一次文件投递取数的产物：有效记录 + 逐行跳过原因。"""

    records: List[DispenseRecord] = field(default_factory=list)
    skipped: List[SkippedRow] = field(default_factory=list)
    source: str = ""
    encoding: str = ""

    @property
    def skipped_count(self) -> int:
        return len(self.skipped)


def _read_dispense_csv(path: Path) -> Tuple[List[DispenseRecord], List[SkippedRow], str]:
    text, encoding = read_text_auto(path)
    reader = csv.DictReader(text.splitlines())
    rows: List[Dict[str, str]] = []
    for raw in reader:
        row: Dict[str, str] = {}
        for key, value in raw.items():
            if key is None:
                continue
            row[key.strip()] = (value or "").strip()
        rows.append(row)

    if not rows:
        raise IngestSchemaError(f"文件没有数据行：{path}", path=str(path))

    mapping = map_columns(list(rows[0].keys()), strict=False, source=str(path))

    records: List[DispenseRecord] = []
    skipped: List[SkippedRow] = []
    for offset, row in enumerate(rows, start=2):
        if not any(row.values()):
            skipped.append(SkippedRow(row=offset, reason="EMPTY_ROW", detail="整行为空"))
            continue
        if not row.get(mapping["dispense_no"], ""):
            skipped.append(
                SkippedRow(
                    row=offset,
                    reason="MISSING_DISPENSE_NO",
                    detail="发药单号为空，无法定位到一笔发药",
                )
            )
            continue
        try:
            records.append(record_from_row(row, mapping, source=str(path)))
        except IngestSchemaError as exc:
            skipped.append(
                SkippedRow(
                    row=offset,
                    reason=str(exc.context.get("reason", "BAD_ROW")),
                    detail=exc.message,
                )
            )
    return records, skipped, encoding


def read_dispense_file_drop(
    path: str | Path,
    *,
    sheet: Optional[str] = None,
) -> FileDropResult:
    """读一份发药明细投递文件，返回统一结构与跳过清单。"""
    target = Path(path)
    if not target.is_file():
        raise IngestSchemaError(f"投递文件不存在：{target}", path=str(target))

    suffix = target.suffix.lower()
    if suffix in (".xlsx", ".xlsm"):
        records, skipped = read_dispense_xlsx(target, sheet=sheet)
        return FileDropResult(
            records=records,
            skipped=skipped,
            source=str(target),
            encoding="xlsx(binary)",
        )
    if suffix in (".csv", ".txt"):
        records, skipped, encoding = _read_dispense_csv(target)
        return FileDropResult(
            records=records,
            skipped=skipped,
            source=str(target),
            encoding=encoding,
        )
    raise IngestSchemaError(
        f"不支持的发药明细文件形态：{suffix or '无扩展名'}（仅支持 xlsx/xlsm/csv/txt）",
        path=str(target),
    )


__all__ = ["FileDropResult", "read_dispense_file_drop"]
