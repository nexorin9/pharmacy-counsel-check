"""双人标注差异比对脚本。

用法（在 ROOT 下）：
    python3 -m tests.gold.review_diff            # 打印分歧 case 清单
    python3 -m tests.gold.review_diff --check    # 校验每条分歧都有第三人仲裁记录

只读取夹具里的 `second_verdict` 与 `arbitration` 字段，不写文件。
"""

from __future__ import annotations

import argparse
from typing import List

from .gold_utils import ELEMENT_IDS, load_cases


def disagreements(rows: List[dict]) -> List[dict]:
    """列出两名标注人四值不一致的 case 及要素。"""
    out = []
    for row in rows:
        first = row["expected_verdict"]
        second = row.get("second_verdict") or {}
        diff = {
            element: (first[element], second.get(element))
            for element in ELEMENT_IDS
            if first[element] != second.get(element)
        }
        if diff:
            out.append({
                "case_id": row["case_id"],
                "annotator_a": row["annotator_id"],
                "annotator_b": row.get("second_annotator_id", ""),
                "diff": diff,
                "arbitration": row.get("arbitration"),
            })
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="双人标注差异比对")
    parser.add_argument("--check", action="store_true", help="校验每条分歧都有仲裁记录")
    args = parser.parse_args()
    rows = load_cases()
    items = disagreements(rows)
    print(f"共 {len(rows)} 例；分歧 {len(items)} 例；不一致要素 {sum(len(i['diff']) for i in items)} 项")
    for item in items:
        arb = item["arbitration"] or {}
        for element, (a, b) in item["diff"].items():
            print(
                f"  {item['case_id']} {item['annotator_a']}={a} / "
                f"{item['annotator_b']}={b} element={element} "
                f"仲裁={arb.get('final_value', 'MISSING')} 理由={arb.get('reason', 'MISSING')}"
            )
    if args.check:
        missing = [i["case_id"] for i in items if not i["arbitration"]]
        print(f"缺仲裁记录：{len(missing)} 例")
        return 1 if missing else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
