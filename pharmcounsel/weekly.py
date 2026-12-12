"""周度《交代要素缺项汇总》导出：按要素与品种两个维度。

药事会要的是「漏项集中在哪几项、哪几个品种」，不是逐条明细。本模块把
逐条要素判定聚合成一张 CSV（UTF-8 BOM，Excel 双击可开），两个维度共用
同一张表，用 ``维度`` 列区分，便于透视。只统计「漏项」，未判定单独成列
不计作漏项 —— 口径与判定内核一致。
"""

from __future__ import annotations

import csv
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from .models import ElementVerdict

#:  CSV 列（UTF-8 BOM）
COLUMNS: List[str] = ["维度", "名称", "漏项数", "涉及笔数", "占比", "统计区间"]

#: 两个维度
DIM_ELEMENT = "按要素"
DIM_DRUG = "按品种"
DIMENSIONS = (DIM_ELEMENT, DIM_DRUG)


def _as_verdict_dict(item) -> dict:
    if isinstance(item, ElementVerdict):
        return item.model_dump()
    return dict(item)


def _dispense_time(item: dict) -> Optional[datetime]:
    raw = item.get("dispense_time")
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    # 逐条要素判定不带发药时间；从发药单号 FYYYYYMMDDNNN 里取日期
    dispense_no = str(item.get("dispense_no", ""))
    if dispense_no.startswith("FY"):
        digits = dispense_no[2:10]
        if len(digits) == 8 and digits.isdigit():
            try:
                return datetime.strptime(digits, "%Y%m%d")
            except ValueError:
                return None
    return None


def summarize_weekly(
    verdicts: Iterable[ElementVerdict | Mapping[str, object]],
    *,
    since: Optional[date] = None,
    until: Optional[date] = None,
) -> Dict[str, List[dict]]:
    """按要素 / 品种聚合漏项；返回两个维度的行列表。"""
    element_miss: Dict[str, dict] = defaultdict(
        lambda: {"miss": 0, "cases": set()}
    )
    drug_miss: Dict[str, dict] = defaultdict(lambda: {"miss": 0, "cases": set()})
    total_miss = 0

    for raw in verdicts:
        item = _as_verdict_dict(raw)
        if item.get("verdict") != "miss":
            continue
        moment = _dispense_time(item)
        if since and moment and moment.date() < since:
            continue
        if until and moment and moment.date() > until:
            continue
        key_dispense = str(item.get("dispense_no", ""))
        total_miss += 1
        element_miss[str(item.get("element_name", item.get("element_id", "")))]["miss"] += 1
        element_miss[str(item.get("element_name", item.get("element_id", "")))]["cases"].add(key_dispense)
        drug_name = str(item.get("drug_name", item.get("drug_code", ""))) or "未注明品种"
        drug_miss[drug_name]["miss"] += 1
        drug_miss[drug_name]["cases"].add(key_dispense)

    def rows(bucket: Dict[str, dict], dimension: str) -> List[dict]:
        result = []
        for name, stat in sorted(
            bucket.items(), key=lambda pair: (-pair[1]["miss"], pair[0])
        ):
            result.append(
                {
                    "维度": dimension,
                    "名称": name,
                    "漏项数": stat["miss"],
                    "涉及笔数": len(stat["cases"]),
                    "占比": f"{stat['miss'] / total_miss:.1%}" if total_miss else "0.0%",
                }
            )
        return result

    return {
        DIM_ELEMENT: rows(element_miss, DIM_ELEMENT),
        DIM_DRUG: rows(drug_miss, DIM_DRUG),
    }


def export_weekly_csv(
    verdicts: Iterable[ElementVerdict | Mapping[str, object]],
    out_path: str | Path,
    *,
    since: Optional[date] = None,
    until: Optional[date] = None,
) -> Path:
    """落周度汇总 CSV；返回路径。"""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    summary = summarize_weekly(verdicts, since=since, until=until)
    interval = "全部"
    if since or until:
        interval = f"{since or '最早'} ~ {until or '最新'}"
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for dimension in DIMENSIONS:
            for row in summary[dimension]:
                writer.writerow({**row, "统计区间": interval})
    return target
