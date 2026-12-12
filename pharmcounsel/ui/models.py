"""界面层的数据承载：要素清单表模型与话轮时间轴表模型。

两个模型都只做「把已经算好的结果摆出来」，不跑判定逻辑 ——
判定在 ``pharmcounsel/verdict.py``，取数在 ``pharmcounsel/ingest``。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from ..elements import ELEMENTS
from . import theme
from .states import DEFAULT_VERDICT, verdict_style

# --------------------------------------------------------------------------- 自定义角色

#: 判定值（hit / miss / unknown / conflict）
VerdictRole = Qt.UserRole + 1
#: 要素 id（判定内核与界面之间的绑定键）
ElementIdRole = Qt.UserRole + 2
#: 秒级锚点，形如 ``00:12``
SecondsRole = Qt.UserRole + 3
#: 条款依据
BasisRole = Qt.UserRole + 4
#: 说话人语义角色
SpeakerRole = Qt.UserRole + 5
#: 该要素对本笔是否适用
ApplicableRole = Qt.UserRole + 6


# --------------------------------------------------------------------------- 要素清单


@dataclass
class ElementRow:
    """一行要素核对结果。"""

    element_id: str
    element_name: str
    verdict: str = DEFAULT_VERDICT
    evidence_text: str = ""
    evidence_start_ms: Optional[int] = None
    evidence_end_ms: Optional[int] = None
    basis_ref: str = ""
    note: str = ""
    applicable: bool = True
    confirmed: bool = False

    @property
    def seconds(self) -> str:
        """秒级锚点（``mm:ss``）；没有证据时留空。"""
        return format_seconds(self.evidence_start_ms)


def format_seconds(milliseconds: Optional[int]) -> str:
    """毫秒 → ``mm:ss``。"""
    if milliseconds is None:
        return ""
    total = int(milliseconds) // 1000
    return "%02d:%02d" % (total // 60, total % 60)


def default_element_rows() -> List[ElementRow]:
    """7 项要素的初始行（全部未判定）。

    行序固定为要素清单 DSL 的顺序，不随判定结果变化 ——
    药师每笔都要过一遍同样的 7 项。
    """
    return [
        ElementRow(element_id=spec.element_id, element_name=spec.name)
        for spec in ELEMENTS
    ]


class ElementTableModel(QAbstractTableModel):
    """要素清单表模型：固定 7 行 × 5 列。

    列：确认 / 交代要素 / 判定 / 原话秒数 / 依据。
    """

    HEADERS = ("已确认", "交代要素", "判定", "原话秒数", "依据")

    COL_CONFIRM = 0
    COL_ELEMENT = 1
    COL_VERDICT = 2
    COL_SECONDS = 3
    COL_BASIS = 4

    def __init__(self, rows: Optional[Sequence[ElementRow]] = None, parent=None):
        super().__init__(parent)
        self._rows: List[ElementRow] = list(rows) if rows is not None else default_element_rows()

    # -- 基础接口 ---------------------------------------------------------
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: int, role: int = Qt.DisplayRole):
        if orientation != Qt.Horizontal or role != Qt.DisplayRole:
            return None
        return self.HEADERS[section]

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.NoItemFlags
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() == self.COL_CONFIRM:
            return base | Qt.ItemIsUserCheckable
        return base

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = index.column()

        if role == Qt.DisplayRole:
            if column == self.COL_ELEMENT:
                return row.element_name
            if column == self.COL_VERDICT:
                return verdict_style(row.verdict).label
            if column == self.COL_SECONDS:
                return row.seconds
            if column == self.COL_BASIS:
                return row.basis_ref
            return ""

        if role == Qt.CheckStateRole and column == self.COL_CONFIRM:
            return Qt.Checked if row.confirmed else Qt.Unchecked

        if role == VerdictRole:
            return row.verdict

        if role == ElementIdRole:
            return row.element_id

        if role == SecondsRole:
            return row.seconds

        if role == BasisRole:
            return row.basis_ref

        if role == ApplicableRole:
            return row.applicable

        if role == Qt.DecorationRole and column == self.COL_VERDICT:
            return theme.icon(verdict_style(row.verdict).icon)

        if role == Qt.ToolTipRole:
            return self._tooltip(row)

        if role == Qt.TextAlignmentRole and column == self.COL_SECONDS:
            return int(Qt.AlignRight | Qt.AlignVCenter)

        if role == Qt.FontRole and column == self.COL_SECONDS:
            return theme.numeric_font()

        if role == Qt.ForegroundRole and column == self.COL_VERDICT:
            if not row.applicable:
                return theme.color("color.text-placeholder")
            return theme.color(verdict_style(row.verdict).foreground_token)

        return None

    def setData(self, index: QModelIndex, value, role: int = Qt.EditRole) -> bool:
        if role == Qt.CheckStateRole and index.column() == self.COL_CONFIRM:
            row = self._rows[index.row()]
            row.confirmed = value == Qt.Checked
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False

    # -- 对外接口 ---------------------------------------------------------
    def rows(self) -> List[ElementRow]:
        return list(self._rows)

    def set_rows(self, rows: Sequence[ElementRow]) -> None:
        """整表替换（判定结果落地时调用）。"""
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def verdict_counts(self) -> dict:
        """四值计数，供顶部汇总条使用。"""
        counts = {"hit": 0, "miss": 0, "unknown": 0, "conflict": 0}
        for row in self._rows:
            if not row.applicable:
                continue
            counts[row.verdict] = counts.get(row.verdict, 0) + 1
        counts["total"] = sum(counts[key] for key in ("hit", "miss", "unknown", "conflict"))
        return counts

    def undecided_elements(self) -> List[str]:
        """尚未判定的要素名（写回 gating 用；判定逻辑本身在任务 37 落地）。"""
        return [
            row.element_name
            for row in self._rows
            if row.applicable and row.verdict == DEFAULT_VERDICT
        ]

    @staticmethod
    def _tooltip(row: ElementRow) -> str:
        parts = [f"{row.element_name}：{verdict_style(row.verdict).label}"]
        if row.evidence_text:
            parts.append(f"原话：{row.evidence_text}")
        if row.basis_ref:
            parts.append(f"依据：{row.basis_ref}")
        if row.note:
            parts.append(row.note)
        return "\n".join(parts)


# --------------------------------------------------------------------------- 话轮时间轴


@dataclass
class TurnRow:
    """一句话轮在时间轴上的一行。"""

    turn_id: str
    spk: str
    text: str
    start_ms: int
    end_ms: int
    role: str = "unknown"


class TurnTimelineModel(QAbstractTableModel):
    """话轮时间轴表模型：秒数 + 药师侧 + 患者侧（+ 角色待定）。

    角色待定那一列只在降级场景出现（说话人分离不可用或置信度不足），
    把这类话轮单独放一栏，不塞进药师侧也不塞进患者侧 ——
    猜错一边比明说「还不知道」危险。
    """

    HEADERS = ("秒", "药师侧", "患者侧", "角色待定")

    COL_SECONDS = 0
    COL_PHARMACIST = 1
    COL_PATIENT = 2
    COL_UNRESOLVED = 3

    def __init__(self, rows: Optional[Sequence[TurnRow]] = None, parent=None):
        super().__init__(parent)
        self._rows: List[TurnRow] = sorted(rows or [], key=lambda item: item.start_ms)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: int, role: int = Qt.DisplayRole):
        if orientation != Qt.Horizontal or role != Qt.DisplayRole:
            return None
        return self.HEADERS[section]

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = index.column()

        if role == Qt.DisplayRole:
            if column == self.COL_SECONDS:
                return format_seconds(row.start_ms)
            if column == self.COL_PHARMACIST:
                return row.text if row.role == "pharmacist" else ""
            if column == self.COL_PATIENT:
                return row.text if row.role == "patient" else ""
            if column == self.COL_UNRESOLVED:
                return row.text if row.role not in ("pharmacist", "patient") else ""
            return ""

        if role == SpeakerRole:
            return row.role

        if role == Qt.TextAlignmentRole and column == self.COL_SECONDS:
            return int(Qt.AlignRight | Qt.AlignVCenter)

        if role == Qt.FontRole and column == self.COL_SECONDS:
            return theme.numeric_font()

        if role == Qt.ForegroundRole and column == self.COL_UNRESOLVED:
            return theme.color("color.text-placeholder")

        if role == Qt.ToolTipRole:
            return "%s（%s）%s" % (format_seconds(row.start_ms), row.spk, row.text)

        return None

    def set_rows(self, rows: Sequence[TurnRow]) -> None:
        self.beginResetModel()
        self._rows = sorted(rows, key=lambda item: item.start_ms)
        self.endResetModel()

    def rows(self) -> List[TurnRow]:
        return list(self._rows)

    def role_counts(self) -> dict:
        counts = {"pharmacist": 0, "patient": 0, "unknown": 0}
        for row in self._rows:
            key = row.role if row.role in counts else "unknown"
            counts[key] += 1
        return counts
