"""端到端回放测试：从投递目录到写回回执，状态逐步可核对、记录可复现且脱敏。"""

from __future__ import annotations

import json
from pathlib import Path

from _writeback_fakes import FakeSession, response_ok
from pharmcounsel.elements import ELEMENTS
from pharmcounsel.models import (
    STATE_PENDING_REVIEW,
    STATE_WRITTEN_BACK,
)
from pharmcounsel.pipeline import run_check
from pharmcounsel.state import StateStore
from pharmcounsel.state_machine import assert_replay_clean, replay, write_replay
from pharmcounsel.writeback.client import WritebackClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES = PROJECT_ROOT / "tests" / "samples"
EXPECTATIONS = PROJECT_ROOT / "config" / "drug_expectations.csv"
ELEMENT_IDS = [spec.element_id for spec in ELEMENTS]
AUDIO_PATH = "inbox/2026-11-20/W03/window-01.wav"


class FakeClock:
    """可注入时钟：同一输入回放的耗时完全可复现。"""

    def __init__(self, step: float = 0.01) -> None:
        self.value = 0.0
        self.step = step

    def __call__(self) -> float:
        self.value += self.step
        return self.value


def make_client(store, session):
    return WritebackClient(store, base_url="http://pharmacy.internal", token="tok", session=session)


def do_replay(session=None, clock=None, store=None):
    session = session if session is not None else FakeSession(
        [response_ok(receipt_no="R-REPLAY", element_ids=ELEMENT_IDS)]
    )
    clock = clock if clock is not None else FakeClock()
    return replay(
        SAMPLES,
        EXPECTATIONS,
        store=store,
        client=make_client(store or StateStore(":memory:"), session),
        clock=clock,
    )


def test_回放可复现_同输入同记录():
    first = do_replay()
    second = do_replay()
    assert [record.to_dict() for record in first] == [record.to_dict() for record in second]


def test_回放逐步落状态与耗时():
    records = do_replay()

    assert len(records) == 5
    ready = next(record for record in records if record.final_state == STATE_WRITTEN_BACK)
    names = [step.step for step in ready.steps]
    assert names == [
        "转写开始",
        "落草稿要素",
        "待核对",
        "门控通过",
        "已确认",
        "审计链落库",
        "写回回执",
    ]
    assert ready.steps[-1].state == STATE_WRITTEN_BACK
    assert [step.state for step in ready.steps][:4] == [
        "transcribing",
        "transcribing",
        STATE_PENDING_REVIEW,
        STATE_PENDING_REVIEW,
    ]
    assert all(step.elapsed_ms >= 0 for step in ready.steps)
    assert ready.total_elapsed_ms == ready.steps[-1].elapsed_ms


def test_未判定项门控的笔停在待核对且不发写回():
    session = FakeSession([response_ok(receipt_no="R-REPLAY", element_ids=ELEMENT_IDS)])
    result = run_check(SAMPLES, EXPECTATIONS)
    blocked_dispenses = [no for no, summary in result.per_dispense.items() if not summary["writeback_ready"]]
    assert blocked_dispenses, "样例里应有被门控的笔"

    records = do_replay(session=session)

    for dispense_no in blocked_dispenses:
        record = next(item for item in records if item.dispense_no == dispense_no)
        assert record.final_state == STATE_PENDING_REVIEW
        assert any(step.error_code == "WRITEBACK_GATED" for step in record.steps)
        assert record.receipt_no == ""
    assert len(session.calls) == 5 - len(blocked_dispenses)


def test_回放记录含回执号与条目数():
    records = do_replay()
    written = [record for record in records if record.final_state == STATE_WRITTEN_BACK]
    assert written
    assert all(record.receipt_no == "R-REPLAY" for record in written)
    assert all(record.item_count == 7 for record in written)


def test_回放记录脱敏不含音频本体与患者明细():
    records = do_replay()
    for record in records:
        assert_replay_clean(record, audio_path=AUDIO_PATH)
        text = record.to_json()
        assert AUDIO_PATH not in text
        assert "姓名" not in text and "证件号" not in text and "住院号" not in text
        assert "inbox" not in text


def test_回放记录可落盘并核对():
    records = do_replay()
    target = PROJECT_ROOT / "out" / "test_replay.json"
    try:
        written = write_replay(records, target)

        payload = json.loads(written.read_text(encoding="utf-8"))
        assert len(payload) == 5
        assert all("steps" in item and "final_state" in item for item in payload)
        assert all(AUDIO_PATH not in json.dumps(item, ensure_ascii=False) for item in payload)
    finally:
        target.unlink(missing_ok=True)


def test_回放状态与判定就绪口径一致():
    result = run_check(SAMPLES, EXPECTATIONS)
    records = do_replay()

    for dispense_no, summary in result.per_dispense.items():
        record = next(item for item in records if item.dispense_no == dispense_no)
        expected = STATE_WRITTEN_BACK if summary["writeback_ready"] else STATE_PENDING_REVIEW
        assert record.final_state == expected
