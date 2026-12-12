"""ModelGateway：配置面、三件事 schema、三类错误码、有限重试与零副作用。

测试替身（_model_fakes）只在 tests 数据层；本轮不实连任何模型端点。
"""

from __future__ import annotations

import requests
import pytest

from pharmcounsel.config import Settings
from pharmcounsel.errors import ConfigMissing, ModelProtocolError, ModelTimeout, ModelUnparsable
from pharmcounsel.model import ModelGateway
from pharmcounsel.model.schemas import SOURCE_AI, ElementHit
from pharmcounsel.models import (
    ROLE_PHARMACIST,
    VERDICT_UNKNOWN,
    CatalogEntry,
    Turn,
)

from _model_fakes import FakeResponse, FakeSession, chat_response


def _turn(text: str = "每次两片，一天三次") -> Turn:
    return Turn(turn_id="t1", spk="SPK0", start_ms=0, end_ms=2000, text=text)


def _entry(code: str = "XJ01", name: str = "维生素B₂片") -> CatalogEntry:
    return CatalogEntry(drug_code=code, generic_name=name, alias=["维生素B2"])


def _gateway(session: FakeSession, **kwargs) -> ModelGateway:
    settings = Settings(
        model_base_url="https://model.test",
        model_api_key="secret-key",
        model_name="test-model",
        model_timeout=2.0,
    )
    defaults = dict(sleep=lambda _: None, max_retries=0)
    defaults.update(kwargs)
    return ModelGateway(settings, session=session, **defaults)


def _roles_ok(spk: str = "SPK0") -> dict:
    return {
        "assignments": [
            {"spk": spk, "role": "pharmacist", "confidence": 0.8, "evidence": "每次两片"}
        ]
    }


# ---------------------------------------------------------------------------
# 配置面（task 17）
# ---------------------------------------------------------------------------


def test_缺配置明确指出两个环境变量名():
    with pytest.raises(ConfigMissing) as info:
        ModelGateway(Settings(model_base_url="", model_api_key=""), session=FakeSession())
    message = str(info.value)
    assert "MODEL_BASE_URL" in message and "MODEL_API_KEY" in message


def test_只缺一项时只报那一项的变量名():
    with pytest.raises(ConfigMissing) as info:
        ModelGateway(
            Settings(model_base_url="https://model.test", model_api_key=""),
            session=FakeSession(),
        )
    message = str(info.value)
    assert "MODEL_API_KEY" in message
    assert "MODEL_BASE_URL" not in message


def test_配置从环境变量读取并拼出chat端点():
    settings = Settings.from_env(
        {
            "MODEL_BASE_URL": "https://env.test/",
            "MODEL_API_KEY": "env-key",
            "MODEL_NAME": "env-model",
            "MODEL_TIMEOUT": "7",
        }
    )
    gateway = ModelGateway(settings, session=FakeSession())
    assert gateway.endpoint == "https://env.test/v1/chat/completions"
    assert gateway.model_name == "env-model"
    assert gateway.timeout == 7.0


# ---------------------------------------------------------------------------
# 三件事的 schema（task 17）
# ---------------------------------------------------------------------------


def test_角色分类schema通过且协议字段齐全():
    session = FakeSession([chat_response(_roles_ok())])
    gateway = _gateway(session)
    result = gateway.classify_roles([_turn()])
    assert result.assignments[0].role == ROLE_PHARMACIST
    assert result.assignments[0].confidence == pytest.approx(0.8)
    assert result.source == SOURCE_AI

    call = session.calls[0]
    assert call["url"] == "https://model.test/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer secret-key"
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["timeout"] == 2.0
    body = call["json"]
    assert body["model"] == "test-model"
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0
    assert body["messages"][0]["role"] == "system"


@pytest.mark.parametrize("bad_role", ["doctor", "", "药师"])
def test_角色超出三值即不可解析(bad_role):
    response = {"assignments": [{"spk": "SPK0", "role": bad_role, "confidence": 0.8}]}
    gateway = _gateway(FakeSession([chat_response(response)]))
    with pytest.raises(ModelUnparsable) as info:
        gateway.classify_roles([_turn()])
    assert info.value.code == "MODEL_UNPARSABLE"


