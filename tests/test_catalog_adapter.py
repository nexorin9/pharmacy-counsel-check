"""Task 24：药品目录 adapter 的别名 / 院内码 / 版本快照路径。"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import pytest

@pytest.fixture
def tmp_path():
    return Path(tempfile.mkdtemp(prefix="pcc-catalog-"))

from pharmcounsel.errors import IngestSchemaError
from pharmcounsel.ingest.catalog import CatalogSnapshot, load_catalog_snapshot

SAMPLES = Path(__file__).resolve().parent / "samples"


def test_正常目录_别名数组与院内码保留():
    snapshot = load_catalog_snapshot(SAMPLES / "drug_catalog_sample.csv")
    assert isinstance(snapshot, CatalogSnapshot)
    assert len(snapshot.entries) == 7
    assert snapshot.catalog_version == "2026-09-01"
    amoxicillin = snapshot.by_code["XJ0101AMXICJ025SH000123"]
    assert amoxicillin.generic_name == "阿莫西林胶囊"
    assert amoxicillin.brand_names == ["益西林", "阿莫仙"]
    assert amoxicillin.alias == ["阿莫西林", "阿莫西林胶囊"]
    assert amoxicillin.hospital_code == "YP0001"
    assert amoxicillin.catalog_version == "2026-09-01"


def test_多版本并存按生效时间取最新():
    target = Path(__file__).resolve().parent / "_multi_version_catalog.csv"
    target.write_text(
        "drug_code,generic_name,brand_names,alias,spec,hospital_code,catalog_version\n"
        "XJ01,阿莫西林胶囊,益西林,阿莫西林,0.25g,YP0001,2026-01-01\n"
        "XJ01,阿莫西林胶囊（新版）,阿莫仙,阿莫西林胶囊,0.5g,YP0009,2026-09-01\n",
        encoding="utf-8",
    )
    try:
        snapshot = load_catalog_snapshot(target)
        assert len(snapshot.entries) == 1
        entry = snapshot.entries[0]
        assert entry.generic_name == "阿莫西林胶囊（新版）"
        assert entry.hospital_code == "YP0009"
        assert entry.catalog_version == "2026-09-01"
        assert snapshot.catalog_version == "2026-09-01"
    finally:
        target.unlink()


def test_按生效日期列排序并支持as_of快照(tmp_path):
    target = tmp_path / "version_by_date.csv"
    target.write_text(
        "药品编码,通用名,商品名,别名,规格,院内码,目录版本,生效日期\n"
        "XJ01,阿莫西林胶囊,益西林,阿莫西林,0.25g,YP0001,v1,2026-01-01\n"
        "XJ01,阿莫西林胶囊,阿莫仙,阿莫西林胶囊,0.5g,YP0009,v2,2026-10-01\n",
        encoding="utf-8",
    )
    latest = load_catalog_snapshot(target)
    assert latest.entries[0].hospital_code == "YP0009"
    as_of = load_catalog_snapshot(target, as_of=date(2026, 6, 1))
    assert as_of.entries[0].hospital_code == "YP0001"
    assert as_of.catalog_version == "v1"


def test_GB18030生僻字不丢(tmp_path):
    target = tmp_path / "gb18030_catalog.csv"
    target.write_bytes(
        (
            "drug_code,generic_name,brand_names,alias,spec,hospital_code,catalog_version\n"
            "XR0502,维生素B₂片,核黄素片,维生素B2|维生素B₂,10mg*100片,YP0007,2026-09-01\n"
        ).encode("gb18030")
    )
    snapshot = load_catalog_snapshot(target)
    entry = snapshot.entries[0]
    assert entry.generic_name == "维生素B₂片"
    assert entry.alias == ["维生素B2", "维生素B₂"]


def test_缺列报缺哪列并列出实际列名(tmp_path):
    target = tmp_path / "missing_column.csv"
    target.write_text("drug_code\nXJ01\n", encoding="utf-8")
    with pytest.raises(IngestSchemaError) as excinfo:
        load_catalog_snapshot(target)
    assert "generic_name" in excinfo.value.message
    assert "drug_code" in excinfo.value.context["actual_columns"]


def test_脏行跳过计数与原因(tmp_path):
    target = tmp_path / "dirty_catalog.csv"
    target.write_text(
        "drug_code,generic_name,brand_names,alias,spec,hospital_code,catalog_version\n"
        "XJ01,阿莫西林胶囊,益西林,阿莫西林,0.25g,YP0001,2026-09-01\n"
        ",空编码药,,,规格,YP0002,2026-09-01\n",
        encoding="utf-8",
    )
    snapshot = load_catalog_snapshot(target)
    assert len(snapshot.entries) == 1
    assert len(snapshot.skipped) == 1
    assert snapshot.skipped[0].reason == "MISSING_DRUG_CODE"
    assert snapshot.skipped[0].row == 3
