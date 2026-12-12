"""设计令牌的读取与解析。

真源是 ``design-system/default/tokens.json``。构建期（``scripts/build_theme.py``
生成 ``theme.qss`` / ``tokens.css`` / 图标）与运行期（界面层取色取字号）共用
这里的解析，避免两套展开逻辑走偏。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

#: 项目根目录（pharmcounsel 包的上一级）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: 令牌真源
TOKENS_PATH = PROJECT_ROOT / "design-system" / "default" / "tokens.json"

#: 令牌引用形如 ``{color.primary}``
REFERENCE_RE = re.compile(r"\{([A-Za-z0-9_.\-]+)\}")


def flatten_tokens(tokens: Dict[str, Any]) -> Dict[str, str]:
    """把令牌树压成 ``组.键 -> 值`` 的扁平表（顺序稳定，便于生成物 diff）。

    两遍解析：先解出不含引用的叶子，再解引用型叶子（如 ``{color.success}``），
    这样引用顺序不影响结果。
    """

    leaves: Dict[str, Any] = {}

    def _walk(group: str, node: Any) -> None:
        if not isinstance(node, dict):
            return
        for key, child in node.items():
            if key.startswith("$"):
                continue
            path = f"{group}.{key}"
            if isinstance(child, dict) and "$value" in child:
                leaves[path] = child["$value"]
            else:
                _walk(path, child)

    for group, node in tokens.items():
        if group.startswith("$") or group == "meta":
            continue
        _walk(group, node)

    flat: Dict[str, str] = {}

    def _resolve(path: str, seen: frozenset) -> str:
        if path in flat:
            return flat[path]
        if path in seen:
            raise ValueError(f"令牌引用成环：{path}")
        raw = leaves[path]
        if not isinstance(raw, str):
            flat[path] = str(raw)
            return flat[path]
        missing = []

        def _sub(match: "re.Match[str]") -> str:
            ref = match.group(1)
            if ref not in leaves:
                missing.append(ref)
                return ""
            return _resolve(ref, seen | {path})

        resolved = REFERENCE_RE.sub(_sub, raw)
        if missing:
            raise KeyError(f"令牌引用未定义：{', '.join(sorted(set(missing)))}")
        if "{" in resolved or "}" in resolved:
            raise ValueError(f"令牌引用未闭合：{raw}")
        flat[path] = resolved
        return resolved

    for path in leaves:
        _resolve(path, frozenset())
    return flat


def load_tokens(path: Path = TOKENS_PATH) -> Dict[str, str]:
    """读取令牌真源并展开引用。"""
    return flatten_tokens(json.loads(path.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def tokens() -> Dict[str, str]:
    """运行期令牌表（进程内缓存）。"""
    return load_tokens()


def token(name: str) -> str:
    """取单个令牌值；名字写错立刻报错，不给默认值。"""
    return tokens()[name]