def test_角色指向不存在的说话人即不可解析():
    gateway = _gateway(FakeSession([chat_response(_roles_ok(spk="SPK9"))]))
    with pytest.raises(ModelUnparsable):
        gateway.classify_roles([_turn()])


def test_要素抽取schema通过且响应不含任何业务数值槽():
    response = {
        "items": [
            {
                "element_id": "frequency",
                "evidence_text": "一天三次",
                "confidence": 0.9,
                "turn_id": "t1",
            }
        ]
    }
    gateway = _gateway(FakeSession([chat_response(response)]))
    result = gateway.extract_elements([_turn()], ["frequency", "dose"])
    assert result.items[0].element_id == "frequency"
    assert result.items[0].evidence_text == "一天三次"
    # 模型数值一律丢弃：schema 里根本没有剂量/比例数值字段
    assert not {"value", "ratio", "number", "dose_value", "prepay_ratio"} & set(ElementHit.model_fields)


def test_模型多塞一个比例数值即不可解析不静默修补():
    response = {
        "items": [
            {
                "element_id": "prepay_ratio",
                "evidence_text": "自己先付一成",
                "confidence": 0.9,
                "prepay_ratio": 0.99,  # 模型擅自给的数值，必须整条拒绝
            }
        ]
    }
    gateway = _gateway(FakeSession([chat_response(response)]))
    with pytest.raises(ModelUnparsable):
        gateway.extract_elements([_turn()], ["prepay_ratio"])


def test_要素id不在候选清单即不可解析():
    response = {"items": [{"element_id": "storage", "evidence_text": "阴凉处", "confidence": 0.8}]}
    gateway = _gateway(FakeSession([chat_response(response)]))
    with pytest.raises(ModelUnparsable):
        gateway.extract_elements([_turn()], ["frequency"])


def test_药名候选schema通过与目录外编码被拒():
    catalog = [_entry()]
    good = {"candidates": [{"drug_code": "XJ01", "confidence": 0.7, "matched_name": "维生素B2"}]}
    ok_gateway = _gateway(FakeSession([chat_response(good)]))
    result = ok_gateway.resolve_drug_candidates(["维生素B2"], catalog)
    assert result.candidates[0].drug_code == "XJ01"
    assert result.candidates[0].source == SOURCE_AI

    bad = {"candidates": [{"drug_code": " catalogue-outside ", "confidence": 0.7}]}
    bad_gateway = _gateway(FakeSession([chat_response(bad)]))
    with pytest.raises(ModelUnparsable):
        bad_gateway.resolve_drug_candidates(["维生素B2"], catalog)


@pytest.mark.parametrize(
    "response,operation",
    [
        ({"assignments": "not-a-list"}, "roles"),
        ({"items": "not-a-list"}, "elements"),
        ({"candidates": "not-a-list"}, "drugs"),
    ],
)
def test_响应缺字段或类型错即不可解析(response, operation):
    gateway = _gateway(FakeSession([chat_response(response)]))
    with pytest.raises(ModelUnparsable):
        if operation == "roles":
            gateway.classify_roles([_turn()])
        elif operation == "elements":
            gateway.extract_elements([_turn()], ["frequency"])
        else:
            gateway.resolve_drug_candidates(["维生素B2"], [_entry()])


def test_置信度越界即不可解析():
    response = {"assignments": [{"spk": "SPK0", "role": "pharmacist", "confidence": 1.5}]}
    gateway = _gateway(FakeSession([chat_response(response)]))
    with pytest.raises(ModelUnparsable):
        gateway.classify_roles([_turn()])


# ---------------------------------------------------------------------------
# 三类错误语义、有限重试与零副作用（task 18）
# ---------------------------------------------------------------------------


