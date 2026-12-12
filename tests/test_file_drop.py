"""Task 21：文件投递 adapter 的多表头 / GB18030 / 脏行路径。"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from pharmcounsel.errors import IngestSchemaError
from pharmcounsel.ingest.file_drop import read_dispense_file_drop

SAMPLES = Path(__file__).resolve().parent / "samples"


@pytest.fixture
def tmp_path():
    return Path(tempfile.mkdtemp(prefix="pcc-filedrop-"))


def test_正常xlsx_五条记录与脏行原因():
    result = read_dispense_file_drop(SAMPLES / "pharmacy_dispense_sample.xlsx")
    assert len(result.records) == 5
    assert result.skipped_count == 2
    assert [row.reason for row in result.skipped] == ["MISSING_DISPENSE_NO", "BAD_DISPENSE_TIME"]
    assert [row.row for row in result.skipped] == [7, 9]
    assert "发药单号" in result.skipped[0].detail
    assert "待补录" in result.skipped[1].detail


def test_合并单元格与多表头_ⅡⅢ字符不丢(tmp_path):
    target = tmp_path / "merged.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["门诊药房发药明细导出（Ⅱ类／Ⅲ类药品）"] + [None] * 9)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=10)
    ws.append(["单据信息", None, None, "药品信息", None, None, None, "医保信息", None, "发药信息"])
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=3)
    ws.merge_cells(start_row=2, start_column=4, end_row=2, end_column=7)
    ws.append([
        "发药单号", "处方号", "药品编码", "药品名称", "规格", "数量",
        "医保类别", "乙类先行自付比例", "窗口号", "发药时间",
    ])
    ws.append([
        "FY-Ⅱ-001", "CF-1", "XJ01", "注射用青霉素Ⅱ", "0.5g", "1",
        "乙类", "0.10", "W01", "2026-11-20 09:00:00",
    ])
    ws.append([
        "FY-Ⅲ-002", "CF-2", "XJ02", "Ⅲ类敷料", "10cm", "2",
        "甲类", "0.00", "W01", "2026-11-20 09:01:00",
    ])
    wb.save(target)

    result = read_dispense_file_drop(target)
    assert [record.dispense_no for record in result.records] == ["FY-Ⅱ-001", "FY-Ⅲ-002"]
    assert [record.drug_name for record in result.records] == ["注射用青霉素Ⅱ", "Ⅲ类敷料"]
    assert result.records[0].pre_pay_ratio == 0.1


def test_GB18030生僻字按编码回退读取(tmp_path):
    target = tmp_path / "gb18030.csv"
    header = "发药单号,处方号,药品编码,药品名称,规格,数量,医保类别,自付比例,窗口号,发药时间\n"
    body = "FY-GB-1,CF-1,XR0502,维生素B₂片,10mg*100片,1,甲类,0.00,W05,2026-11-20 10:02:11\n"
    target.write_bytes((header + body).encode("gb18030"))

    result = read_dispense_file_drop(target)
    assert result.encoding == "gb18030"
    assert result.records[0].drug_name == "维生素B₂片"


def test_列名随版本改_院内别名仍可映射(tmp_path):
    target = tmp_path / "renamed_headers.csv"
    target.write_text(
        "发药号,处方单号,药品代码,药品名,规格型号,发药量,医保分类,先行自付比例,发药窗口,发药日期\n"
        "FY-ALT-1,CF-1,XJ01,阿莫西林胶囊,0.25g,2,乙类,0.10,W02,2026-11-20 08:00:00\n",
        encoding="utf-8",
    )
    result = read_dispense_file_drop(target)
    record = result.records[0]
    assert record.dispense_no == "FY-ALT-1"
    assert record.drug_code == "XJ01"
    assert record.insurance_class == "乙类"
    assert record.pre_pay_ratio == 0.1
    assert record.window_id == "W02"


def test_缺列报缺哪列并列出实际列名(tmp_path):
    target = tmp_path / "missing_cols.csv"
    target.write_text("发药单号,药品名称\nFY-1,阿莫西林胶囊\n", encoding="utf-8")
    with pytest.raises(IngestSchemaError) as excinfo:
        read_dispense_file_drop(target)
    error = excinfo.value
    assert error.code == "INGEST_SCHEMA_ERROR"
    assert "window_id" in error.message and "dispense_time" in error.message
    assert "发药单号" in error.context["actual_columns"]


def test_脏行跳过计数与逐行原因(tmp_path):
    target = tmp_path / "dirty.csv"
    target.write_text(
        "发药单号,药品名称,窗口号,发药时间\n"
        ",空单号,W01,2026-11-20 09:00:00\n"
        "FY-BAD,坏时间,W01,待补录\n"
        "FY-OK,阿莫西林胶囊,W01,2026-11-20 09:05:00\n",
        encoding="utf-8",
    )
    result = read_dispense_file_drop(target)
    assert [record.dispense_no for record in result.records] == ["FY-OK"]
    assert result.skipped_count == 2
    assert [row.row for row in result.skipped] == [2, 3]
    assert [row.reason for row in result.skipped] == ["MISSING_DISPENSE_NO", "BAD_DISPENSE_TIME"]
    assert "待补录" in result.skipped[1].detail


def test_不支持的扩展名明确报错(tmp_path):
    target = tmp_path / "dispense.pdf"
    target.write_bytes(b"%PDF")
    with pytest.raises(IngestSchemaError) as excinfo:
        read_dispense_file_drop(target)
    assert "不支持" in excinfo.value.message
