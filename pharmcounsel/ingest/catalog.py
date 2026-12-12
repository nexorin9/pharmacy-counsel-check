"""院内药品目录 adapter：别名数组、院内码与目录版本快照。

复用 :func:`csv_tables.load_catalog` 做 canonical 字段解析（编码回退、列名
别名、多值拆分），本模块在其上补三件事：

1. 逐行跳过原因（空行 / 无 drug_code），不静默丢行；
2. 同一 drug_code 多版本并存时按生效时间取最新，并记下所选版本；
3. 产出 :class:`CatalogSnapshot`，把 ``catalog_version`` 作为快照字段交给
   审计链，使事后能解释「当时按哪版目录判的」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..errors import IngestSchemaError
from ..models import CatalogEntry, SkippedRow
from .csv_tables import CATALOG_ALIASES, _map_columns, _read_dict_rows, load_catalog

#: 目录生效日期列名（版本排序优先用日期，其次用版本字符串）
VERSION_DATE_ALIASES: Tuple[str, ...] = (
    "effective_date", "生效日期", "执行日期", "生效时间", "目录生效日期",
)
_VERSION_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y%m%d")


@dataclass
class CatalogSnapshot:
    """一次目录取数的快照：条目 + 所选版本 + 跳过行。"""

    entries: List[CatalogEntry] = field(default_factory=list)
    catalog_version: str = ""
    skipped: List[SkippedRow] = field(default_factory=list)
    source: str = ""

    @property
    def by_code(self) -> Dict[str, CatalogEntry]:
        return {entry.drug_code: entry for entry in self.entries}


def _parse_date(raw: str) -> Optional[date]:
    text = (raw or "").strip()
    if not text:
        return None
    for fmt in _VERSION_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _effective_date(row: Dict[str, str], version: str) -> Optional[date]:
    for alias in VERSION_DATE_ALIASES:
        if alias in row:
            parsed = _parse_date(row[alias])
            if parsed is not None:
                return parsed
    return _parse_date(version)


def _version_key(effective: Optional[date], version: str) -> Tuple[date, str]:
    """排序键：有日期按日期，无日期退化为版本字符串比较。"""
    return (effective or date.min, version)


def load_catalog_snapshot(
    path: str | Path,
    *,
    as_of: Optional[date] = None,
) -> CatalogSnapshot:
    """读目录并按 drug_code 取最新有效版本，产出快照。

    ``as_of`` 给定时，只考虑生效日期不晚于它的版本（模拟「当时按哪版判的」）。
    """
    target = Path(path)
    base_entries = load_catalog(target)  # canonical：编码 / 别名 / 多值数组
    rows = _read_dict_rows(target)
    mapping = _map_columns(rows, CATALOG_ALIASES, ("drug_code", "generic_name"), target)

    version_column = mapping.get("catalog_version", "")
    skipped: List[SkippedRow] = []
    candidates: List[Tuple[Optional[date], Tuple[date, str]]] = []

    for offset, row in enumerate(rows, start=2):
        if not any(row.values()):
            skipped.append(SkippedRow(row=offset, reason="EMPTY_ROW", detail="整行为空"))
            continue
        code = row.get(mapping["drug_code"], "").strip()
        if not code:
            skipped.append(
                SkippedRow(
                    row=offset,
                    reason="MISSING_DRUG_CODE",
                    detail="药品编码为空，无法作为目录条目",
                )
            )
            continue

        version = (row.get(version_column, "") if version_column else "").strip()
        effective = _effective_date(row, version)
        candidates.append((effective, _version_key(effective, version)))

    # base_entries 与有效行一一对应（load_catalog 同样跳过空 drug_code）
    live_rows = [row for row in rows if any(row.values()) and row.get(mapping["drug_code"], "").strip()]
    if len(live_rows) != len(base_entries) or len(base_entries) != len(candidates):
        raise IngestSchemaError("目录解析行数不一致，拒绝继续", path=str(target))

    selected: Dict[str, Tuple[CatalogEntry, Tuple[date, str]]] = {}
    for entry, (effective, version_key) in zip(base_entries, candidates, strict=True):
        if as_of is not None and effective is not None and effective > as_of:
            continue
        current = selected.get(entry.drug_code)
        if current is None or version_key > current[1]:
            selected[entry.drug_code] = (entry, version_key)

    entries: List[CatalogEntry] = []
    for entry, version_key in selected.values():
        entry.catalog_version = version_key[1]
        entries.append(entry)

    snapshot_version = max((key for _, key in selected.values()), default=(date.min, ""))
    return CatalogSnapshot(
        entries=entries,
        catalog_version=snapshot_version[1],
        skipped=skipped,
        source=str(target),
    )


__all__ = ["VERSION_DATE_ALIASES", "CatalogSnapshot", "load_catalog_snapshot"]
