"""判定内核增强子包（四值判定：命中 / 漏项 / 未判定 / 冲突）。

冻结的 ``pharmcounsel/verdict.py`` 与本包同名，Python 的导入顺序会让本包目录
优先于同名模块文件。本模块不改动那个冻结文件，而是按文件路径把它加载为
``pharmcounsel._verdict_core``，再把既有公开接口原样再导出，
保证 ``from pharmcounsel.verdict import DispenseContext, judge_dispense, summarize``
的既有调用方式完全不变。

增强能力按任务拆在本包的子模块中：
dsl（要素清单 DSL）· engine（四值守卫）· slots（语义槽冲突）·
roles（说话人角色）· entity（实体与医保编码）· multi（多笔归属）·
degrade（降级矩阵）。
"""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

_CORE_PATH = Path(__file__).resolve().parent.parent / "verdict.py"
_CORE_NAME = "pharmcounsel._verdict_core"

_spec = importlib.util.spec_from_file_location(
    _CORE_NAME,
    str(_CORE_PATH),
    loader=SourceFileLoader(_CORE_NAME, str(_CORE_PATH)),
)
if _spec is None or _spec.loader is None:  # pragma: no cover - 源文件缺失属于打包错误
    raise ImportError(f"无法加载既有判定内核：{_CORE_PATH}")

_core = importlib.util.module_from_spec(_spec)
sys.modules[_CORE_NAME] = _core
_spec.loader.exec_module(_core)

# 既有公开接口原样再导出（向后兼容的唯一出口）
DispenseContext = _core.DispenseContext
judge_dispense = _core.judge_dispense
summarize = _core.summarize
RATIO_TOLERANCE_PP = _core.RATIO_TOLERANCE_PP

__all__ = [
    "DispenseContext",
    "judge_dispense",
    "summarize",
    "RATIO_TOLERANCE_PP",
]
