"""Task 8 守门测试：真实形态样例矩阵的每条失败路径都有断言。

断言具体行为与错误码，不只断言「不抛异常」。
样例文件见 tests/samples/MATRIX.md，由 scripts/make_matrix_samples.py 生成。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from pharmcounsel.align import align_catalog, attribute_turns
from pharmcounsel.errors import AsrAudioInvalid, IngestSchemaError
from pharmcounsel.ingest.csv_tables import load_catalog, load_coverage_params
from pharmcounsel.ingest.textio import read_text_auto
from pharmcounsel.ingest.xlsx_dispense import read_dispense_xlsx
from pharmcounsel.models import RecordingMeta, Turn

SAMPLES = Path(__file__).resolve().parent / "samples"


def _audio_shape_guard(path: Path) -> None:
    """数据形态守门：按魔数校验扩展名与内容是否相符（task 10 前替身）。"""
    raw = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".wav":
        ok = raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    elif suffix == ".mp3":
        # 只有 ID3 头、帧体被截断的文件同样判损坏
        ok = len(raw) >= 32 and (
            raw[:3] == b"ID3"
            or (len(raw) >= 2 and raw[0] == 0xFF and (raw[1] & 0xE0) == 0xE0)
        )
    else:
        ok = False
    if not ok:
        raise AsrAudioInvalid(f"扩展名与内容不符或音频损坏：{path.name}")


# ---------------------------------------------------------------------------
# 合并表头 / 多表头 / 脏行
# ---------------------------------------------------------------------------


def test_合并表头多表头自动识别_有效四行():
    records, skipped = read_dispense_xlsx(SAMPLES / "matrix_multi_header.xlsx")
    assert len(records) == 4
    assert [r.dispense_no for r in records] == [
        "FY-MAT-001", "FY-MAT-002", "FY-MAT-003", "FY-MAT-004",
    ]
    assert len(skipped) == 2


def test_合并表头的两行脏数据原因可回查():
    _records, skipped = read_dispense_xlsx(SAMPLES / "matrix_multi_header.xlsx")
    assert [row.reason for row in skipped] == ["MISSING_DISPENSE_NO", "BAD_DISPENSE_TIME"]
    assert skipped[0].row == 8 and skipped[1].row == 9
    assert "发药单号" in skipped[0].detail
    assert "待补录" in skipped[1].detail


def test_脏行样例跳过计数逐类核对():
    records, skipped = read_dispense_xlsx(SAMPLES / "matrix_dirty_rows.xlsx")
    assert len(records) == 2
    assert len(skipped) == 5
    reasons = [row.reason for row in skipped]
    assert reasons.count("MISSING_DISPENSE_NO") == 2
    assert reasons.count("BAD_DISPENSE_TIME") == 3
    assert {row.row for row in skipped} == {3, 4, 5, 6, 7}


def test_脏行不静默丢弃_每行都有原因():
    _records, skipped = read_dispense_xlsx(SAMPLES / "matrix_dirty_rows.xlsx")
    assert all(row.reason for row in skipped)
    assert all(row.detail for row in skipped)


# ---------------------------------------------------------------------------
# 编码与缺列
# ---------------------------------------------------------------------------


def test_GB18030生僻字回退_不丢字():
    text, encoding = read_text_auto(SAMPLES / "matrix_gb18030_rare_chars.csv")
    assert encoding == "gb18030"
    assert "维生素B₂片" in text
    assert "䶮龙胶囊" in text


def test_GB18030目录四行药名原样保留():
    catalog = load_catalog(SAMPLES / "matrix_gb18030_rare_chars.csv")
    assert len(catalog) == 4
    names = [entry.generic_name for entry in catalog]
    assert "维生素B₂片" in names
    assert "注射用头孢呋辛钠Ⅱ" in names
    assert "氨氯地平Ⅲ片" in names
    assert "䶮龙胶囊" in names


def test_缺列抛INGEST_SCHEMA_ERROR且列出实际列名():
    with pytest.raises(IngestSchemaError) as excinfo:
        load_coverage_params(SAMPLES / "matrix_missing_columns.csv")
    assert excinfo.value.code == "INGEST_SCHEMA_ERROR"
    assert "pre_pay_ratio" in str(excinfo.value)
    actual = excinfo.value.context.get("actual_columns", "")
    assert "drug_code" in actual and "effective_date" in actual


# ---------------------------------------------------------------------------
# 目录歧义 / 时间窗重叠
# ---------------------------------------------------------------------------


def test_目录同通用名多规格拒自动绑定():
    catalog = load_catalog(SAMPLES / "matrix_catalog_ambiguous.csv")
    assert len(catalog) == 2
    result = align_catalog("缬沙坦胶囊", "", catalog)
    assert result.reason == "CATALOG_AMBIGUOUS"
    assert len(result.candidates) == 2
    assert result.entry is None


def test_目录歧义带drug_code时按编码唯一命中():
    catalog = load_catalog(SAMPLES / "matrix_catalog_ambiguous.csv")
    result = align_catalog("缬沙坦胶囊", catalog[0].drug_code, catalog)
    assert result.reason == "BY_DRUG_CODE"
    assert result.entry is catalog[0]


def test_时间窗重叠三笔拒绝自动匹配():
    records, _skipped = read_dispense_xlsx(SAMPLES / "matrix_window_overlap.xlsx")
    assert len(records) == 3
    turns = [Turn(turn_id="t0", spk="SPK0", start_ms=0, end_ms=2000, text="每次两粒")]
    recording = RecordingMeta(
        window_id="W03", started_at=datetime(2026, 11, 21, 9, 12, 0)
    )
    result = attribute_turns(turns, records, recording)
    assert len(result.rejections) == 1
    assert result.rejections[0].reason == "DISPENSE_AMBIGUOUS"
    assert "FY-OVL" in result.rejections[0].detail
    assert result.by_dispense == {}, "不许把话轮归给其中任何一笔"


def test_时间窗重叠错误码与异常类一致():
    from pharmcounsel.errors import DispenseAmbiguous

    assert DispenseAmbiguous.code == "DISPENSE_AMBIGUOUS"


# ---------------------------------------------------------------------------
# 音频形态
# ---------------------------------------------------------------------------


def test_扩展名与内容不符抛ASR_AUDIO_INVALID():
    with pytest.raises(AsrAudioInvalid) as excinfo:
        _audio_shape_guard(SAMPLES / "matrix_fake.wav")
    assert excinfo.value.code == "ASR_AUDIO_INVALID"
    assert "matrix_fake.wav" in str(excinfo.value)


def test_损坏音频抛ASR_AUDIO_INVALID():
    with pytest.raises(AsrAudioInvalid) as excinfo:
        _audio_shape_guard(SAMPLES / "matrix_corrupt.mp3")
    assert excinfo.value.code == "ASR_AUDIO_INVALID"


def test_合法wav魔数通过守门():
    import struct

    valid = SAMPLES / "_valid_probe.wav"
    payload = b"RIFF" + struct.pack("<I", 36) + b"WAVEfmt " + b"\x00" * 28
    valid.write_bytes(payload)
    try:
        _audio_shape_guard(valid)  # 不应抛
    finally:
        valid.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# 矩阵完整性
# ---------------------------------------------------------------------------


def test_矩阵八个新增样例都在():
    expected = (
        "matrix_multi_header.xlsx", "matrix_dirty_rows.xlsx",
        "matrix_window_overlap.xlsx", "matrix_gb18030_rare_chars.csv",
        "matrix_missing_columns.csv", "matrix_catalog_ambiguous.csv",
        "matrix_fake.wav", "matrix_corrupt.mp3",
    )
    for name in expected:
        assert (SAMPLES / name).is_file(), name


def test_原有四份样例未被改名或删除():
    for name in (
        "pharmacy_dispense_sample.xlsx", "drug_catalog_sample.csv",
        "insurance_params_sample.csv", "turns_sample.json",
    ):
        assert (SAMPLES / name).is_file(), name


def test_矩阵文件头指明错误码对照():
    matrix = (SAMPLES / "MATRIX.md").read_text(encoding="utf-8")
    for code in (
        "INGEST_SCHEMA_ERROR", "CATALOG_AMBIGUOUS",
        "DISPENSE_AMBIGUOUS", "ASR_AUDIO_INVALID",
        "MISSING_DISPENSE_NO", "BAD_DISPENSE_TIME",
    ):
        assert code in matrix
