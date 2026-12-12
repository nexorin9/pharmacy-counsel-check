"""三种取数形态共用的发药明细字段归一。

数据库视图 / 文件投递 / 正式接口拿到的原始列名形状不同（Oracle 大写下划线、
院内中文表头、HTTP JSON 小驼峰），但必须落到同一个 :class:`DispenseRecord`。
把「列名白名单 → 内部字段 → 值清洗」收敛到本模块，是 conformance
「逐字段相等」唯一真源：任何一个 adapter 绕开它都会立刻在一致性测试里暴露。

字段改名（例如把 ``insurance_class`` 改成 ``yblx``）属于硬失败：
报 :class:`IngestSchemaError` 并列出实际列名，不静默填空。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, Mapping, Sequence, Tuple

from ..errors import IngestSchemaError
from ..models import DispenseRecord

#: 统一内部结构字段（顺序即字段对照表顺序）
DISPENSE_FIELDS: Tuple[str, ...] = (
    "dispense_no",
    "drug_code",
    "drug_name",
    "spec",
    "qty",
    "insurance_class",
    "pre_pay_ratio",
    "prescription_no",
    "window_id",
    "dispense_time",
)

#: 缺这四项就无法把话轮归到某一笔，任何形态都不可省略
CORE_FIELDS: Tuple[str, ...] = ("dispense_no", "drug_name", "window_id", "dispense_time")

#: 内部字段 ← 各形态列名白名单。刻意**不**收录 ``yblx`` 这类旧版改名：
#: 改名后必须被判为缺列，而不是被猜成 insurance_class。
FIELD_ALIASES: Dict[str, Tuple[str, ...]] = {
    "dispense_no": (
        "dispense_no", "DISPENSE_NO", "发药单号", "发药号", "发药流水号", "单据号", "发药单据号",
    ),
    "drug_code": (
        "drug_code", "DRUG_CODE", "药品编码", "医保编码", "药品代码", "国家医保编码",
    ),
    "drug_name": (
        "drug_name", "DRUG_NAME", "药品名称", "药品名", "通用名", "药品通用名",
    ),
    "spec": ("spec", "SPEC", "规格", "规格型号", "药品规格"),
    "qty": ("qty", "QTY", "数量", "发药数量", "发药量"),
    "insurance_class": (
        "insurance_class", "INSURANCE_CLASS", "医保类别", "甲乙分类", "医保分类", "支付类别",
    ),
    "pre_pay_ratio": (
        "pre_pay_ratio", "PRE_PAY_RATIO", "乙类先行自付比例", "先行自付比例", "自付比例", "先行自付",
    ),
    "prescription_no": (
        "prescription_no", "PRESCRIPTION_NO", "处方号", "处方单号", "处方笺号",
    ),
    "window_id": ("window_id", "WINDOW_ID", "窗口号", "发药窗口", "窗口", "窗口编号"),
    "dispense_time": (
        "dispense_time", "DISPENSE_TIME", "发药时间", "发药日期时间", "发药时刻", "发药日期",
    ),
}


def _key(name: object) -> str:
    """列名归一：忽略大小写与首尾空白，中文原样保留。"""
    return str(name).strip().lower() if name is not None else ""


def map_columns(
    actual_names: Sequence[object],
    *,
    strict: bool = False,
    source: str = "",
) -> Dict[str, str]:
    """把实际列名映射到内部字段名。

    ``strict=True``（数据库视图 / 正式接口）要求 10 个字段全部在白名单内；
    ``strict=False``（文件投递）只要求 4 个核心字段，其余缺列走空值默认。
    """
    lookup: Dict[str, str] = {}
    for name in actual_names:
        normalized = _key(name)
        if normalized and normalized not in lookup:
            lookup[normalized] = str(name)

    mapping: Dict[str, str] = {}
    for field_name, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            actual = lookup.get(_key(alias))
            if actual is not None:
                mapping[field_name] = actual
                break

    required = DISPENSE_FIELDS if strict else CORE_FIELDS
    missing = [field_name for field_name in required if field_name not in mapping]
    if missing:
        raise IngestSchemaError(
            "发药明细缺必需列：" + "、".join(missing),
            source=source,
            missing=",".join(missing),
            actual_columns="|".join(str(n) for n in actual_names if _key(n)),
        )
    return mapping


def cell_text(value: Any) -> str:
    """各形态共用的值清洗：数字/日期统一成字符串，避免三形态值不等。"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _to_float(value: Any) -> float | None:
    text = cell_text(value)
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def record_from_row(
    row: Mapping[str, Any],
    mapping: Mapping[str, str],
    *,
    source: str = "",
) -> DispenseRecord:
    """按映射把一行原始数据转成统一结构。时间不可解析属于脏行，带原因上报。"""

    def cell(field_name: str) -> str:
        actual = mapping.get(field_name)
        if actual is None:
            return ""
        return cell_text(row.get(actual))

    raw_time = row.get(mapping["dispense_time"])
    try:
        dispense_time = DispenseRecord._parse_dispense_time(raw_time)  # type: ignore[attr-defined]
    except (ValueError, TypeError) as exc:
        raise IngestSchemaError(
            f"发药时间无法解析：{cell_text(raw_time)!r}",
            source=source,
            reason="BAD_DISPENSE_TIME",
        ) from exc

    return DispenseRecord(
        dispense_no=cell("dispense_no"),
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


def normalize_dispense_row(
    row: Mapping[str, Any],
    *,
    strict: bool = False,
    source: str = "",
) -> DispenseRecord:
    """一步完成「认列 + 取值」，供正式接口等单行来源调用。"""
    mapping = map_columns(list(row.keys()), strict=strict, source=source)
    return record_from_row(row, mapping, source=source)


__all__ = [
    "DISPENSE_FIELDS",
    "CORE_FIELDS",
    "FIELD_ALIASES",
    "map_columns",
    "cell_text",
    "record_from_row",
    "normalize_dispense_row",
]
