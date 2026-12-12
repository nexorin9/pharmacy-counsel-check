"""Task 23：三形态取数一致性的守门断言。

同一份发药明细样例分别走数据库视图 / 文件投递 / 正式接口三条路，
逐字段比对 DispenseRecord；三种失败路径的错误码互不串味。
本文件是后续任何取数改动的守门测试，不允许为了让某条路通过而放宽字段断言。
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest
import requests

@pytest.fixture
def tmp_path():
    return Path(tempfile.mkdtemp(prefix="pcc-conformance-"))

from pharmcounsel.config import Settings
from pharmcounsel.errors import IngestSchemaError
from pharmcounsel.ingest.db_view import (
    DEFAULT_VIEW,
    DbConnectionFailed,
    DbViewConfig,
    read_dispenses_from_view,
)
from pharmcounsel.ingest.dispense_fields import DISPENSE_FIELDS
from pharmcounsel.ingest.file_drop import read_dispense_file_drop
from pharmcounsel.ingest.http_api import HisApiReceiptError, HisApiTimeout, read_dispenses_http
from pharmcounsel.models import DispenseRecord

SAMPLES = Path(__file__).resolve().parent / "samples"
DISPENSE_XLSX = SAMPLES / "pharmacy_dispense_sample.xlsx"
COLUMNS = (
    "DISPENSE_NO", "DRUG_CODE", "DRUG_NAME", "SPEC", "QTY",
    "INSURANCE_CLASS", "PRE_PAY_RATIO", "PRESCRIPTION_NO", "WINDOW_ID", "DISPENSE_TIME",
)


def _expected():
    return read_dispense_file_drop(DISPENSE_XLSX).records


def _db_view(tmp_path: Path, *, rename_insurance: bool = False) -> Path:
    target = tmp_path / ("conformance_renamed.db" if rename_insurance else "conformance.db")
    columns = list(COLUMNS)
    if rename_insurance:
        columns[columns.index("INSURANCE_CLASS")] = "YBLX"
    conn = sqlite3.connect(target)
    try:
        conn.execute("CREATE TABLE T (" + ",".join(f'"{c}" TEXT' for c in columns) + ")")
        for record in _expected():
            conn.execute(
                "INSERT INTO T VALUES (" + ",".join("?" for _ in columns) + ")",
                (
                    record.dispense_no, record.drug_code, record.drug_name, record.spec, record.qty,
                    record.insurance_class,
                    "" if record.pre_pay_ratio is None else str(record.pre_pay_ratio),
                    record.prescription_no, record.window_id,
                    record.dispense_time.strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
        conn.execute(f'CREATE VIEW "{DEFAULT_VIEW}" AS SELECT * FROM T')
        conn.commit()
    finally:
        conn.close()
    return target


class _Response:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


class _Session:
    def __init__(self, payload):
        self.payload = payload

    def get(self, url, params=None, headers=None, timeout=None):
        return _Response(self.payload)


def _http_payload(*, receipt_code=0) -> dict:
    items = []
    for record in _expected():
        data = record.model_dump()
        data["dispense_time"] = record.dispense_time.strftime("%Y-%m-%d %H:%M:%S")
        items.append(data)
    return {"code": receipt_code, "message": "biz error", "data": {"items": items, "has_more": False}}


def test_三形态逐字段相等(tmp_path):
    db = _db_view(tmp_path)
    from_db = read_dispenses_from_view(DbViewConfig(sqlite_path=str(db)))
    from_file = read_dispense_file_drop(DISPENSE_XLSX).records
    from_http = read_dispenses_http(
        "2026-11-20",
        settings=Settings(his_base_url="https://his.test", his_api_token="t0ken"),
        session=_Session(_http_payload()),
    )

    assert len(from_db) == len(from_file) == len(from_http) == 5
    for index, (db_record, file_record, http_record) in enumerate(
        zip(from_db, from_file, from_http)
    ):
        for field_name in DISPENSE_FIELDS:
            value = getattr(db_record, field_name)
            assert value == getattr(file_record, field_name), (
                f"第 {index} 笔字段 {field_name}：DB 与文件投递不等"
            )
            assert value == getattr(http_record, field_name), (
                f"第 {index} 笔字段 {field_name}：DB 与正式接口不等"
            )
        assert isinstance(db_record, DispenseRecord)


def test_失败路径错误码互不串味(tmp_path):
    db = _db_view(tmp_path)
    codes: dict[str, str] = {}

    with pytest.raises(DbConnectionFailed) as db_exc:
        read_dispenses_from_view(DbViewConfig(sqlite_path=str(tmp_path / "missing.db")))
    codes["db_down"] = db_exc.value.code

    renamed_db = _db_view(tmp_path, rename_insurance=True)
    with pytest.raises(IngestSchemaError) as schema_exc:
        read_dispenses_from_view(DbViewConfig(sqlite_path=str(renamed_db)))
    codes["db_schema"] = schema_exc.value.code

    broken_csv = tmp_path / "broken.csv"
    broken_csv.write_text("发药单号,药品名称\nFY-1,阿莫西林胶囊\n", encoding="utf-8")
    with pytest.raises(IngestSchemaError) as file_exc:
        read_dispense_file_drop(broken_csv)
    codes["file_schema"] = file_exc.value.code

    settings = Settings(his_base_url="https://his.test", his_api_token="t0ken")
    with pytest.raises(HisApiReceiptError) as receipt_exc:
        read_dispenses_http(
            "2026-11-20", settings=settings, session=_Session(_http_payload(receipt_code="E_BAD_DATE"))
        )
    codes["http_receipt"] = receipt_exc.value.code

    class TimeoutSession:
        def get(self, url, params=None, headers=None, timeout=None):
            raise requests.Timeout("slow")

    with pytest.raises(HisApiTimeout) as timeout_exc:
        read_dispenses_http("2026-11-20", settings=settings, session=TimeoutSession())
    codes["http_timeout"] = timeout_exc.value.code

    assert codes == {
        "db_down": "DB_CONNECTION_FAILED",
        "db_schema": "INGEST_SCHEMA_ERROR",
        "file_schema": "INGEST_SCHEMA_ERROR",
        "http_receipt": "HIS_API_RECEIPT_ERROR",
        "http_timeout": "HIS_API_TIMEOUT",
    }, "失败路径不得串味：连不上不能报缺列，回执错不能报超时"
    assert "YBLX" in schema_exc.value.context["actual_columns"]
    assert "window_id" in file_exc.value.context["missing"]


def test_脏行不混入任何形态(tmp_path):
    db = _db_view(tmp_path)
    file_result = read_dispense_file_drop(DISPENSE_XLSX)
    from_db = read_dispenses_from_view(DbViewConfig(sqlite_path=str(db)))
    from_http = read_dispenses_http(
        "2026-11-20",
        settings=Settings(his_base_url="https://his.test", his_api_token="t0ken"),
        session=_Session(_http_payload()),
    )
    assert {record.dispense_no for record in from_db} == {record.dispense_no for record in from_http}
    assert "FY20261120005" not in {record.dispense_no for record in from_db}  # 坏时间行
    assert len(from_db) == len(file_result.records) == 5
