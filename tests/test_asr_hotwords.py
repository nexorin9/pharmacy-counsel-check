"""热词可选档单测：默认关闭、目录抽取、端点约束、缺失降级。"""

from __future__ import annotations

import inspect

import pytest

from pharmcounsel.asr.client import REQUEST_DATA_FIELDS, build_request
from pharmcounsel.asr.hotwords import (
    HotwordConfig,
    assert_openai_request_has_no_hotwords,
    load_hotwords,
    native_hotword_params,
)
from pharmcounsel.config import Settings
from pharmcounsel.errors import AsrBadResponse
from pharmcounsel import verdict
from pharmcounsel.ingest.csv_tables import load_coverage_params

CATALOG = "tests/samples/drug_catalog_sample.csv"


def test_default_config_is_disabled():
    config = HotwordConfig()
    assert config.enabled is False
    assert load_hotwords(config) == []


def test_enabled_extracts_generic_brand_and_hospital_code():
    words = load_hotwords(HotwordConfig(enabled=True, catalog_path=CATALOG))
    assert "阿莫西林胶囊" in words
    assert "YP0001" in words
    assert "益西林" in words
    assert len(words) >= 7
    assert all(isinstance(word, str) and word.strip() for word in words)


def test_missing_catalog_file_degrades_to_empty():
    assert load_hotwords(
        HotwordConfig(enabled=True, catalog_path="tests/samples/does-not-exist.csv")
    ) == []


def test_enabled_without_path_degrades_to_empty():
    assert load_hotwords(HotwordConfig(enabled=True, catalog_path="")) == []


def test_native_hotword_params_shape_by_model():
    words = ["阿莫西林", "益西林"]
    assert native_hotword_params(words, model="paraformer") == {
        "hotword": "阿莫西林 益西林"
    }
    assert native_hotword_params(words, model="sensevoice") == {
        "hotwords": ["阿莫西林", "益西林"]
    }
    assert native_hotword_params([]) == {}


def test_openai_request_body_never_contains_hotwords(tmp_path):
    audio = tmp_path / "normalized.wav"
    audio.write_bytes(b"RIFF" + b"\x00" * 20)
    settings = Settings(asr_base_url="http://asr.test", asr_api_key="k")
    spec = build_request(settings, audio)
    assert set(spec.data) == set(REQUEST_DATA_FIELDS)
    assert_openai_request_has_no_hotwords(spec.data)
    assert "hotwords" not in spec.data and "hotword" not in spec.data
    with pytest.raises(AsrBadResponse):
        assert_openai_request_has_no_hotwords({"model": "m", "hotwords": ["x"]})


def test_hotwords_do_not_enter_verdict_or_coverage_paths():
    """热词只作用于识别侧，不参与要素判定与医保参数取值。"""
    assert "hotwords" not in inspect.signature(verdict.judge_dispense).parameters
    assert "hotwords" not in inspect.signature(load_coverage_params).parameters
    assert not hasattr(verdict, "hotwords")


def test_no_speaker_verdicts_are_free_of_hotword_content():
    from pharmcounsel.asr.probe import build_no_speaker_verdicts

    verdicts = build_no_speaker_verdicts()
    serialized = str(verdicts)
    assert "YP0001" not in serialized
    assert "阿莫西林" not in serialized
