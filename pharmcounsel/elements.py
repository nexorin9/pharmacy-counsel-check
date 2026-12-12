"""7 项交代要素的清单、条款依据表与语义槽抽取。

要素 id 是判定内核、要素清单与界面之间的唯一绑定键，
跨文档对齐一律按 element_id，不按条款编号排。

依据只认文件 + 文号 + 条款；没有明文依据的项标「经验推断 · 待接入」，
不进硬规则。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Pattern, Tuple

# ---------------------------------------------------------------------------
# 依据文件（仓库内 domain/ 语料）
# ---------------------------------------------------------------------------

BASIS_RX = "domain/corpus/prescribing/rx_mgmt_measure_处方管理办法卫生部令第53号.html"
BASIS_NHSA = "domain/corpus/regulation/drug_usage_mgmt_no1_基本医疗保险用药管理暂行办法医保局1号令.html"
BASIS_CODE = "domain/dictionaries/医保编码规则_ICD与药品.md"

REF_RX_ART31 = "《处方管理办法》(卫生部令第53号) 第三十一条"
REF_RX_ART33 = "《处方管理办法》(卫生部令第53号) 第三十三条"
REF_RX_ART41 = "《处方管理办法》(卫生部令第53号) 第四十一条"
REF_NHSA_ART24 = "《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十四条"
REF_NHSA_ART25 = "《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十五条"


@dataclass(frozen=True)
class ElementSpec:
    """一条要素的语义定义与判定依据。"""

    element_id: str
    name: str
    basis_ref: str
    basis_source: str
    operator: str
    needs_expectation: bool = True
    note: str = ""


ELEMENTS: Tuple[ElementSpec, ...] = (
    ElementSpec(
        element_id="dose",
        name="剂量/用量",
        basis_ref=REF_RX_ART33,
        basis_source=BASIS_RX,
        operator="每次用量数值槽 与 院内品种配置的每次用量比对（容差取院内配置）",
        note="容差取值标「经验推断 · 待接入」",
    ),
    ElementSpec(
        element_id="frequency",
        name="用法与频次",
        basis_ref=REF_RX_ART33,
        basis_source=BASIS_RX,
        operator="每日次数数值槽 与 院内品种配置比对；给药途径词命中即命中",
    ),
    ElementSpec(
        element_id="course",
        name="疗程",
        basis_ref=REF_RX_ART33,
        basis_source=BASIS_RX,
        operator="疗程天数 / 长期服用语义槽 与 院内品种配置比对",
    ),
    ElementSpec(
        element_id="storage",
        name="储存条件与注意事项",
        basis_ref=REF_RX_ART33,
        basis_source=BASIS_RX,
        operator="品种配置的储存要点集 → 语义覆盖判定；无该品种配置 ⇒ 恒未判定",
    ),
    ElementSpec(
        element_id="same_class",
        name="同类药品信息告知",
        basis_ref=REF_RX_ART41,
        basis_source=BASIS_RX,
        operator="同类提示语义 且 能对齐到院内目录同类条目；无同类条目 ⇒ 未判定",
    ),
    ElementSpec(
        element_id="insurance_class",
        name="医保支付类别",
        basis_ref=REF_NHSA_ART24,
        basis_source=BASIS_NHSA,
        operator="类别词（甲类/乙类/自费…）与本笔医保类别一致性；不一致 ⇒ 冲突",
    ),
    ElementSpec(
        element_id="prepay_ratio",
        name="乙类先行自付比例",
        basis_ref=REF_NHSA_ART25,
        basis_source=BASIS_NHSA,
        operator="数值必须等于医保参数表该 drug_code 的比例；参数缺失 ⇒ 未判定并阻断写回",
    ),
)

ELEMENT_BY_ID = {spec.element_id: spec for spec in ELEMENTS}


# ---------------------------------------------------------------------------
# 中文数词
# ---------------------------------------------------------------------------

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}


def cn_number(raw: str) -> Optional[float]:
    """把「一」「两」「十」「二十三」「3」「0.5」这类写法转成数值。

    解析不了就返回 None —— 不猜，宁可让要素落到未判定。
    """
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    if not all(ch in _CN_DIGITS or ch in _CN_UNITS for ch in text):
        return None
    total = 0
    section = 0
    number = 0
    for ch in text:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        else:
            unit = _CN_UNITS[ch]
            section += (number or 1) * unit
            number = 0
    total = section + number
    return float(total)


# ---------------------------------------------------------------------------
# 语义槽抽取
# ---------------------------------------------------------------------------

DOSE_UNITS = ("片", "粒", "袋", "支", "毫升", "ml", "毫克", "mg", "克", "g")

_FREQUENCY_PATTERNS: Tuple[Pattern[str], ...] = (
    re.compile(r"(?:一天|每日|每天|一日)\s*(?:服|吃)?\s*([一二两三四五六七八九十\d]+)\s*次"),
    re.compile(r"([一二两三四五六七八九十\d]+)\s*次\s*(?:/|每)\s*天"),
    re.compile(r"(?:一天|每日|每天|一日)\s*([一二两三四五六七八九十]+)\s*次"),
)

_DOSE_PATTERNS: Tuple[Pattern[str], ...] = (
    re.compile(r"每(?:次|回)\s*(?:服|吃)?\s*([一二两三四五六七八九十\d\.]+)\s*(" + "|".join(DOSE_UNITS) + r")"),
    re.compile(r"一次\s*(?:服|吃)?\s*([一二两三四五六七八九十\d\.]+)\s*(" + "|".join(DOSE_UNITS) + r")"),
)

_COURSE_DAYS_PATTERN = re.compile(r"(?:吃|服|连服|连吃)\s*([一二两三四五六七八九十\d]+)\s*天")
_COURSE_LONG_TERM_PATTERN = re.compile(
    r"(长期|长期服用|一直(吃|服)|按医嘱|吃到[^，。！？\s]{1,8}(?:稳定|好转|痊愈|复查)|复诊时调整|血压稳定后)"
)

_STORAGE_KEYWORDS = ("阴凉干燥", "阴凉处", "避光", "密封", "冷藏", "2-8℃", "不超过25℃", "不超过20℃", "干燥处")

_SAME_CLASS_KEYWORDS = ("同类", "同一类", "还有同", "类似", "替代", "其他牌子", "相同成分")

_INSURANCE_WORDS: Tuple[Tuple[str, str], ...] = (
    ("甲类", "甲类"),
    ("A类", "甲类"),
    ("乙类", "乙类"),
    ("B类", "乙类"),
    ("全自费", "自费"),
    ("自费药", "自费"),
    ("自费", "自费"),
    ("医保不报", "自费"),
    ("不报销", "自费"),
)

_RATIO_PATTERNS: Tuple[Pattern[str], ...] = (
    re.compile(r"(?:先行自付|先自付|自付|自己掏|自己出|自己先付)\s*([一二两三四五六七八九十\d\.]+)\s*(成|%|％)"),
    re.compile(r"(?:先)?(?:由)?(?:参保人|个人|自己)\s*(?:先)?\s*(?:掏|付)\s*([一二两三四五六七八九十\d\.]+)\s*(成|%|％)"),
    re.compile(r"百分之\s*([一二两三四五六七八九十\d\.]+)"),
    re.compile(r"([\d\.]+)\s*(?:成|%|％)"),
)


@dataclass
class Slot:
    """一个语义槽：值 + 命中的原话 + 秒级锚点。"""

    value: float
    text: str
    start_ms: int
    end_ms: int
    unit: str = ""

    @property
    def start_s(self) -> float:
        return self.start_ms / 1000.0


@dataclass
class SlotSet:
    """某个要素在本笔里抽到的全部槽。"""

    slots: List[Slot] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.slots)

    @property
    def first(self) -> Optional[Slot]:
        return self.slots[0] if self.slots else None


def _iter_turns(turns):
    for turn in turns:
        yield turn


def extract_frequency(turns) -> SlotSet:
    """抽取「一天三次」这类频次槽。"""
    out = SlotSet()
    for turn in _iter_turns(turns):
        for pattern in _FREQUENCY_PATTERNS:
            for match in pattern.finditer(turn.text):
                value = cn_number(match.group(1))
                if value is None:
                    continue
                out.slots.append(
                    Slot(value=value, text=match.group(0), start_ms=turn.start_ms, end_ms=turn.end_ms, unit="次/天")
                )
                break
    return out


def extract_dose(turns) -> SlotSet:
    """抽取「每次两粒」这类剂量槽。"""
    out = SlotSet()
    for turn in _iter_turns(turns):
        for pattern in _DOSE_PATTERNS:
            for match in pattern.finditer(turn.text):
                value = cn_number(match.group(1))
                if value is None:
                    continue
                out.slots.append(
                    Slot(
                        value=value,
                        text=match.group(0),
                        start_ms=turn.start_ms,
                        end_ms=turn.end_ms,
                        unit=match.group(2),
                    )
                )
                break
    return out


def extract_course(turns) -> SlotSet:
    """抽取疗程槽：天数或「长期」语义。"""
    out = SlotSet()
    for turn in _iter_turns(turns):
        match = _COURSE_DAYS_PATTERN.search(turn.text)
        if match:
            value = cn_number(match.group(1))
            if value is not None:
                out.slots.append(
                    Slot(value=value, text=match.group(0), start_ms=turn.start_ms, end_ms=turn.end_ms, unit="天")
                )
                continue
        match = _COURSE_LONG_TERM_PATTERN.search(turn.text)
        if match:
            out.slots.append(
                Slot(value=-1.0, text=match.group(0), start_ms=turn.start_ms, end_ms=turn.end_ms, unit="长期")
            )
    return out


def extract_storage(turns) -> SlotSet:
    """抽取储存条件要点槽。"""
    out = SlotSet()
    for turn in _iter_turns(turns):
        for keyword in _STORAGE_KEYWORDS:
            if keyword in turn.text:
                out.slots.append(
                    Slot(value=1.0, text=keyword, start_ms=turn.start_ms, end_ms=turn.end_ms, unit=keyword)
                )
                break
    return out


def extract_same_class(turns) -> SlotSet:
    """抽取「还有同类的 XX」这类同类提示槽。"""
    out = SlotSet()
    for turn in _iter_turns(turns):
        for keyword in _SAME_CLASS_KEYWORDS:
            if keyword in turn.text:
                out.slots.append(
                    Slot(value=1.0, text=keyword, start_ms=turn.start_ms, end_ms=turn.end_ms, unit="同类提示")
                )
                break
    return out


def extract_insurance_class(turns) -> SlotSet:
    """抽取医保类别词槽，值统一成 甲类 / 乙类 / 自费。"""
    out = SlotSet()
    for turn in _iter_turns(turns):
        for word, canonical in _INSURANCE_WORDS:
            if word in turn.text:
                out.slots.append(
                    Slot(
                        value=1.0,
                        text=word,
                        start_ms=turn.start_ms,
                        end_ms=turn.end_ms,
                        unit=canonical,
                    )
                )
                break
    return out


def extract_prepay_ratio(turns) -> SlotSet:
    """抽取先行自付比例槽，统一换算成百分比数值。

    「一成」⇒ 10；「10%」⇒ 10；「百分之十」⇒ 10。
    """
    out = SlotSet()
    for turn in _iter_turns(turns):
        for pattern in _RATIO_PATTERNS:
            for match in pattern.finditer(turn.text):
                value = cn_number(match.group(1))
                if value is None:
                    continue
                unit = match.group(2) if match.lastindex and match.lastindex >= 2 else "%"
                if unit == "成":
                    percent = value * 10.0
                else:
                    percent = value
                out.slots.append(
                    Slot(value=percent, text=match.group(0), start_ms=turn.start_ms, end_ms=turn.end_ms, unit="%")
                )
                break
    return out


#: 要素 id → 抽取器
EXTRACTORS = {
    "dose": extract_dose,
    "frequency": extract_frequency,
    "course": extract_course,
    "storage": extract_storage,
    "same_class": extract_same_class,
    "insurance_class": extract_insurance_class,
    "prepay_ratio": extract_prepay_ratio,
}
