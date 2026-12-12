"""外发配置面：三个端点的地址与凭据只从环境变量读，代码内无硬编码。

三个出站端点（ASR / HIS / 药房写回）与模型网关的地址、凭据、超时全部走
``.env`` 或系统环境变量。缺任何一项时 :meth:`Settings.require` 明确报错并指出
变量名，绝不静默用默认值连错地址 —— 窗口工位机在无外网的内网里，连错地址会
让整笔核对静默失败，比直接报错危险得多。

本轮**不实连**院内端点；但配置面、请求字段规范与客户端代码都是真实的，
测试替身只出现在 tests/ 数据层，不是默认启动路径。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .errors import ConfigMissing

#: 环境变量名（对外契约，README / 契约文档引用这些名字）
ENV_ASR_BASE_URL = "ASR_BASE_URL"
ENV_ASR_API_KEY = "ASR_API_KEY"
ENV_ASR_MODEL = "ASR_MODEL"
ENV_ASR_TIMEOUT = "ASR_TIMEOUT"
ENV_HIS_BASE_URL = "HIS_BASE_URL"
ENV_HIS_API_TOKEN = "HIS_API_TOKEN"
ENV_PHARMACY_BASE_URL = "PHARMACY_BASE_URL"
ENV_PHARMACY_TOKEN = "PHARMACY_TOKEN"
ENV_MODEL_BASE_URL = "MODEL_BASE_URL"
ENV_MODEL_API_KEY = "MODEL_API_KEY"
ENV_MODEL_NAME = "MODEL_NAME"
ENV_MODEL_TIMEOUT = "MODEL_TIMEOUT"
ENV_INBOX_DIR = "INBOX_DIR"
ENV_DB_PATH = "DB_PATH"

DEFAULT_ASR_MODEL = "sensevoice"
DEFAULT_MODEL_NAME = "qwen-plus"
DEFAULT_ASR_TIMEOUT = 30.0
DEFAULT_MODEL_TIMEOUT = 30.0
DEFAULT_DB_PATH = "~/.pharmcounsel/state.db"
DEFAULT_INBOX_DIR = "inbox"


def _get(name: str, default: Optional[str] = None) -> Optional[str]:
    """读环境变量；空串视为未设置。"""
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def _get_float(name: str, default: float) -> float:
    raw = _get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass
class Settings:
    """一次运行所需的全部外部配置。"""

    asr_base_url: str = ""
    asr_api_key: str = ""
    asr_model: str = DEFAULT_ASR_MODEL
    asr_timeout: float = DEFAULT_ASR_TIMEOUT
    his_base_url: str = ""
    his_api_token: str = ""
    pharmacy_base_url: str = ""
    pharmacy_token: str = ""
    model_base_url: str = ""
    model_api_key: str = ""
    model_name: str = DEFAULT_MODEL_NAME
    model_timeout: float = DEFAULT_MODEL_TIMEOUT
    inbox_dir: str = DEFAULT_INBOX_DIR
    db_path: str = DEFAULT_DB_PATH

    @classmethod
    def from_env(cls, environ: Optional[Dict[str, str]] = None) -> "Settings":
        """从环境变量组装配置。

        ``environ`` 参数只为测试注入用，生产走 ``os.environ``。
        """
        source = environ if environ is not None else dict(os.environ)

        def read(name: str, default: Optional[str] = None) -> Optional[str]:
            value = source.get(name)
            if value is None or not value.strip():
                return default
            return value.strip()

        def read_float(name: str, default: float) -> float:
            raw = read(name)
            if raw is None:
                return default
            try:
                return float(raw)
            except ValueError:
                return default

        return cls(
            asr_base_url=read(ENV_ASR_BASE_URL, "") or "",
            asr_api_key=read(ENV_ASR_API_KEY, "") or "",
            asr_model=read(ENV_ASR_MODEL, DEFAULT_ASR_MODEL) or DEFAULT_ASR_MODEL,
            asr_timeout=read_float(ENV_ASR_TIMEOUT, DEFAULT_ASR_TIMEOUT),
            his_base_url=read(ENV_HIS_BASE_URL, "") or "",
            his_api_token=read(ENV_HIS_API_TOKEN, "") or "",
            pharmacy_base_url=read(ENV_PHARMACY_BASE_URL, "") or "",
            pharmacy_token=read(ENV_PHARMACY_TOKEN, "") or "",
            model_base_url=read(ENV_MODEL_BASE_URL, "") or "",
            model_api_key=read(ENV_MODEL_API_KEY, "") or "",
            model_name=read(ENV_MODEL_NAME, DEFAULT_MODEL_NAME) or DEFAULT_MODEL_NAME,
            model_timeout=read_float(ENV_MODEL_TIMEOUT, DEFAULT_MODEL_TIMEOUT),
            inbox_dir=read(ENV_INBOX_DIR, DEFAULT_INBOX_DIR) or DEFAULT_INBOX_DIR,
            db_path=read(ENV_DB_PATH, DEFAULT_DB_PATH) or DEFAULT_DB_PATH,
        )

    def require(self, *names: str) -> None:
        """校验指定配置存在，缺失则报出变量名。

        用法：``settings.require("asr_base_url", "asr_api_key")``。
        """
        missing: List[str] = []
        for name in names:
            value = getattr(self, name, None)
            if value is None or (isinstance(value, str) and not value.strip()):
                missing.append(ENV_NAMES.get(name, name.upper()))
        if missing:
            raise ConfigMissing(
                "缺少必需的环境变量：" + "、".join(missing),
                missing=",".join(missing),
            )

    @property
    def asr_endpoint(self) -> str:
        """OpenAI 兼容转写端点（拼好，供客户端与契约文档引用）。"""
        return self.asr_base_url.rstrip("/") + "/v1/audio/transcriptions"

    @property
    def his_endpoint(self) -> str:
        return self.his_base_url.rstrip("/") + "/api/v1/pharmacy/dispenses"

    @property
    def pharmacy_endpoint(self) -> str:
        return self.pharmacy_base_url.rstrip("/") + "/api/v1/counsel-records"

    def db_path_expanded(self) -> Path:
        return Path(self.db_path).expanduser()


#: 字段名 → 环境变量名（供 require 报错与文档生成共用）
ENV_NAMES: Dict[str, str] = {
    "asr_base_url": ENV_ASR_BASE_URL,
    "asr_api_key": ENV_ASR_API_KEY,
    "asr_model": ENV_ASR_MODEL,
    "asr_timeout": ENV_ASR_TIMEOUT,
    "his_base_url": ENV_HIS_BASE_URL,
    "his_api_token": ENV_HIS_API_TOKEN,
    "pharmacy_base_url": ENV_PHARMACY_BASE_URL,
    "pharmacy_token": ENV_PHARMACY_TOKEN,
    "model_base_url": ENV_MODEL_BASE_URL,
    "model_api_key": ENV_MODEL_API_KEY,
    "model_name": ENV_MODEL_NAME,
    "model_timeout": ENV_MODEL_TIMEOUT,
    "inbox_dir": ENV_INBOX_DIR,
    "db_path": ENV_DB_PATH,
}


def load_dotenv(path: str | Path) -> None:
    """极简 .env 加载器：只填未设置的环境变量，不覆盖系统环境。

    院内工位机的凭据由信息科注入系统环境，``.env`` 只是本地开发的便利，
    优先级低于系统环境 —— 避免仓库里的示例值覆盖真实凭据。
    """
    target = Path(path)
    if not target.is_file():
        return
    for line in target.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        key, _, value = raw.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and os.environ.get(key) in (None, ""):
            os.environ[key] = value
