"""四个运维子命令的守门测试：check / retry / export / replay 各自跑通。

每个命令都实际调用 ``cli.main(argv)`` 落产物并断言内容；不破坏既有 check。
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pharmcounsel import cli  # noqa: E402
from pharmcounsel.models import (  # noqa: E402
    STATE_PENDING_TRANSCRIBE,
    STATE_TRANSCRIBE_FAILED,
)
from pharmcounsel.state import StateStore  # noqa: E402

SAMPLE = ROOT / "tests" / "samples"


def test_parser_has_exactly_four_subcommands():
    parser = cli.build_parser()
    actions = [
        action
        for action in parser._actions
        if getattr(action, "choices", None) and "check" in (action.choices or {})
    ]
    assert actions
    assert set(actions[0].choices) == {"check", "retry", "export", "replay"}


def test_check_still_works(tmp_path):
    out = tmp_path / "verdicts.csv"
    assert cli.main(["check", "--sample", str(SAMPLE), "--out", str(out), "--quiet"]) == 0
    assert out.exists()
    with out.open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) >= 1
    assert "verdict" in rows[0]
    assert "evidence_start_s" in rows[0]


def test_retry_resets_transcribe_failed_case(tmp_path):
    db = tmp_path / "state.db"
    store = StateStore(db)
    case = store.create_case(dispense_no="FY20261210001", audio_sha256="b" * 64)
    store.transition(case.case_id, "transcribing", actor="test")
    store.transition(case.case_id, STATE_TRANSCRIBE_FAILED, actor="test")
    store.close()
    assert cli.main(["retry", "--db", str(db), "--quiet"]) == 0
    reopened = StateStore(db)
    try:
        assert reopened.get_case(case.case_id).state == STATE_PENDING_TRANSCRIBE
    finally:
        reopened.close()


def test_retry_with_case_id_only(tmp_path):
    db = tmp_path / "state.db"
    store = StateStore(db)
    first = store.create_case(dispense_no="FY-A", audio_sha256="a" * 64)
    second = store.create_case(dispense_no="FY-B", audio_sha256="c" * 64)
    for case in (first, second):
        store.transition(case.case_id, "transcribing", actor="test")
        store.transition(case.case_id, STATE_TRANSCRIBE_FAILED, actor="test")
    store.close()
    assert cli.main(
        ["retry", "--db", str(db), "--case-id", first.case_id, "--quiet"]
    ) == 0
    reopened = StateStore(db)
    try:
        assert reopened.get_case(first.case_id).state == STATE_PENDING_TRANSCRIBE
        assert reopened.get_case(second.case_id).state == STATE_TRANSCRIBE_FAILED
    finally:
        reopened.close()


def test_export_writes_bom_csv_with_both_dimensions(tmp_path):
    out = tmp_path / "weekly.csv"
    assert (
        cli.main(
            ["export", "--sample", str(SAMPLE), "--out", str(out), "--quiet"]
        )
        == 0
    )
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "CSV 必须 UTF-8 BOM 便于 Excel 打开"
    with out.open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    assert {row["维度"] for row in rows} == {"按要素", "按品种"}
    assert all(int(row["漏项数"]) > 0 for row in rows)


def test_export_respects_date_filter(tmp_path):
    out = tmp_path / "weekly-filtered.csv"
    assert (
        cli.main(
            [
                "export",
                "--sample",
                str(SAMPLE),
                "--out",
                str(out),
                "--since",
                "2099-01-01",
                "--quiet",
            ]
        )
        == 0
    )
    with out.open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert rows == [], "未来日期区间内不应有漏项"


def test_replay_writes_desensitized_json(tmp_path):
    out = tmp_path / "replay.json"
    assert (
        cli.main(["replay", "--sample", str(SAMPLE), "--out", str(out), "--quiet"])
        == 0
    )
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["desensitized"] is True
    assert record["steps"]
    assert "elapsed_s" in record
    assert "counts" in record
    text = out.read_text(encoding="utf-8")
    for sensitive in ("姓名", "证件号", "住院号"):
        assert sensitive not in text


def test_replay_can_filter_by_dispense(tmp_path):
    out = tmp_path / "replay-one.json"
    assert (
        cli.main(
            [
                "replay",
                "--sample",
                str(SAMPLE),
                "--out",
                str(out),
                "--dispense",
                "FY20261120001",
                "--quiet",
            ]
        )
        == 0
    )
    record = json.loads(out.read_text(encoding="utf-8"))
    assert record["steps"]
    assert all(step["dispense_no"] == "FY20261120001" for step in record["steps"])


def test_invalid_date_argument_is_rejected(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(
            [
                "export",
                "--sample",
                str(SAMPLE),
                "--out",
                str(tmp_path / "x.csv"),
                "--since",
                "not-a-date",
            ]
        )
