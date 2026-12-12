"""界面层：主屏骨架、令牌主题与状态词表。

本包只解决视觉与状态承载 —— 取数在 ``pharmcounsel.ingest``，
判定在 ``pharmcounsel.verdict``，写回在后续任务落地。
"""

from __future__ import annotations

__all__ = ["main_window", "models", "states", "theme", "widgets"]
