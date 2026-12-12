"""术语热词偏置可选档（默认关闭）。

源产品的热词只作用于原生 ``/asr`` 端点；OpenAI 兼容的
``/v1/audio/transcriptions`` **不接受** ``hotwords`` 字段。本轮把热词做成
可选加速档：院内药品目录的通用名/商品名/院内码可作候选词表提升识别率，
但默认路径不依赖它，热词也不参与要素判定与医保参数取值。

契约由 :func:`assert_openai_request_has_no_hotwords` 守住；热词表缺失时
:func:`load_hotwords` 返回空列表，默认路径行为与开启前完全一致。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence

from ..errors import AsrBadResponse
from ..ingest.csv_tables import load_catalog

#: 禁止出现在 OpenAI 兼容端点请求体中的字段
FORBIDDEN_OPENAI_FIELDS = ("hotwords", "hotword")


@dataclass
class HotwordConfig:
    """热词档配置：默认关闭。"""

    enabled: bool = False
    catalog_path: str = ""
    #: 原生端点模型名；paraformer 用空格串 ``hotword``，其他用数组 ``hotwords``
    native_model: str = "paraformer"


def load_hotwords(config: HotwordConfig) -> List[str]:
    """从院内药品目录抽取候选词表（通用名/商品名/别名/院内码）。

    未开启、未配置路径或文件缺失都返回空列表，不抛错、不改变默认路径。
    """
    if not config.enabled or not config.catalog_path:
        return []
    source = Path(config.catalog_path)
    if not source.is_file():
        return []
    try:
        entries = load_catalog(source)
    except Exception:
        # 热词是加速档，目录打不开就静默退回空词表，绝不影响默认路径。
        return []
    words: List[str] = []
    seen = set()
    for entry in entries:
        candidates = [
            entry.generic_name,
            entry.hospital_code,
            *entry.brand_names,
            *entry.alias,
        ]
        for raw in candidates:
            word = str(raw or "").strip()
            if word and word not in seen:
                seen.add(word)
                words.append(word)
    return words


def native_hotword_params(
    hotwords: Sequence[str], *, model: str = "paraformer"
) -> Dict[str, object]:
    """生成**仅原生端点可用**的热词请求参数。

    原生 ``/asr`` 端点：paraformer 用 ``hotword``（空格分隔），其余模型用
    ``hotwords``（数组）。OpenAI 兼容端点没有对应参数。
    """
    words = [w.strip() for w in hotwords if str(w).strip()]
    if not words:
        return {}
    if model == "paraformer":
        return {"hotword": " ".join(words)}
    return {"hotwords": words}


def assert_openai_request_has_no_hotwords(data: Dict[str, object]) -> None:
    """契约断言：OpenAI 兼容端点请求体不得出现热词字段。"""
    present = [field for field in FORBIDDEN_OPENAI_FIELDS if field in data]
    if present:
        raise AsrBadResponse(
            "OpenAI 兼容端点不接受热词字段：" + "、".join(present),
            forbidden_fields=present,
        )


__all__ = [
    "FORBIDDEN_OPENAI_FIELDS",
    "HotwordConfig",
    "load_hotwords",
    "native_hotword_params",
    "assert_openai_request_has_no_hotwords",
]
