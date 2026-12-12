"""源主路径对照测试：speaker 形状、时间戳单位、拒乱序纪律。

先读 github_ref 里的真实实现，再把行为固化成对照断言：
- 源 CLI 把 seg["spk"] 写成 segment["speaker"]，是匿名 SPK 序号；
- 源原生端点时间戳是毫秒，OpenAI 兼容端点是秒；
- 源对乱序是拒绝（_timestamps_are_ordered），不是猜序。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pharmcounsel.asr.client import AsrOutcome
from pharmcounsel.asr.probe import (
    SpeakerProbe,
    assert_speaker_available,
    probe_speaker,
    speaker_from_turns,
)
from pharmcounsel.asr.turns import convert_response
from pharmcounsel.errors import AsrNoSpeaker
from pharmcounsel.ingest.turns_json import parse_turns
from pharmcounsel.models import Turn

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "github_ref" / "FunASR" / "funasr" / "cli.py"
SERVER = REPO / "github_ref" / "FunASR" / "runtime" / "python" / "http" / "server.py"


def test_source_facts_are_documented_in_code():
    """对照先确认源实现事实，避免测试建立在想象之上。"""
    cli_text = CLI.read_text(encoding="utf-8", errors="replace")
    server_text = SERVER.read_text(encoding="utf-8", errors="replace")
    assert 's["speaker"] = seg["spk"]' in cli_text
    assert "_timestamps_are_ordered" in cli_text
    assert '"sentence_timestamp": True' in cli_text
    assert 'param_dict["hotword"]' in server_text
    assert "sentence_timestamp" in server_text


def test_turn_shape_matches_source_segment_shape():
    payload = {
        "duration": 290.0,
        "segments": [
            {"start": 16.0, "end": 23.5, "text": "您好", "speaker": "SPK0"}
        ],
    }
    conversion = convert_response(payload)
    turn = conversion.turns[0]
    assert isinstance(turn, Turn)
    assert set(type(turn).model_fields) == {
        "turn_id", "spk", "start_ms", "end_ms", "text", "role"
    }
    assert turn.spk == "SPK0"
    assert turn.text == "您好"
    assert turn.start_ms == 16000
    assert turn.end_ms == 23500


def test_native_milliseconds_vs_openai_seconds_converge():
    """同一段话按毫秒与按秒解析应得到相同毫秒数，单位不串位。"""
    ms_payload = {
        "duration": 290.0,
        "segments": [{"start": 16000, "end": 23500, "text": "您好", "speaker": "SPK0"}],
    }
    s_payload = {
        "duration": 290.0,
        "segments": [{"start": 16.0, "end": 23.5, "text": "您好", "speaker": "SPK0"}],
    }
    ms_result = convert_response(ms_payload)
    s_result = convert_response(s_payload)
    assert ms_result.time_unit == "ms"
    assert s_result.time_unit == "s"
    assert ms_result.turns[0].start_ms == s_result.turns[0].start_ms == 16000
    assert ms_result.turns[0].end_ms == s_result.turns[0].end_ms == 23500


def test_unit_mismatch_is_marked_unknown_not_misplaced():
    """句级时间戳按毫秒、录音时长按秒声明时，话轮越界被拒，不错位落库。"""
    payload = {
        "duration": 3.0,
        "segments": [
            {"start": 16000, "end": 23500, "text": "您好", "speaker": "SPK0"}
        ],
    }
    result = parse_turns(payload)
    assert result.time_unit == "ms"
    conversion = convert_response(payload, duration_s=3.0)
    assert conversion.turns == []
    assert any(r.reason == "TURN_BEYOND_DURATION" for r in conversion.rejections)


def test_disordered_timestamps_are_rejected_not_sorted():
    payload = {
        "duration": 60.0,
        "segments": [
            {"start": 30.0, "end": 35.0, "text": "第一句", "speaker": "SPK0"},
            {"start": 20.0, "end": 25.0, "text": "第二句", "speaker": "SPK0"},
        ],
    }
    conversion = convert_response(payload)
    assert [t.text for t in conversion.turns] == ["第一句"]
    assert len(conversion.rejections) == 1
    assert conversion.rejections[0].reason == "TURN_OUT_OF_ORDER"
    assert "20" in conversion.rejections[0].detail


def test_native_recognition_response_without_spk_is_no_speaker():
    """源 /recognition 返回 sentences{text,start,end}，不带 spk。"""
    server_text = SERVER.read_text(encoding="utf-8", errors="replace")
    assert '"sentences": sentences' in server_text or "sentences" in server_text

    native_payload = {
        "text": "整段文本",
        "sentences": [
            {"text": "第一句", "start": 1000, "end": 2500},
            {"text": "第二句", "start": 2600, "end": 4000},
        ],
        "code": 0,
    }
    # 源响应没有 segments，只有 sentences；解析后不会得到任何话轮。
    assert parse_turns(native_payload).turns == []

    # 即便把它转成带 start/end 的 segments，仍然不带 speaker。
    outcome = AsrOutcome(
        raw=native_payload,
        turns=parse_turns(
            {
                "duration": 5.0,
                "segments": [
                    {"start": 1.0, "end": 2.5, "text": "第一句"},
                    {"start": 2.6, "end": 4.0, "text": "第二句"},
                ],
            }
        ),
        metadata={},
    )
    assert speaker_from_turns(outcome) is False


class FakeClient:
    def capabilities(self):
        return {"data": [{"id": "sensevoice"}]}  # 声明不提 speaker

    def transcribe(self, audio_path):
        payload = {
            "duration": 5.0,
            "segments": [{"start": 1.0, "end": 2.5, "text": "第一句"}],
        }
        return AsrOutcome(raw=payload, turns=parse_turns(payload), metadata={})


def test_no_spk_trial_call_blocks_writeback():
    probe = probe_speaker(FakeClient(), sample_path="short.wav")
    assert probe.source == "sample"
    assert probe.available is False
    with pytest.raises(AsrNoSpeaker) as exc:
        assert_speaker_available(probe)
    assert type(exc.value).code == "ASR_NO_SPEAKER"
    assert "信息科" in str(exc.value)


def test_missing_start_end_is_rejected_with_reason():
    payload = {
        "duration": 60.0,
        "segments": [
            {"start": 1.0, "text": "缺结束", "speaker": "SPK0"},
            {"end": 5.0, "text": "缺开始", "speaker": "SPK0"},
        ],
    }
    conversion = convert_response(payload)
    assert conversion.turns == []
    assert [r.reason for r in conversion.rejections] == [
        "TURN_MISSING_TIMESTAMP",
        "TURN_MISSING_TIMESTAMP",
    ]


def test_negative_and_end_before_start_are_rejected():
    payload = {
        "duration": 60.0,
        "segments": [
            {"start": -1.0, "end": 2.0, "text": "负起点", "speaker": "SPK0"},
            {"start": 5.0, "end": 4.0, "text": "倒序", "speaker": "SPK0"},
        ],
    }
    conversion = convert_response(payload)
    assert conversion.turns == []
    assert [r.reason for r in conversion.rejections] == [
        "TURN_INVALID_RANGE",
        "TURN_INVALID_RANGE",
    ]


def test_speaker_probe_rejects_empty_spk_label():
    outcome = AsrOutcome(
        raw={},
        turns=parse_turns(
            {"duration": 5.0, "segments": [{"start": 1.0, "end": 2.0, "text": "a", "speaker": ""}]}
        ),
        metadata={},
    )
    assert speaker_from_turns(outcome) is False