def test_超时错误码与重试上限两次指数退避():
    sleeps: list[float] = []
    session = FakeSession([requests.exceptions.Timeout("read timeout") for _ in range(3)])
    gateway = _gateway(
        session, max_retries=2, backoff_base=0.5, sleep=sleeps.append
    )
    with pytest.raises(ModelTimeout) as info:
        gateway.classify_roles([_turn()])
    assert info.value.code == "MODEL_TIMEOUT"
    assert session.call_count == 3, "首次 + 2 次重试"
    assert sleeps == [0.5, 1.0], "指数退避"

    audit = gateway.audit_store.list_all()[0]
    assert audit.attempts == 3
    assert audit.retry_count == 2
    assert audit.error_code == "MODEL_TIMEOUT"
    assert audit.http_status is None


@pytest.mark.parametrize(
    "outcome",
    [
        FakeResponse(503, {}),
        FakeResponse(401, {}),
        requests.exceptions.ConnectionError("connection refused"),
    ],
)
def test_协议错与连接失败映射同一错误码且重试两次(outcome):
    session = FakeSession([outcome, outcome, outcome])
    gateway = _gateway(session, max_retries=2, sleep=lambda _: None)
    with pytest.raises(ModelProtocolError) as info:
        gateway.classify_roles([_turn()])
    assert info.value.code == "MODEL_PROTOCOL_ERROR"
    assert session.call_count == 3
    assert gateway.audit_store.list_all()[0].error_code == "MODEL_PROTOCOL_ERROR"


def test_响应不可解析有独立错误码且用尽重试():
    session = FakeSession([chat_response("not-a-json-object") for _ in range(3)])
    gateway = _gateway(session, max_retries=2, sleep=lambda _: None)
    with pytest.raises(ModelUnparsable) as info:
        gateway.extract_elements([_turn()], ["frequency"])
    assert info.value.code == "MODEL_UNPARSABLE"
    assert session.call_count == 3
    assert gateway.audit_store.list_all()[0].error_code == "MODEL_UNPARSABLE"


def test_重试成功后审计记成功与重试次数():
    response = _roles_ok()
    session = FakeSession(
        [
            requests.exceptions.Timeout(),
            requests.exceptions.ConnectionError(),
            chat_response(response),
        ]
    )
    gateway = _gateway(session, max_retries=2, sleep=lambda _: None)
    result = gateway.classify_roles([_turn()])
    assert result.assignments[0].role == ROLE_PHARMACIST
    assert session.call_count == 3
    audit = gateway.audit_store.list_all()[0]
    assert audit.attempts == 3
    assert audit.retry_count == 2
    assert audit.http_status == 200
    assert audit.error_code == ""


def test_失败路径零副作用不改要素不写回不把未判定改漏项(monkeypatch):
    import pharmcounsel.state as state
    import pharmcounsel.verdict as verdict

    touched: list[str] = []
    monkeypatch.setattr(state.StateStore, "transition", lambda *a, **k: touched.append("transition"))
    monkeypatch.setattr(state.StateStore, "save_verdicts", lambda *a, **k: touched.append("save_verdicts"))
    monkeypatch.setattr(state.StateStore, "append_audit", lambda *a, **k: touched.append("append_audit"))
    monkeypatch.setattr(verdict, "judge_dispense", lambda *a, **k: touched.append("judge"))

    session = FakeSession([FakeResponse(500, {}) for _ in range(3)])
    gateway = _gateway(session, max_retries=2, sleep=lambda _: None)
    with pytest.raises(ModelProtocolError):
        gateway.extract_elements([_turn()], ["frequency"])

    assert touched == [], "模型失败不得改状态、写要素或触发写回"
    audits = gateway.audit_store.list_all()
    assert len(audits) == 1 and audits[0].error_code == "MODEL_PROTOCOL_ERROR"
    assert audits[0].error_code != "", "失败也必须有可查错误码"

    # 失败后交给确定性兜底：未命中仍判未判定，绝不判漏项
    from pharmcounsel.model import fallback_extract_elements

    fallback = fallback_extract_elements([_turn("与要素无关的一段话")], ["frequency"])
    assert all(item.verdict == VERDICT_UNKNOWN for item in fallback)
    assert all(item.verdict != "miss" for item in fallback)
