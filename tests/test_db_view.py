"""Task 20：数据库视图 adapter 的五条真实失败路径。"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest

# 沙箱 shim 对已存在的 pytest 默认 tmp 根目录 mkdir(exist_ok=True) 会误报 EEXIST，
# 这里用唯一新目录替代内建 tmp_path，断言逻辑不受影响。
@pytest.fixture
def tmp_path():
    return Path(tempfile.mkdtemp(prefix="pcc-dbview-"))

from pharmcounsel.config import ConfigMissing
from pharmcounsel.errors import IngestSchemaError
from pharmcounsel.ingest.db_view import (
    DEFAULT_VIEW,
    ENV_HIS_DB_DSN,
    ENV_HIS_DB_PASSWORD,
    ENV_HIS_DB_USER,
    ENV_HIS_DB_VIEW,
    DbConnectionFailed,
    DbEncodingError,
    DbPermissionDenied,
    DbViewConfig,
    DbViewNotFound,
    read_dispenses_from_view,
)
from pharmcounsel.ingest.file_drop import read_dispense_file_drop

SAMPLES = Path(__file__).resolve().parent / "samples"
DB_COLUMNS = (
    "DISPENSE_NO", "DRUG_CODE", "DRUG_NAME", "SPEC", "QTY",
    "INSURANCE_CLASS", "PRE_PAY_RATIO", "PRESCRIPTION_NO", "WINDOW_ID", "DISPENSE_TIME",
)


def _sample_records():
    return read_dispense_file_drop(SAMPLES / "pharmacy_dispense_sample.xlsx").records


def _make_db(tmp_path: Path, *, rename_insurance: bool = False, view: str = DEFAULT_VIEW) -> Path:
    """用 sqlite 只读视图模拟 Oracle 发药视图（测试替身只在 tests 层）。"""
    target = tmp_path / "dispense_view.db"
    columns = list(DB_COLUMNS)
    if rename_insurance:
        columns[columns.index("INSURANCE_CLASS")] = "YBLX"
    conn = sqlite3.connect(target)
    try:
        conn.execute("CREATE TABLE T_DISPENSE (" + ",".join(f'"{c}" TEXT' for c in columns) + ")")
        placeholders = ",".join("?" for _ in columns)
        for record in _sample_records():
            values = (
                record.dispense_no,
                record.drug_code,
                record.drug_name,
                record.spec,
                record.qty,
                record.insurance_class,
                "" if record.pre_pay_ratio is None else str(record.pre_pay_ratio),
                record.prescription_no,
                record.window_id,
                record.dispense_time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            conn.execute(f"INSERT INTO T_DISPENSE VALUES ({placeholders})", values)
        conn.execute(f'CREATE VIEW "{view}" AS SELECT * FROM T_DISPENSE')
        conn.commit()
    finally:
        conn.close()
    return target


def test_正常取数_与文件投递逐字段一致(tmp_path):
    db = _make_db(tmp_path)
    records = read_dispenses_from_view(DbViewConfig(sqlite_path=str(db)))
    expected = _sample_records()
    assert len(records) == len(expected) == 5
    for actual, want in zip(records, expected):
        assert actual.model_dump() == want.model_dump()


def test_连不上_数据库文件不存在报DB_CONNECTION_FAILED(tmp_path):
    with pytest.raises(DbConnectionFailed) as excinfo:
        read_dispenses_from_view(DbViewConfig(sqlite_path=str(tmp_path / "missing.db")))
    assert excinfo.value.code == "DB_CONNECTION_FAILED"


def test_缺连接配置报CONFIG_MISSING():
    with pytest.raises(ConfigMissing) as excinfo:
        read_dispenses_from_view(DbViewConfig())
    assert "HIS_DB_DSN" in str(excinfo.value)


def test_字段改名_报INGEST_SCHEMA_ERROR并列出实际列名(tmp_path):
    db = _make_db(tmp_path, rename_insurance=True)
    with pytest.raises(IngestSchemaError) as excinfo:
        read_dispenses_from_view(DbViewConfig(sqlite_path=str(db)))
    error = excinfo.value
    assert error.code == "INGEST_SCHEMA_ERROR"
    assert "insurance_class" in error.message
    assert "YBLX" in error.context["actual_columns"], "字段改名必须列出实际列名"


def test_视图不存在_报DB_VIEW_NOT_FOUND(tmp_path):
    db = _make_db(tmp_path)
    with pytest.raises(DbViewNotFound) as excinfo:
        read_dispenses_from_view(DbViewConfig(sqlite_path=str(db), view="V_NOT_EXIST"))
    assert excinfo.value.code == "DB_VIEW_NOT_FOUND"


def test_无视图权限_报DB_PERMISSION_DENIED(tmp_path):
    db = _make_db(tmp_path)
    conn = sqlite3.connect(db)

    def deny(action, arg1, arg2, dbname, trigger):
        if action == sqlite3.SQLITE_READ and arg1 == DEFAULT_VIEW:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(deny)
    try:
        with pytest.raises(DbPermissionDenied) as excinfo:
            read_dispenses_from_view(
                DbViewConfig(sqlite_path=str(db)),
                connection=conn,
            )
        assert excinfo.value.code == "DB_PERMISSION_DENIED"
    finally:
        conn.close()


def test_会话编码非UTF8_报DB_ENCODING_ERROR(tmp_path):
    db = _make_db(tmp_path)
    with pytest.raises(DbEncodingError) as excinfo:
        read_dispenses_from_view(
            DbViewConfig(sqlite_path=str(db), nls_lang="SIMPLIFIED CHINESE_CHINA.ZHS16GBK")
        )
    assert excinfo.value.code == "DB_ENCODING_ERROR"
    assert "NLS_LANG" in excinfo.value.message


def test_视图文本非UTF8字节_报DB_ENCODING_ERROR(tmp_path):
    target = tmp_path / "bad_encoding.db"
    conn = sqlite3.connect(target)
    try:
        conn.execute(
            "CREATE TABLE T_DISPENSE (" + ",".join(f'"{c}" TEXT' for c in DB_COLUMNS) + ")"
        )
        record = _sample_records()[0]
        conn.execute(
            "INSERT INTO T_DISPENSE VALUES (" + ",".join("?" for _ in DB_COLUMNS) + ")",
            (
                record.dispense_no,
                record.drug_code,
                b"\xb0\xae\xcb\xd3",
                record.spec,
                record.qty,
                record.insurance_class,
                "0.0",
                record.prescription_no,
                record.window_id,
                record.dispense_time.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.execute(f'CREATE VIEW "{DEFAULT_VIEW}" AS SELECT * FROM T_DISPENSE')
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(DbEncodingError) as excinfo:
        read_dispenses_from_view(DbViewConfig(sqlite_path=str(target)))
    assert excinfo.value.code == "DB_ENCODING_ERROR"


def test_连接串与凭据只从env读():
    config = DbViewConfig.from_env(
        {
            ENV_HIS_DB_DSN: "his-scan:1521/hisdb",
            ENV_HIS_DB_USER: "pharm_ro",
            ENV_HIS_DB_PASSWORD: "secret",
            ENV_HIS_DB_VIEW: "V_RX_DISPENSE",
        }
    )
    assert config.dsn == "his-scan:1521/hisdb"
    assert config.user == "pharm_ro"
    assert config.password == "secret"
    assert config.view == "V_RX_DISPENSE"
    assert DbViewConfig.from_env({}).dsn == "", "环境里没有连接串时不得有默认值"
