"""说话人能力探测单测：声明/试调用两条路、无 speaker 的阻断语义。"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharmcounsel.asr.client import AsrOutcome
from pharmcounsel.asr.probe import (
    NO_SPEAKER_HINT,
    SpeakerProbe,
    assert_speaker_available,
    build_no_speaker_verdicts,
    probe_speaker,
    speaker_from_turns,
)
from pharmcounsel.errors import AsrNoSpeaker
from pharmcounsel.ingest.turns_json import parse_turns
from pharmcounsel.models import VERDICT_UNKNOWN


def make_outcome(with_speaker: bool):
    segment = {"start": 1.0, "end": 2.5, "text": "药师交代内容"}
    if with_speaker:
        segment["speaker"] = "SPK0"
    payload = {"duration": 10.0, "text": "整段文本", "segments": [segment]}
    return AsrOutcome(raw=payload, turns=parse_turns(payload), metadata={})


def make_no_speaker_outcome():
    """整段文本存在，但没有任何 speaker 标签的响应。"""
    payload = {
        "text": "您好，这是阿莫西林胶囊，一天三次。",
        "duration": 20.0,
        "segments": [
            {"start": 1.0, "end": 5.0, "text": "您好，这是阿莫西林胶囊。"},
            {"start": 6.0, "end": 9.0, "text": "一天三次，每次两粒。"},
        ],
    }
    return AsrOutcome(raw=payload, turns=parse_turns(payload), metadata={})


class FakeClient:
    def __init__(self, declaration=None, transcript=None):
        self.declaration = declaration
        self.transcript = transcript
        self.transcribe_calls = []

    def capabilities(self):
        return self.declaration

    def transcribe(self, audio_path):
        self.transcribe_calls.append(audio_path)
        return self.transcript


def test_declaration_with_speaker_is_available():
    client = FakeClient(
        declaration={"data": [{"id": "sensevoice", "capabilities": {"speaker": True}}]}
    )
    probe = probe_speaker(client)
    assert probe.available is True
    assert probe.source == "declaration"


def test_declaration_without_speaker_is_unavailable():
    client = FakeClient(declaration={"data": [{"capabilities": {"speaker": False}}]})
    probe = probe_speaker(client)
    assert probe.available is False
    with pytest.raises(AsrNoSpeaker) as exc:
        assert_speaker_available(probe)
    assert type(exc.value).code == "ASR_NO_SPEAKER"
    assert "信息科" in str(exc.value)
    assert "说话人分离" in str(exc.value)


def test_sample_trial_with_speaker():
    client = FakeClient(declaration=None, transcript=make_outcome(with_speaker=True))
    probe = probe_speaker(client, sample_path="/tmp/short.wav")
    assert probe.available is True
    assert probe.source == "sample"
    assert len(client.transcribe_calls) == 1


def test_sample_trial_without_speaker_triggers_no_speaker():
    client = FakeClient(declaration=None, transcript=make_no_speaker_outcome())
    probe = probe_speaker(client, sample_path=Path("sample.wav"))
    assert probe.available is False
    assert probe.source == "sample"
    with pytest.raises(AsrNoSpeaker) as exc:
        assert_speaker_available(probe)
    assert type(exc.value).code == "ASR_NO_SPEAKER"
    assert "信息科" in str(exc.value)
    assert "说话人分离" in exc.value.context["hint"]


def test_no_speaker_response_never_assigns_whole_text_to_pharmacist():
    """契约测试：无 speaker 的响应触发 ASR_NO_SPEAKER，整段文本不归给药师。"""
    outcome = make_no_speaker_outcome()
    assert outcome.turns.speaker_available is False
    assert all(not turn.spk for turn in outcome.turns.turns)
    with pytest.raises(AsrNoSpeaker):
        assert_speaker_available(
            SpeakerProbe(available=False, source="sample", detail="无 speaker")
        )
    verdicts = build_no_speaker_verdicts()
    assert verdicts
    assert all(v["verdict"] == VERDICT_UNKNOWN for v in verdicts)
    assert all(v["evidence_text"] == "" for v in verdicts)
    assert all(v["writeback_ready"] is False for v in verdicts)
    assert all("信息科" in v["note"] for v in verdicts)


def test_no_speaker_verdicts_cover_all_elements():
    verdicts = build_no_speaker_verdicts()
    assert len(verdicts) == 7
    assert {v["verdict"] for v in verdicts} == {VERDICT_UNKNOWN}
    assert all(v["evidence_text"] == "" for v in verdicts)
    assert all(v["writeback_ready"] is False for v in verdicts)
    assert NO_SPEAKER_HINT in verdicts[0]["note"]


def test_speaker_from_turns_rejects_empty_and_blank_spk():
    empty = AsrOutcome(
        raw={}, turns=parse_turns({"duration": 1.0, "segments": []}), metadata={}
    )
    assert speaker_from_turns(empty) is False
    assert speaker_from_turns(make_no_speaker_outcome()) is False
    assert speaker_from_turns(make_outcome(with_speaker=True)) is True


def test_no_declaration_and_no_sample_is_unavailable():
    probe = probe_speaker(FakeClient(declaration=None))
    assert probe.available is False
    assert probe.source == "none"
