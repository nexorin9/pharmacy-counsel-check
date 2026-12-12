"""文本编码回退：UTF-8 / UTF-8-BOM / GB18030。

院内下发的 CSV 多为 GB18030（药品名里的「Ⅱ」「B₂」在 GB2312 下是生僻字），
按 UTF-8 硬解会炸整表。这里做有序回退，并把实际用的编码报出来。
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

from ..errors import IngestSchemaError

#: 回退顺序：先严格 UTF-8（含 BOM），再 GB18030（覆盖面最广，放最后）
ENCODING_CANDIDATES: Tuple[str, ...] = ("utf-8-sig", "utf-8", "gb18030")


def read_text_auto(path: str | Path) -> Tuple[str, str]:
    """读文本文件，返回 ``(文本, 实际编码)``。"""
    target = Path(path)
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise IngestSchemaError(f"文件不可读：{target}", path=str(target)) from exc
    if not raw:
        return "", "utf-8"
    for encoding in ENCODING_CANDIDATES:
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise IngestSchemaError(f"无法用 UTF-8/GB18030 解码：{target}", path=str(target))


def split_multi(value: str | None) -> List[str]:
    """拆多值字段：别名 / 商品名 / 储存要点共用。"""
    if not value:
        return []
    parts: List[str] = []
    buf = ""
    separators = "|;；/／,"
    for ch in value:
        if ch in separators:
            if buf.strip():
                parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts
