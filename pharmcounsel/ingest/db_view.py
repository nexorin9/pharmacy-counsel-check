"""取数形态一：HIS 门诊药房发药视图（Oracle 只读 SQL）。

真实院内是 Oracle 只读账号 + 视图（如 ``V_PHARMACY_DISPENSE``）。本模块保留
真实连接串代码路径：``HIS_DB_DSN`` / ``HIS_DB_USER`` / ``HIS_DB_PASSWORD`` 只从
环境变量读，缺任一项即 :class:`ConfigMissing`，绝不静默用默认值连错库。
生产环境用 ``oracledb.connect(...)``；本轮不实连院内端点，测试用 sqlite3
只读视图模拟（``HIS_DB_SQLITE_PATH``），两种路径走同一个字段归一函数，
产物与文件投递 / 正式接口逐字段相等。

五条失败路径各自独立错误码，互不串味：
    连不上          -> DB_CONNECTION_FAILED
    视图不存在      -> DB_VIEW_NOT_FOUND
    字段改名/缺列   -> INGEST_SCHEMA_ERROR（列出实际列名）
    无视图权限      -> DB_PERMISSION_DENIED
    会话非 UTF-8    -> DB_ENCODING_ERROR
"""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..errors import ConfigMissing, PharmCounselError
from ..models import DispenseRecord
from .dispense_fields import map_columns, record_from_row

#: 连接串与凭据只从环境变量读；sqlite 路径仅用于本机只读视图模拟
ENV_HIS_DB_DSN = "HIS_DB_DSN"
ENV_HIS_DB_USER = "HIS_DB_USER"
ENV_HIS_DB_PASSWORD = "HIS_DB_PASSWORD"
ENV_HIS_DB_VIEW = "HIS_DB_VIEW"
ENV_HIS_DB_SQLITE_PATH = "HIS_DB_SQLITE_PATH"
ENV_NLS_LANG = "NLS_LANG"

DEFAULT_VIEW = "V_PHARMACY_DISPENSE"
_VIEW_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$#]*(\.[A-Za-z_][A-Za-z0-9_$#]*)*$")


class DbViewError(PharmCounselError):
    """数据库视图取数的产品错误基类。"""


class DbConnectionFailed(DbViewError):
    code = "DB_CONNECTION_FAILED"


class DbViewNotFound(DbViewError):
    code = "DB_VIEW_NOT_FOUND"


class DbPermissionDenied(DbViewError):
    code = "DB_PERMISSION_DENIED"


class DbEncodingError(DbViewError):
    code = "DB_ENCODING_ERROR"


@dataclass
class DbViewConfig:
    """只读视图连接配置。``from_env`` 是生产入口，测试可直接构造。"""

    dsn: str = ""
    user: str = ""
    password: str = ""
    view: str = DEFAULT_VIEW
    sqlite_path: str = ""
    nls_lang: str = ""

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> "DbViewConfig":
        source = environ if environ is not None else os.environ

        def read(name: str, default: str = "") -> str:
            value = source.get(name)
            return (value or default).strip()

        return cls(
            dsn=read(ENV_HIS_DB_DSN),
            user=read(ENV_HIS_DB_USER),
            password=read(ENV_HIS_DB_PASSWORD),
            view=read(ENV_HIS_DB_VIEW, DEFAULT_VIEW),
            sqlite_path=read(ENV_HIS_DB_SQLITE_PATH),
            nls_lang=read(ENV_NLS_LANG),
        )


def _check_encoding(config: DbViewConfig) -> None:
    """NLS_LANG 非 UTF-8 会让药品名乱码，必须在查询前拦下。"""
    lang = config.nls_lang.strip()
    if not lang:
        return
    normalized = lang.upper().replace("-", "").replace("_", "")
    if "UTF8" not in normalized:
        raise DbEncodingError(
            "会话字符集非 UTF-8，药品名会乱码；请将 NLS_LANG 设为 *.UTF8（如 AMERICAN_AMERICA.AL32UTF8）",
            nls_lang=lang,
        )


def _safe_view(name: str) -> str:
    """视图名来自环境变量，先做白名单校验再拼进 SQL，杜绝注入。"""
    if not _VIEW_NAME_RE.match(name):
        raise DbViewNotFound("视图名不合法，拒绝拼接进 SQL", view=name)
    return name


def _connect(config: DbViewConfig) -> Any:
    """Oracle 真实路径优先；sqlite 只读路径用于本机模拟。"""
    if config.dsn:
        try:
            import oracledb  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DbConnectionFailed(
                "未安装 oracledb 驱动，无法连接 Oracle 只读视图",
                dsn=config.dsn,
            ) from exc
        try:
            # 真实出站：只读账号 + 视图，凭据来自环境变量，不落日志。
            return oracledb.connect(user=config.user, password=config.password, dsn=config.dsn)
        except Exception as exc:  # noqa: BLE001 - 驱动异常统一转成产品错误码
            raise DbConnectionFailed("Oracle 只读视图连接失败", dsn=config.dsn) from exc

    if config.sqlite_path:
        target = Path(config.sqlite_path).expanduser()
        if not target.is_file():
            raise DbConnectionFailed("本地只读视图数据库文件不存在", path=str(target))
        try:
            return sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        except sqlite3.Error as exc:
            raise DbConnectionFailed("本地只读视图连接失败", path=str(target)) from exc

    raise ConfigMissing(
        "缺少数据库连接配置：" + "、".join((ENV_HIS_DB_DSN, ENV_HIS_DB_SQLITE_PATH)),
        missing=f"{ENV_HIS_DB_DSN},{ENV_HIS_DB_SQLITE_PATH}",
    )


def _translate_db_error(exc: BaseException, view: str) -> PharmCounselError:
    text = str(exc)
    upper = text.upper()
    if "NO SUCH TABLE" in upper or "NO SUCH VIEW" in upper or "ORA-00942" in upper:
        return DbViewNotFound("发药视图不存在", view=view, detail=text[:200])
    if (
        "NOT AUTHORIZED" in upper
        or "ORA-01031" in upper
        or "INSUFFICIENT PRIVILEGES" in upper
        or "PERMISSION DENIED" in upper
        or "PROHIBITED" in upper
    ):
        return DbPermissionDenied("只读账号无权访问发药视图", view=view, detail=text[:200])
    return DbConnectionFailed("发药视图查询失败", view=view, detail=text[:200])


def _decode_bytes(value: Any) -> Any:
    """驱动返回 bytes 时强制 UTF-8 解码，坏字节直接报编码错误。"""
    if isinstance(value, (bytes, bytearray)):
        try:
            return bytes(value).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DbEncodingError("视图返回的文本不是合法 UTF-8，药品名可能乱码") from exc
    return value


def _row_dict(names: Sequence[str], row: Sequence[Any]) -> Dict[str, Any]:
    return {name: _decode_bytes(value) for name, value in zip(names, row)}


def read_dispenses_from_view(
    config: Optional[DbViewConfig] = None,
    *,
    connection: Any = None,
) -> List[DispenseRecord]:
    """从只读视图取发药明细，产出统一结构。

    ``connection`` 仅用于测试注入（如用 sqlite authorizer 模拟无权限），
    生产路径由 :func:`_connect` 按 env 建连。
    """
    cfg = config or DbViewConfig.from_env()
    _check_encoding(cfg)
    view = _safe_view(cfg.view)

    conn = connection if connection is not None else _connect(cfg)
    own_connection = connection is None
    try:
        cursor = conn.cursor()
        # 先取零行结果集拿列名：列名不在白名单 -> 字段缺失（列出实际列名）
        try:
            cursor.execute(f"SELECT * FROM {view} WHERE 1=0")
            names = [description[0] for description in (cursor.description or [])]
        except Exception as exc:  # noqa: BLE001 - 驱动异常统一翻译
            raise _translate_db_error(exc, view) from exc

        mapping = map_columns(names, strict=True, source=view)

        try:
            cursor.execute(f"SELECT * FROM {view}")
            rows = cursor.fetchall()
        except Exception as exc:  # noqa: BLE001 - 驱动异常统一翻译
            raise _translate_db_error(exc, view) from exc

        return [
            record_from_row(_row_dict(names, row), mapping, source=view)
            for row in rows
        ]
    finally:
        if own_connection:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - 关闭失败不影响已取到的数据
                pass


__all__ = [
    "ENV_HIS_DB_DSN",
    "ENV_HIS_DB_USER",
    "ENV_HIS_DB_PASSWORD",
    "ENV_HIS_DB_VIEW",
    "ENV_HIS_DB_SQLITE_PATH",
    "ENV_NLS_LANG",
    "DEFAULT_VIEW",
    "DbViewConfig",
    "DbViewError",
    "DbConnectionFailed",
    "DbViewNotFound",
    "DbPermissionDenied",
    "DbEncodingError",
    "read_dispenses_from_view",
]
